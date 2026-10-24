#!/usr/bin/env python3
"""List or remove old, unreferenced authenticated Cloudinary assets owned by this workbench.

Defaults to dry-run. Deletion requires --delete and an explicit minimum age (>= 24h).
Only authenticated assets under the exact immigration-workbench/ prefix that are not
referenced by retained evaluations or active attachments are eligible for deletion.
"""
import argparse
import asyncio
from datetime import datetime, timedelta, timezone
import os
from pathlib import Path
import sys
from dotenv import load_dotenv

WORKBENCH_UPLOAD_PREFIX = "immigration-workbench/"


def is_workbench_asset(
    resource: dict,
    cutoff: datetime,
    prefix: str = WORKBENCH_UPLOAD_PREFIX,
    *,
    protected_public_ids: set[str] | None = None,
) -> bool:
    if not isinstance(resource, dict):
        return False
    public_id = resource.get("public_id", "")
    if (
        not isinstance(public_id, str)
        or not public_id.startswith(prefix)
        or len(public_id) <= len(prefix)
        or ".." in public_id
    ):
        return False
    if protected_public_ids and public_id in protected_public_ids:
        return False
    delivery_type = resource.get("type")
    if delivery_type is not None and delivery_type != "authenticated":
        return False
    created_raw = resource.get("created_at")
    if not isinstance(created_raw, str) or not created_raw:
        return False
    created = datetime.fromisoformat(created_raw.replace("Z", "+00:00"))
    return created < cutoff


def delete_workbench_assets(
    api_module,
    candidates: list[tuple[str, str]],
    prefix: str = WORKBENCH_UPLOAD_PREFIX,
    *,
    protected_public_ids: set[str] | None = None,
) -> dict[str, int]:
    protected = protected_public_ids or set()
    for resource_type, public_id in candidates:
        if (
            resource_type not in ("image", "raw")
            or not isinstance(public_id, str)
            or not public_id.startswith(prefix)
            or len(public_id) <= len(prefix)
            or ".." in public_id
        ):
            raise ValueError("Refusing to delete an asset outside the configured immigration-workbench/ namespace.")
        if public_id in protected:
            raise ValueError("Refusing to delete an asset referenced by an active attachment or retained evaluation.")
    deleted = 0
    failed = 0
    for resource_type, public_id in candidates:
        try:
            api_module.delete_resources([public_id], resource_type=resource_type, type="authenticated", invalidate=True)
            deleted += 1
        except Exception:
            failed += 1
    return {"deleted": deleted, "failed": failed}


async def _load_protected_public_ids(database_url: str | None, hmac_secret: str | None) -> set[str]:
    if not database_url:
        return set()
    backend_dir = Path(__file__).resolve().parents[1] / "evaluation_backend"
    if str(backend_dir) not in sys.path:
        sys.path.insert(0, str(backend_dir))
    from app.services.persistence import PostgresRepository

    repo = PostgresRepository(database_url, hmac_secret)
    if not await repo.check_attachment_storage_readiness():
        raise RuntimeError(
            "Attachment metadata storage is unavailable; refusing to run cleanup without retained-asset protection."
        )
    return await repo.list_referenced_attachment_public_ids()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--older-than-hours", type=int, default=72)
    parser.add_argument("--delete", action="store_true", help="Actually delete listed unreferenced assets")
    args = parser.parse_args()
    if args.older_than_hours < 24:
        parser.error("Use at least 24 hours to protect active demo uploads")
    load_dotenv(Path(__file__).resolve().parents[1] / "evaluation_backend" / ".env")
    if not all(os.environ.get(key) for key in ("CLOUDINARY_CLOUD_NAME", "CLOUDINARY_API_KEY", "CLOUDINARY_API_SECRET")):
        parser.error("Set Cloudinary credentials in the backend environment before running cleanup")
    try:
        protected_ids = asyncio.run(
            _load_protected_public_ids(os.environ.get("DATABASE_URL"), os.environ.get("FEEDBACK_HMAC_SECRET"))
        )
    except Exception as exc:
        raise SystemExit(f"Aborted cleanup: could not verify retained evaluation attachments ({type(exc).__name__}).") from exc

    import cloudinary
    from cloudinary import api
    cloudinary.config(cloud_name=os.environ["CLOUDINARY_CLOUD_NAME"], api_key=os.environ["CLOUDINARY_API_KEY"],
                      api_secret=os.environ["CLOUDINARY_API_SECRET"], secure=True)
    cutoff = datetime.now(timezone.utc) - timedelta(hours=args.older_than_hours)
    candidates = []
    skipped_protected = 0
    for resource_type in ("image", "raw"):
        cursor = None
        while True:
            result = api.resources(type="authenticated", resource_type=resource_type,
                                   prefix=WORKBENCH_UPLOAD_PREFIX, max_results=100, next_cursor=cursor)
            for resource in result.get("resources", []):
                pub_id = resource.get("public_id", "")
                if pub_id in protected_ids:
                    skipped_protected += 1
                    continue
                if is_workbench_asset(resource, cutoff, protected_public_ids=protected_ids):
                    candidates.append((resource_type, pub_id))
            cursor = result.get("next_cursor")
            if not cursor:
                break
    print(
        f"Found {len(candidates)} unreferenced authenticated workbench assets older than {args.older_than_hours} hours "
        f"(protected active/evaluation-referenced assets skipped: {skipped_protected})."
    )
    for resource_type, public_id in candidates:
        print(f"{resource_type}: {public_id}")
    if args.delete:
        summary = delete_workbench_assets(api, candidates, protected_public_ids=protected_ids)
        print(f"Cleanup complete: deleted={summary['deleted']} failed={summary['failed']}.")
    else:
        print("Dry run only. Re-run with --delete after reviewing the list.")


if __name__ == "__main__":
    main()
