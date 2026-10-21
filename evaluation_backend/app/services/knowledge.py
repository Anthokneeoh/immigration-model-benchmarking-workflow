import json
from pathlib import Path

KNOWLEDGE_ROOT = Path(__file__).resolve().parents[1] / "knowledge"
SOURCE_STATUSES = {"draft", "in_review", "approved", "rejected", "retired"}


def load_references(workflow_key: str, *, max_chars: int = 3000) -> tuple[list[dict], str]:
    """Only load explicitly approved docs linked to this workflow; references are guidance, never evidence."""
    manifest = json.loads((KNOWLEDGE_ROOT / "manifest.json").read_text(encoding="utf-8"))
    result, remaining = [], max_chars
    for entry in manifest["sources"]:
        if entry.get("status") not in SOURCE_STATUSES or workflow_key not in entry.get("workflows", ()) or entry["status"] != "approved":
            continue
        path = (KNOWLEDGE_ROOT / entry["path"]).resolve()
        if KNOWLEDGE_ROOT.resolve() not in path.parents or not path.is_file():
            continue
        body = path.read_text(encoding="utf-8")[:remaining]
        if body:
            result.append({"source_id":entry["source_id"],"version":entry["version"],"owner":entry["owner"],"review_date":entry["review_date"],"text":body})
            remaining -= len(body)
        if remaining <= 0: break
    provenance = ", ".join(f"{x['source_id']}@{x['version']}" for x in result) or "none"
    return result, provenance
