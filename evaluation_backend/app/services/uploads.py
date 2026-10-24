"""Backend-controlled document ingestion, pre-upload optimization, and durable attachment resolution.

Files are validated and optimized on the backend before being uploaded to
Cloudinary using server-side credentials and `authenticated` delivery.
Durable metadata and lifecycle states are stored in the repository
(`public.ai_eval_attachments` in PostgreSQL), never in process-local dicts as
the authoritative store.
"""
from __future__ import annotations

import asyncio
import hashlib
import hmac
import io
import json
import logging
import re
import tempfile
import time
import zipfile
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import PurePosixPath, PureWindowsPath
from typing import Any
from uuid import UUID, uuid4

from ..core.config import Settings
from ..core.errors import NotFoundError, PersistenceUnavailable
from ..schemas import AttachmentLifecycleStatus, AttachmentRecord, OptimizationStatus, UploadResponse
from .persistence import MemoryRepository, Repository

logger = logging.getLogger(__name__)

MAX_FILES = 3
WORKBENCH_FOLDER = "immigration-workbench"
WORKBENCH_PREFIX = f"{WORKBENCH_FOLDER}/"
ALLOWED: dict[str, tuple[str | tuple[str, ...], str, str]] = {
    "application/pdf": (".pdf", "raw", "pdf"),
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document": (".docx", "raw", "docx"),
    "image/jpeg": ((".jpg", ".jpeg"), "image", "image"),
    "image/png": (".png", "image", "image"),
    "image/webp": (".webp", "image", "image"),
}
CONTENT_TYPE_ALIASES = {
    "image/jpg": "image/jpeg",
    "image/pjpeg": "image/jpeg",
    "image/x-png": "image/png",
}
EXTENSION_CONTENT_TYPES = {
    ".pdf": "application/pdf",
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".png": "image/png",
    ".webp": "image/webp",
}
FORMAT_LABELS = {
    "application/pdf": "PDF",
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document": "DOCX",
    "image/jpeg": "JPEG",
    "image/png": "PNG",
    "image/webp": "WebP",
}


def normalize_content_type(value: str) -> str:
    normalized = (value or "").split(";", 1)[0].strip().lower()
    return CONTENT_TYPE_ALIASES.get(normalized, normalized)


def _looks_like_docx(data: bytes) -> bool:
    if not data.startswith(b"PK\x03\x04"):
        return False
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            names = {entry.filename for entry in archive.infolist()}
            return "[Content_Types].xml" in names and "word/document.xml" in names
    except (zipfile.BadZipFile, OSError, RuntimeError):
        return False


def detect_content_type(data: bytes) -> str | None:
    if not data:
        return None
    if data.startswith(b"%PDF-"):
        return "application/pdf"
    if _looks_like_docx(data):
        return "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    return None
HANDLE_SECONDS = 3600


@dataclass
class Attachment:
    ref: str
    session_id: str
    public_id: str
    asset_id: str
    resource_type: str
    filename: str
    content_type: str
    size_bytes: int
    expires_at: float
    used: bool = False
    attachment_id: str = ""
    stored_sha256: str | None = None
    original_size_bytes: int | None = None
    original_sha256: str | None = None
    optimization_status: str = "unchanged_original"
    optimization_method: str = "none"
    delivery_type: str = "authenticated"


@dataclass
class PreparedUpload:
    safe_filename: str
    content_type: str
    file_kind: str
    resource_type: str
    original_size_bytes: int
    original_sha256: str
    stored_bytes: bytes
    stored_size_bytes: int
    stored_sha256: str
    optimization_status: OptimizationStatus
    optimization_method: str
    optimization_metadata: dict[str, Any] = field(default_factory=dict)


def normalize_filename(filename: str) -> str:
    if not isinstance(filename, str) or not filename.strip() or "\x00" in filename:
        raise ValueError("Provide a valid file name.")
    # Strip any Unix or Windows directory components.
    posix_name = PurePosixPath(filename.strip()).name
    clean_name = PureWindowsPath(posix_name).name.strip()
    clean_name = re.sub(r"[\x00-\x1f\x7f]+", "", clean_name)
    if not clean_name or clean_name in {".", ".."} or "." not in clean_name:
        raise ValueError("Provide a valid file name with a supported extension.")
    stem, ext = clean_name.rsplit(".", 1)
    safe_stem = re.sub(r"[^A-Za-z0-9._ -]+", "_", stem).strip(" ._") or "document"
    safe_ext = "." + re.sub(r"[^A-Za-z0-9]+", "", ext).lower()
    max_stem = max(1, 180 - len(safe_ext))
    return f"{safe_stem[:max_stem]}{safe_ext}"


def sniff_content(data: bytes, declared: str, *, max_image_pixels: int = 25_000_000) -> bool:
    if not data:
        return False
    declared = normalize_content_type(declared)
    if declared == "application/pdf":
        return data.startswith(b"%PDF-")
    if declared == "image/jpeg":
        signature = data.startswith(b"\xff\xd8\xff")
        image_format = "JPEG"
    elif declared == "image/png":
        signature = data.startswith(b"\x89PNG\r\n\x1a\n")
        image_format = "PNG"
    elif declared == "image/webp":
        signature = len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP"
        image_format = "WEBP"
    else:
        signature = None
        image_format = None
    if image_format:
        if not signature:
            return False
        try:
            from PIL import Image
            with Image.open(io.BytesIO(data)) as image:
                width, height = image.size
                if width <= 0 or height <= 0 or (width * height) > max_image_pixels:
                    return False
                image.verify()
                return image.format == image_format
        except Exception:
            return False
    if declared == "application/vnd.openxmlformats-officedocument.wordprocessingml.document":
        if not data.startswith(b"PK\x03\x04"):
            return False
        try:
            with zipfile.ZipFile(io.BytesIO(data)) as archive:
                entries = archive.infolist()
                if len(entries) > 500 or sum(i.file_size for i in entries) > 50 * 1024 * 1024:
                    return False
                for entry in entries:
                    if entry.filename.startswith("/") or ".." in PurePosixPath(entry.filename).parts:
                        return False
                names = {i.filename for i in entries}
                return ("[Content_Types].xml" in names and "word/document.xml" in names
                        and all(i.file_size <= 10 * 1024 * 1024 for i in entries))
        except (zipfile.BadZipFile, OSError, RuntimeError):
            return False
    return False


def validate_and_optimize_file(
    data: bytes,
    filename: str,
    content_type: str,
    settings: Settings,
    timings: dict[str, int] | None = None,
) -> PreparedUpload:
    timings = {} if timings is None else timings
    t_signature = time.monotonic()
    safe_filename = normalize_filename(filename)
    extension = PurePosixPath(safe_filename).suffix.lower()
    content_type = normalize_content_type(content_type)
    if not content_type:
        content_type = EXTENSION_CONTENT_TYPES.get(extension, "")
    spec = ALLOWED.get(content_type)
    if not spec or not safe_filename.lower().endswith(spec[0]):
        raise ValueError("File type and filename do not match a supported format.")
    if len(data) == 0:
        raise ValueError("Uploaded file is empty.")
    if len(data) > settings.max_upload_bytes:
        raise ValueError("Each file must be 10 MB or smaller.")
    detected = detect_content_type(data)
    if detected is None:
        raise ValueError("The file content is not a recognised supported PDF, DOCX, JPEG, PNG, or WebP file.")
    if detected != content_type:
        raise ValueError(
            f"File content appears to be {FORMAT_LABELS.get(detected, detected)} but the file was declared as "
            f"{FORMAT_LABELS.get(content_type, content_type)}. Upload the correct file or rename it to match its real format."
        )
    if not sniff_content(data, content_type, max_image_pixels=settings.max_image_pixels):
        raise ValueError("The file could not be decoded and appears to be corrupted or malformed.")
    timings["signature_check"] = int((time.monotonic() - t_signature) * 1000)

    _, resource_type, file_kind = spec
    original_size = len(data)
    original_sha256 = hashlib.sha256(data).hexdigest()

    if file_kind == "image":
        t_optimize = time.monotonic()
        from PIL import Image, ImageOps

        try:
            with Image.open(io.BytesIO(data)) as raw_img:
                raw_img.load()
                orig_w, orig_h = raw_img.size
                if orig_w <= 0 or orig_h <= 0 or (orig_w * orig_h) > settings.max_image_pixels:
                    raise ValueError("Image dimensions exceed safe processing limits.")
                transposed = ImageOps.exif_transpose(raw_img)
                work_img = transposed.copy()
        except ValueError:
            raise
        except Exception as exc:
            raise ValueError("The uploaded image is corrupted or could not be decoded.") from exc

        resized = False
        max_dim = settings.upload_image_max_dimension
        if max(work_img.size) > max_dim:
            work_img.thumbnail((max_dim, max_dim), Image.Resampling.LANCZOS)
            resized = True
        new_w, new_h = work_img.size

        out_buf = io.BytesIO()
        if content_type == "image/jpeg":
            if work_img.mode not in ("RGB", "L"):
                work_img = work_img.convert("RGB")
            work_img.save(out_buf, format="JPEG", quality=settings.upload_jpeg_quality, optimize=True, progressive=True)
        elif content_type == "image/png":
            if work_img.mode not in ("RGB", "RGBA", "L", "LA", "P"):
                work_img = work_img.convert("RGBA")
            work_img.save(out_buf, format="PNG", optimize=True, compress_level=9)
        else:
            if work_img.mode not in ("RGB", "RGBA"):
                work_img = work_img.convert("RGBA" if "A" in work_img.mode else "RGB")
            work_img.save(out_buf, format="WEBP", quality=settings.upload_webp_quality, method=4)
        work_img.close()
        candidate_bytes = out_buf.getvalue()

        if 0 < len(candidate_bytes) < original_size:
            stored_bytes = candidate_bytes
            stored_size = len(candidate_bytes)
            stored_sha256 = hashlib.sha256(candidate_bytes).hexdigest()
            opt_status = OptimizationStatus.optimized
            opt_method = "pillow_resize_and_reencode" if resized else "pillow_reencode_strip_metadata"
            opt_meta: dict[str, Any] = {
                "optimized": True,
                "resized": resized,
                "original_width": orig_w,
                "original_height": orig_h,
                "stored_width": new_w,
                "stored_height": new_h,
                "bytes_saved": original_size - stored_size,
            }
        else:
            stored_bytes = data
            stored_size = original_size
            stored_sha256 = original_sha256
            opt_status = OptimizationStatus.unchanged_original
            opt_method = "original_retained_no_size_reduction"
            opt_meta = {
                "optimized": False,
                "resized": False,
                "reason": "candidate_not_smaller",
                "original_width": orig_w,
                "original_height": orig_h,
                "stored_width": orig_w,
                "stored_height": orig_h,
                "bytes_saved": 0,
            }
        timings["image_optimization"] = int((time.monotonic() - t_optimize) * 1000)
        return PreparedUpload(
            safe_filename=safe_filename,
            content_type=content_type,
            file_kind=file_kind,
            resource_type=resource_type,
            original_size_bytes=original_size,
            original_sha256=original_sha256,
            stored_bytes=stored_bytes,
            stored_size_bytes=stored_size,
            stored_sha256=stored_sha256,
            optimization_status=opt_status,
            optimization_method=opt_method,
            optimization_metadata=opt_meta,
        )

    if file_kind == "pdf":
        from pypdf import PdfReader

        try:
            reader = PdfReader(io.BytesIO(data), strict=True)
            if reader.is_encrypted:
                raise ValueError("Password-protected PDFs are not supported. Remove the password and upload again.")
            page_count = len(reader.pages)
            if page_count == 0:
                raise ValueError("The PDF contains no pages.")
            if page_count > settings.max_pdf_pages:
                raise ValueError(f"PDFs must have {settings.max_pdf_pages} pages or fewer.")
        except ValueError:
            raise
        except Exception as exc:
            raise ValueError("The PDF is corrupted or could not be read.") from exc

        return PreparedUpload(
            safe_filename=safe_filename,
            content_type=content_type,
            file_kind=file_kind,
            resource_type=resource_type,
            original_size_bytes=original_size,
            original_sha256=original_sha256,
            stored_bytes=data,
            stored_size_bytes=original_size,
            stored_sha256=original_sha256,
            optimization_status=OptimizationStatus.unchanged_original,
            optimization_method="original_retained_lossless_policy",
            optimization_metadata={"optimized": False, "page_count": page_count, "bytes_saved": 0},
        )

    # DOCX validation: verify container can be parsed by python-docx.
    from docx import Document

    try:
        Document(io.BytesIO(data))
    except Exception as exc:
        raise ValueError("The Word document is corrupted or could not be read.") from exc

    return PreparedUpload(
        safe_filename=safe_filename,
        content_type=content_type,
        file_kind=file_kind,
        resource_type=resource_type,
        original_size_bytes=original_size,
        original_sha256=original_sha256,
        stored_bytes=data,
        stored_size_bytes=original_size,
        stored_sha256=original_sha256,
        optimization_status=OptimizationStatus.unchanged_original,
        optimization_method="original_retained_verified_container",
        optimization_metadata={"optimized": False, "bytes_saved": 0},
    )


class UploadManager:
    def __init__(self, settings: Settings, repository: Repository | None = None):
        self.settings = settings
        self.repository: Repository = repository or MemoryRepository(settings.feedback_hmac_secret or "dev-hmac-secret")
        # Legacy test-only fallback map when unit tests insert Attachment fixtures directly.
        self.attachments: dict[str, Attachment] = {}

    @property
    def configured(self) -> bool:
        return bool(
            self.settings.cloudinary_cloud_name
            and self.settings.cloudinary_api_key
            and self.settings.cloudinary_api_secret
        )

    def _signing_secret(self) -> str:
        secret = self.settings.feedback_hmac_secret or getattr(self.repository, "hmac_secret", None)
        if not secret:
            raise PersistenceUnavailable("FEEDBACK_HMAC_SECRET is required for attachment authorization.")
        return secret

    def make_attachment_ref(self, attachment_id: str, session_id: str) -> str:
        uuid_hex = UUID(attachment_id).hex
        session_hash = self.repository.hash_session(session_id)
        mac = hmac.new(
            self._signing_secret().encode(),
            f"attachment:{uuid_hex}:{session_hash}".encode(),
            hashlib.sha256,
        ).hexdigest()[:32]
        return f"{uuid_hex}.{mac}"

    def parse_and_verify_ref(self, ref: str, session_id: str) -> str | None:
        if not isinstance(ref, str) or "." not in ref:
            return None
        uuid_hex, supplied_mac = ref.split(".", 1)
        if not re.fullmatch(r"[a-f0-9]{32}", uuid_hex) or not re.fullmatch(r"[a-f0-9]{32}", supplied_mac):
            return None
        session_hash = self.repository.hash_session(session_id)
        expected_mac = hmac.new(
            self._signing_secret().encode(),
            f"attachment:{uuid_hex}:{session_hash}".encode(),
            hashlib.sha256,
        ).hexdigest()[:32]
        if not hmac.compare_digest(supplied_mac, expected_mac):
            return None
        return str(UUID(hex=uuid_hex))

    def to_upload_response(self, record: AttachmentRecord, session_id: str, timings_ms: dict[str, int] | None = None) -> UploadResponse:
        ref = self.make_attachment_ref(record.attachment_id, session_id)
        return UploadResponse(
            attachment_ref=ref,
            attachment_id=record.attachment_id,
            filename=record.filename,
            content_type=record.content_type,
            file_kind=record.file_kind,
            original_size_bytes=record.original_size_bytes,
            stored_size_bytes=record.stored_size_bytes,
            bytes_saved=max(0, record.original_size_bytes - record.stored_size_bytes),
            optimization_status=record.optimization_status,
            optimization_method=record.optimization_method,
            status=record.status,
            expires_at=record.expires_at,
            timings_ms=dict(timings_ms or {}),
        )

    def _configure_cloudinary(self):
        import cloudinary

        cloudinary.config(
            cloud_name=self.settings.cloudinary_cloud_name,
            api_key=self.settings.cloudinary_api_key,
            api_secret=self.settings.cloudinary_api_secret,
            secure=True,
        )
        return cloudinary

    def _upload_to_cloudinary(self, record: AttachmentRecord, payload_bytes: bytes) -> tuple[str, int]:
        self._configure_cloudinary()
        from cloudinary import uploader

        cloud_public_id = record.cloudinary_public_id.removeprefix(WORKBENCH_PREFIX)
        with tempfile.SpooledTemporaryFile(max_size=1024 * 1024) as temp_stream:
            temp_stream.write(payload_bytes)
            temp_stream.seek(0)
            result = uploader.upload(
                temp_stream,
                public_id=cloud_public_id,
                folder=WORKBENCH_FOLDER,
                resource_type=record.cloudinary_resource_type,
                type="authenticated",
                overwrite=False,
                timeout=25,
                context=f"attachment_id={record.attachment_id}|sha256={record.stored_sha256}",
            )
        if not isinstance(result, dict):
            raise ValueError("Invalid storage upload response.")
        asset_id = result.get("asset_id")
        returned_public_id = result.get("public_id")
        returned_resource_type = result.get("resource_type")
        returned_type = result.get("type")
        returned_bytes = result.get("bytes")
        version = result.get("version")
        if (
            not isinstance(asset_id, str)
            or not asset_id
            or returned_public_id != record.cloudinary_public_id
            or returned_resource_type != record.cloudinary_resource_type
            or returned_type != "authenticated"
            or returned_bytes != record.stored_size_bytes
            or not isinstance(version, int)
            or version <= 0
        ):
            raise ValueError("Storage service upload metadata did not match expected asset constraints.")
        return asset_id, version

    def _delete_cloudinary_asset(self, public_id: str, resource_type: str) -> bool:
        if not public_id.startswith(WORKBENCH_PREFIX) or ".." in public_id:
            return False
        try:
            self._configure_cloudinary()
            from cloudinary import api

            api.delete_resources([public_id], resource_type=resource_type, type="authenticated", invalidate=True)
            return True
        except Exception as exc:
            logger.warning(
                "Compensating Cloudinary delete failed public_id=%s resource_type=%s exception_type=%s",
                public_id, resource_type, type(exc).__name__,
            )
            return False

    async def ingest_upload(
        self,
        *,
        session_id: str,
        filename: str,
        content_type: str,
        data: bytes,
        idempotency_key: str | None = None,
    ) -> UploadResponse:
        if not session_id or len(session_id) < 32 or not re.fullmatch(r"[a-f0-9]+", session_id):
            raise ValueError("A valid session identifier is required for document upload.")
        if not self.configured:
            raise RuntimeError("Cloudinary upload is not configured.")
        if not await self.repository.check_attachment_storage_readiness():
            raise PersistenceUnavailable("Persistent attachment storage is unavailable.")

        t_total = time.monotonic()
        timings: dict[str, int] = {}
        prepared = validate_and_optimize_file(data, filename, content_type, self.settings, timings)
        session_hash = self.repository.hash_session(session_id)
        effective_idem = (
            idempotency_key.strip()[:128]
            if idempotency_key and len(idempotency_key.strip()) >= 8
            else hashlib.sha256(f"{prepared.safe_filename}:{prepared.content_type}:{prepared.original_sha256}".encode()).hexdigest()
        )
        now = datetime.now(timezone.utc)
        t_lookup = time.monotonic()
        # The idempotency lookup and the per-session limit check are independent
        # reads; run them concurrently to halve the remote round-trip cost
        # (measured as the dominant upload stage).
        existing, active = await asyncio.gather(
            self.repository.get_attachment_by_idempotency(session_hash, effective_idem),
            self.repository.list_active_session_attachments(session_hash, now),
        )
        if existing is not None:
            if existing.status == AttachmentLifecycleStatus.ready and existing.expires_at > now:
                timings["total"] = int((time.monotonic() - t_total) * 1000)
                return self.to_upload_response(existing, session_id, timings)
            if existing.status == AttachmentLifecycleStatus.uploading and existing.expires_at > now:
                raise ValueError("An identical upload is currently in progress for this session.")
            # Allow retry after a failed or expired attempt by scoping a new idempotency suffix.
            effective_idem = hashlib.sha256(f"{effective_idem}:{uuid4().hex}".encode()).hexdigest()

        if (
            len(active) >= MAX_FILES
            or sum(item.stored_size_bytes for item in active) + prepared.stored_size_bytes > self.settings.max_upload_total_bytes
        ):
            raise ValueError("An execution supports up to three files and 20 MB combined.")
        timings["storage_lookup"] = int((time.monotonic() - t_lookup) * 1000)

        attachment_id = str(uuid4())
        ext = ".pdf" if content_type == "application/pdf" else ".docx"
        public_id = f"{WORKBENCH_PREFIX}{UUID(attachment_id).hex}" + (ext if prepared.resource_type == "raw" else "")
        expires_at = now + timedelta(seconds=self.settings.attachment_ttl_seconds)

        initial_record = AttachmentRecord(
            attachment_id=attachment_id,
            session_hash=session_hash,
            idempotency_key=effective_idem,
            filename=prepared.safe_filename,
            content_type=prepared.content_type,
            file_kind=prepared.file_kind,
            original_size_bytes=prepared.original_size_bytes,
            original_sha256=prepared.original_sha256,
            stored_size_bytes=prepared.stored_size_bytes,
            stored_sha256=prepared.stored_sha256,
            optimization_status=prepared.optimization_status,
            optimization_method=prepared.optimization_method,
            optimization_metadata=prepared.optimization_metadata,
            cloudinary_asset_id=None,
            cloudinary_public_id=public_id,
            cloudinary_resource_type=prepared.resource_type,
            cloudinary_version=None,
            delivery_type="authenticated",
            status=AttachmentLifecycleStatus.uploading,
            failure_code=None,
            created_at=now,
            updated_at=now,
            expires_at=expires_at,
        )
        t_insert = time.monotonic()
        created = await self.repository.create_attachment(initial_record)
        if created.attachment_id != attachment_id:
            if created.status == AttachmentLifecycleStatus.ready and created.expires_at > now:
                timings["record_insert"] = int((time.monotonic() - t_insert) * 1000)
                timings["total"] = int((time.monotonic() - t_total) * 1000)
                return self.to_upload_response(created, session_id, timings)
            raise ValueError("An identical upload is currently in progress for this session.")
        timings["record_insert"] = int((time.monotonic() - t_insert) * 1000)

        t_cloud = time.monotonic()
        try:
            asset_id, version = self._upload_to_cloudinary(created, prepared.stored_bytes)
        except Exception as exc:
            logger.warning(
                "Cloudinary upload failed attachment_id=%s exception_type=%s",
                attachment_id, type(exc).__name__,
            )
            self._delete_cloudinary_asset(public_id, prepared.resource_type)
            try:
                await self.repository.update_attachment_status(
                    attachment_id,
                    status=AttachmentLifecycleStatus.failed,
                    failure_code="cloudinary_upload_failed",
                )
            except Exception:
                pass
            raise ValueError("The uploaded file could not be stored privately. Please try again.") from exc
        timings["cloudinary_upload"] = int((time.monotonic() - t_cloud) * 1000)

        t_finalize = time.monotonic()
        try:
            ready_record = await self.repository.update_attachment_status(
                attachment_id,
                status=AttachmentLifecycleStatus.ready,
                cloudinary_asset_id=asset_id,
                cloudinary_version=version,
                failure_code=None,
            )
        except Exception as exc:
            deleted = self._delete_cloudinary_asset(public_id, prepared.resource_type)
            if not deleted:
                logger.error(
                    "Orphan reconciliation required attachment_id=%s public_id=%s resource_type=%s",
                    attachment_id, public_id, prepared.resource_type,
                )
            raise PersistenceUnavailable("Attachment metadata could not be finalized in persistent storage.") from exc
        timings["finalize_record"] = int((time.monotonic() - t_finalize) * 1000)
        timings["total"] = int((time.monotonic() - t_total) * 1000)
        logger.info("upload_timing attachment_id=%s timings_ms=%s", attachment_id, json.dumps(timings, sort_keys=True))
        return self.to_upload_response(ready_record, session_id, timings)

    @staticmethod
    def _record_to_attachment(record: AttachmentRecord, ref: str, session_id: str) -> Attachment:
        return Attachment(
            ref=ref,
            session_id=session_id,
            public_id=record.cloudinary_public_id,
            asset_id=record.cloudinary_asset_id or "",
            resource_type=record.cloudinary_resource_type,
            filename=record.filename,
            content_type=record.content_type,
            size_bytes=record.stored_size_bytes,
            expires_at=record.expires_at.timestamp(),
            used=False,
            attachment_id=record.attachment_id,
            stored_sha256=record.stored_sha256,
            original_size_bytes=record.original_size_bytes,
            original_sha256=record.original_sha256,
            optimization_status=record.optimization_status.value,
            optimization_method=record.optimization_method,
            delivery_type=record.delivery_type,
        )

    async def resolve_async(self, refs: list[str], session_id: str) -> list[Attachment]:
        if not session_id:
            raise ValueError("An uploaded file reference is invalid, expired, or unauthorized. Upload the file again.")
        if len(refs) > MAX_FILES or len(set(refs)) != len(refs):
            raise ValueError("Use up to three distinct uploaded files.")
        session_hash = self.repository.hash_session(session_id)
        now = datetime.now(timezone.utc)
        now_ts = time.time()
        total = 0
        found: list[Attachment] = []

        for ref in refs:
            attachment_id = self.parse_and_verify_ref(ref, session_id)
            if attachment_id is not None:
                try:
                    record = await self.repository.get_attachment(attachment_id)
                except NotFoundError as exc:
                    raise ValueError("An uploaded file reference is invalid, expired, or unauthorized. Upload the file again.") from exc
                if (
                    record.session_hash != session_hash
                    or record.status != AttachmentLifecycleStatus.ready
                    or record.expires_at <= now
                    or not record.cloudinary_public_id.startswith(WORKBENCH_PREFIX)
                    or record.delivery_type != "authenticated"
                ):
                    raise ValueError("An uploaded file reference is invalid, expired, or unauthorized. Upload the file again.")
                item = self._record_to_attachment(record, ref, session_id)
            else:
                # Fallback for unit tests that populate `manager.attachments[ref]` directly.
                item = self.attachments.get(ref)
                if not item or item.session_id != session_id or item.expires_at < now_ts or item.used:
                    raise ValueError("An uploaded file reference is invalid, expired, or unauthorized. Upload the file again.")
            total += item.size_bytes
            found.append(item)

        if total > self.settings.max_upload_total_bytes:
            raise ValueError("Combined file size must be 20 MB or smaller.")
        return found

    def resolve(self, refs: list[str], session_id: str, *, claim: bool = False) -> list[Attachment]:
        """Synchronous resolution helper for in-memory/test callers."""
        if not session_id:
            raise ValueError("An uploaded file reference is invalid, expired, or already used. Upload the file again.")
        if len(refs) > MAX_FILES or len(set(refs)) != len(refs):
            raise ValueError("Use up to three distinct uploaded files.")
        now = datetime.now(timezone.utc)
        now_ts = time.time()
        self.attachments = {k: v for k, v in self.attachments.items() if v.expires_at >= now_ts}
        total = 0
        found: list[Attachment] = []
        session_hash = self.repository.hash_session(session_id) if getattr(self.repository, "hmac_secret", None) else ""

        for ref in refs:
            attachment_id = self.parse_and_verify_ref(ref, session_id) if session_hash else None
            if attachment_id is not None and isinstance(self.repository, MemoryRepository):
                record = self.repository.attachments.get(attachment_id)
                if (
                    not record
                    or record.session_hash != session_hash
                    or record.status != AttachmentLifecycleStatus.ready
                    or record.expires_at <= now
                ):
                    raise ValueError("An uploaded file reference is invalid, expired, or already used. Upload the file again.")
                item = self._record_to_attachment(record, ref, session_id)
            else:
                item = self.attachments.get(ref)
                if not item or item.session_id != session_id or item.expires_at < now_ts or item.used:
                    raise ValueError("An uploaded file reference is invalid, expired, or already used. Upload the file again.")
            total += item.size_bytes
            found.append(item)

        if total > self.settings.max_upload_total_bytes:
            raise ValueError("Combined file size must be 20 MB or smaller.")
        if claim:
            for item in found:
                if item.ref in self.attachments:
                    item.used = True
        return found
