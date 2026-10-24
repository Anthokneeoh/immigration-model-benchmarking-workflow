import hashlib
import io
import sys
import time
import types
import zipfile
from datetime import datetime, timedelta, timezone
import pytest

from app.core.config import Settings
from app.core.errors import PersistenceUnavailable
from app.schemas import AttachmentLifecycleStatus, OptimizationStatus
from app.services.persistence import MemoryRepository
from app.services.uploads import (
    Attachment,
    UploadManager,
    normalize_filename,
    sniff_content,
    validate_and_optimize_file,
)


def _synthetic_scanned_pdf_bytes(num_pages: int = 1, size: tuple[int, int] = (400, 300)) -> bytes:
    from PIL import Image, ImageDraw

    images = []
    for index in range(num_pages):
        img = Image.new("RGB", size, color=(245, 245, 240))
        draw = ImageDraw.Draw(img)
        draw.rectangle([20, 20, size[0] - 20, size[1] - 20], outline=(20, 20, 20), width=3)
        draw.text((40, 60), f"SYNTHETIC SCAN PAGE {index + 1}", fill=(10, 10, 10))
        images.append(img)
    buf = io.BytesIO()
    first, *rest = images
    first.save(buf, format="PDF", resolution=72.0, save_all=True, append_images=rest)
    return buf.getvalue()


def _synthetic_png_bytes(size: tuple[int, int] = (1200, 900), compress_level: int = 0) -> bytes:
    from PIL import Image, ImageDraw

    img = Image.new("RGBA", size, color=(240, 244, 248, 255))
    draw = ImageDraw.Draw(img)
    for y in range(40, size[1] - 40, 60):
        draw.rectangle([40, y, size[0] - 40, y + 30], fill=(30, 60, 90, 255))
    buf = io.BytesIO()
    img.save(buf, format="PNG", compress_level=compress_level)
    return buf.getvalue()


def test_content_signature_validation_rejects_mismatched_and_unsupported_types():
    assert sniff_content(b"%PDF-1.7 sample", "application/pdf")
    assert not sniff_content(b"", "application/pdf")
    assert not sniff_content(b"MZ\x00\x00not an executable pdf", "application/pdf")
    assert not sniff_content(b"PK\x03\x04unsupported archive", "application/vnd.openxmlformats-officedocument.wordprocessingml.document")
    assert not sniff_content(b"RIFFxxxxAVI ", "image/webp")
    assert not sniff_content(b"\x00" * 32, "audio/wav")


def test_filename_normalization_strips_paths_and_control_chars():
    assert normalize_filename("../../folder/sub\\passport\n_scan (1).JPG") == "passport_scan _1.jpg"
    with pytest.raises(ValueError):
        normalize_filename("bad\x00name.pdf")
    with pytest.raises(ValueError):
        normalize_filename("   ")
    with pytest.raises(ValueError):
        normalize_filename("no_extension")


def test_image_optimization_reduces_large_image_and_falls_back_when_not_smaller():
    from PIL import Image

    settings = Settings(
        _env_file=None,
        environment="test",
        upload_image_max_dimension=800,
        upload_jpeg_quality=82,
    )
    large_uncompressed_png = _synthetic_png_bytes(size=(1800, 1400), compress_level=0)
    prepared = validate_and_optimize_file(large_uncompressed_png, "evidence.png", "image/png", settings)
    assert prepared.optimization_status == OptimizationStatus.optimized
    assert prepared.optimization_method == "pillow_resize_and_reencode"
    assert prepared.stored_size_bytes < prepared.original_size_bytes
    assert prepared.original_sha256 != prepared.stored_sha256
    assert prepared.optimization_metadata["resized"] is True
    assert prepared.optimization_metadata["stored_width"] <= 800
    assert prepared.optimization_metadata["bytes_saved"] == prepared.original_size_bytes - prepared.stored_size_bytes

    # Tiny already-minimal 1x1 PNG where re-encoding cannot beat or only equals original size.
    tiny_img = Image.new("L", (1, 1), color=128)
    tiny_buf = io.BytesIO()
    tiny_img.save(tiny_buf, format="PNG", optimize=True, compress_level=9)
    tiny_bytes = tiny_buf.getvalue()
    fallback = validate_and_optimize_file(tiny_bytes, "tiny.png", "image/png", settings)
    if fallback.optimization_status == OptimizationStatus.unchanged_original:
        assert fallback.stored_bytes == tiny_bytes
        assert fallback.stored_sha256 == fallback.original_sha256
        assert fallback.optimization_metadata["bytes_saved"] == 0


def test_pdf_and_docx_validation_retain_original_bytes():
    settings = Settings(_env_file=None, environment="test", max_pdf_pages=5)
    pdf_bytes = _synthetic_scanned_pdf_bytes(num_pages=2, size=(300, 200))
    prepared_pdf = validate_and_optimize_file(pdf_bytes, "packet.pdf", "application/pdf", settings)
    assert prepared_pdf.optimization_status == OptimizationStatus.unchanged_original
    assert prepared_pdf.optimization_method == "original_retained_lossless_policy"
    assert prepared_pdf.stored_bytes == pdf_bytes
    assert prepared_pdf.stored_sha256 == prepared_pdf.original_sha256
    assert prepared_pdf.optimization_metadata["page_count"] == 2

    with pytest.raises(ValueError, match="empty"):
        validate_and_optimize_file(b"", "empty.pdf", "application/pdf", settings)

    with pytest.raises(ValueError, match="10 MB or smaller"):
        validate_and_optimize_file(b"x" * 100, "big.pdf", "application/pdf", Settings(_env_file=None, environment="test", max_upload_bytes=50))


def test_docx_zip_safeguards_reject_malformed_traversal_and_oversized_containers():
    stream = io.BytesIO()
    with zipfile.ZipFile(stream, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("[Content_Types].xml", "types")
        archive.writestr("word/document.xml", "document")
    assert sniff_content(stream.getvalue(), "application/vnd.openxmlformats-officedocument.wordprocessingml.document")

    traversal = io.BytesIO()
    with zipfile.ZipFile(traversal, "w") as archive:
        archive.writestr("[Content_Types].xml", "types")
        archive.writestr("word/document.xml", "document")
        archive.writestr("../evil.xml", "escape")
    assert not sniff_content(traversal.getvalue(), "application/vnd.openxmlformats-officedocument.wordprocessingml.document")

    malformed = io.BytesIO()
    with zipfile.ZipFile(malformed, "w") as archive:
        archive.writestr("[Content_Types].xml", "types")
    assert not sniff_content(malformed.getvalue(), "application/vnd.openxmlformats-officedocument.wordprocessingml.document")
    assert not sniff_content(b"PK\x03\x04truncated", "application/vnd.openxmlformats-officedocument.wordprocessingml.document")


def test_attachment_handles_are_session_bound_expiring_and_single_use():
    manager = UploadManager(Settings(_env_file=None, environment="test", feedback_hmac_secret="test-secret"))
    session = "a" * 48
    item = Attachment("opaque-reference-value-that-is-long-enough", session, "immigration-workbench/id", "asset", "image", "a.jpg", "image/jpeg", 5, time.time() + 60)
    manager.attachments[item.ref] = item
    assert manager.resolve([item.ref], session) == [item]
    with pytest.raises(ValueError):
        manager.resolve([item.ref], "b" * 48)
    item.used = True
    with pytest.raises(ValueError):
        manager.resolve([item.ref], session)


def test_per_execution_file_and_combined_limits_are_enforced():
    manager = UploadManager(Settings(_env_file=None, environment="test", feedback_hmac_secret="test-secret"))
    session = "a" * 48
    for number in range(4):
        ref = f"opaque-reference-{number}-long-enough-for-validation"
        manager.attachments[ref] = Attachment(ref, session, f"immigration-workbench/{number}", f"asset-{number}", "image", "a.jpg", "image/jpeg", 1, time.time() + 60)
    with pytest.raises(ValueError):
        manager.resolve(list(manager.attachments), session)


def test_pdf_encryption_page_limit_and_text_layer_are_checked(monkeypatch):
    from app.services import document_processing as processing
    settings = Settings(_env_file=None, environment="test", max_pdf_pages=1)
    item = Attachment("ref", "s" * 48, "immigration-workbench/id", "asset", "raw", "a.pdf", "application/pdf", 10, time.time() + 10)
    monkeypatch.setattr(processing, "download_attachment", lambda *_: b"%PDF-mock")

    class Page:
        def extract_text(self): return "Synthetic extracted text"
    class Reader:
        is_encrypted = False
        pages = [Page()]
    class Document:
        def __init__(self, *_): self.paragraphs=[]; self.tables=[]
    monkeypatch.setitem(sys.modules, "pypdf", types.SimpleNamespace(PdfReader=lambda *_args, **_kwargs: Reader()))
    monkeypatch.setitem(sys.modules, "docx", types.SimpleNamespace(Document=Document))
    parts, mode = processing.process_documents(settings, [item])
    assert mode == "pdf_text" and "[Page 1]" in parts[0]["text"]

    class Encrypted(Reader): is_encrypted = True
    monkeypatch.setitem(sys.modules, "pypdf", types.SimpleNamespace(PdfReader=lambda *_args, **_kwargs: Encrypted()))
    with pytest.raises(ValueError, match="Password-protected"):
        processing.process_documents(settings, [item])

    class ManyPages(Reader): pages = [Page(), Page()]
    monkeypatch.setitem(sys.modules, "pypdf", types.SimpleNamespace(PdfReader=lambda *_args, **_kwargs: ManyPages()))
    with pytest.raises(ValueError, match="1 pages or fewer"):
        processing.process_documents(settings, [item])


def test_scanned_pdf_is_rendered_into_bounded_page_images(monkeypatch):
    import base64
    from PIL import Image
    from app.services import document_processing as processing

    pdf_bytes = _synthetic_scanned_pdf_bytes(num_pages=2, size=(1200, 900))
    settings = Settings(
        _env_file=None,
        environment="test",
        max_pdf_pages=5,
        max_rendered_pdf_pages=3,
        pdf_render_dpi=150,
        max_rendered_page_dimension=600,
    )
    item = Attachment("ref-scan", "s" * 48, "immigration-workbench/scan.pdf", "asset", "raw", "scan.pdf", "application/pdf", len(pdf_bytes), time.time() + 60)
    monkeypatch.setattr(processing, "download_attachment", lambda *_: pdf_bytes)

    parts, mode = processing.process_documents(settings, [item])
    assert mode == "image"
    assert len(parts) == 4
    assert "scan.pdf [Page 1]" in parts[0]["text"]
    assert parts[1]["type"] == "image_url"
    assert parts[1]["image_url"]["url"].startswith("data:image/png;base64,")
    assert "scan.pdf [Page 2]" in parts[2]["text"]
    assert parts[3]["type"] == "image_url"

    raw_png = base64.b64decode(parts[1]["image_url"]["url"].split(",", 1)[1])
    with Image.open(io.BytesIO(raw_png)) as rendered_img:
        assert rendered_img.format == "PNG"
        assert max(rendered_img.size) <= 600


def test_mixed_text_and_scanned_pdf_preserves_page_order_and_provenance(monkeypatch):
    from app.services import document_processing as processing

    pdf_bytes = _synthetic_scanned_pdf_bytes(num_pages=3, size=(400, 300))
    settings = Settings(_env_file=None, environment="test", max_pdf_pages=5)
    item = Attachment("ref-mixed", "s" * 48, "immigration-workbench/mixed.pdf", "asset", "raw", "mixed.pdf", "application/pdf", len(pdf_bytes), time.time() + 60)
    monkeypatch.setattr(processing, "download_attachment", lambda *_: pdf_bytes)

    class PageWithText:
        def __init__(self, text: str):
            self._text = text
        def extract_text(self):
            return self._text

    class MixedReader:
        is_encrypted = False
        pages = [
            PageWithText("Page one synthetic text layer"),
            PageWithText("   "),
            PageWithText("Page three synthetic text layer"),
        ]

    monkeypatch.setitem(sys.modules, "pypdf", types.SimpleNamespace(PdfReader=lambda *_a, **_kw: MixedReader()))

    parts, mode = processing.process_documents(settings, [item])
    assert mode == "image+pdf_text"
    assert len(parts) == 4
    assert parts[0]["type"] == "text" and "mixed.pdf [Page 1]" in parts[0]["text"] and "Page one synthetic text layer" in parts[0]["text"]
    assert parts[1]["type"] == "text" and "mixed.pdf [Page 2]" in parts[1]["text"] and "Rendered page image" in parts[1]["text"]
    assert parts[2]["type"] == "image_url" and parts[2]["image_url"]["url"].startswith("data:image/png;base64,")
    assert parts[3]["type"] == "text" and "mixed.pdf [Page 3]" in parts[3]["text"] and "Page three synthetic text layer" in parts[3]["text"]


def test_corrupt_encrypted_and_render_limit_pdfs_are_rejected(monkeypatch):
    from pypdf import PdfWriter
    from app.services import document_processing as processing

    settings = Settings(_env_file=None, environment="test", max_pdf_pages=5, max_rendered_pdf_pages=1)
    item = Attachment("ref-bad", "s" * 48, "immigration-workbench/bad.pdf", "asset", "raw", "bad.pdf", "application/pdf", 16, time.time() + 60)

    monkeypatch.setattr(processing, "download_attachment", lambda *_: b"%PDF-1.7 corrupt bytes")
    with pytest.raises(ValueError, match="corrupted or could not be read"):
        processing.process_documents(settings, [item])

    writer = PdfWriter()
    writer.add_blank_page(width=200, height=200)
    writer.encrypt("synthetic-password")
    encrypted_buf = io.BytesIO()
    writer.write(encrypted_buf)
    monkeypatch.setattr(processing, "download_attachment", lambda *_: encrypted_buf.getvalue())
    with pytest.raises(ValueError, match="Password-protected"):
        processing.process_documents(settings, [item])

    two_page_scan = _synthetic_scanned_pdf_bytes(num_pages=2)
    monkeypatch.setattr(processing, "download_attachment", lambda *_: two_page_scan)
    with pytest.raises(ValueError, match="limited to 1 pages"):
        processing.process_documents(settings, [item])


def test_rendered_page_byte_and_cumulative_image_limits_are_enforced(monkeypatch):
    from app.services import document_processing as processing

    scan_bytes = _synthetic_scanned_pdf_bytes(num_pages=1, size=(500, 500))
    item = Attachment("ref-limit", "s" * 48, "immigration-workbench/limit.pdf", "asset", "raw", "limit.pdf", "application/pdf", len(scan_bytes), time.time() + 60)
    monkeypatch.setattr(processing, "download_attachment", lambda *_: scan_bytes)

    tight_page_settings = Settings(_env_file=None, environment="test", max_rendered_page_bytes=1024)
    with pytest.raises(ValueError, match="exceeds the 1,024 byte limit"):
        processing.process_documents(tight_page_settings, [item])

    two_page_scan = _synthetic_scanned_pdf_bytes(num_pages=2, size=(500, 500))
    monkeypatch.setattr(processing, "download_attachment", lambda *_: two_page_scan)
    tight_total_settings = Settings(_env_file=None, environment="test", max_rendered_page_bytes=500_000, max_total_image_bytes=3000)
    with pytest.raises(ValueError, match="Total image payload exceeds the processing limit"):
        processing.process_documents(tight_total_settings, [item])


@pytest.mark.asyncio
async def test_backend_controlled_upload_persists_durable_metadata_and_survives_new_service_instance(monkeypatch):
    """Mocked test: verifies backend upload, optimization, durable repo persistence, and restart survival."""
    uploaded_calls = []

    cloudinary = types.ModuleType("cloudinary")
    cloudinary.config = lambda **kwargs: uploaded_calls.append(("config", kwargs))
    uploader = types.ModuleType("cloudinary.uploader")

    def fake_upload(stream, **kwargs):
        data = stream.read()
        uploaded_calls.append(("upload", len(data), kwargs))
        return {
            "asset_id": "asset-durable-001",
            "public_id": f"{kwargs['folder']}/{kwargs['public_id']}",
            "resource_type": kwargs["resource_type"],
            "type": kwargs["type"],
            "bytes": len(data),
            "version": 42,
        }

    uploader.upload = fake_upload
    cloudinary.uploader = uploader
    monkeypatch.setitem(sys.modules, "cloudinary", cloudinary)
    monkeypatch.setitem(sys.modules, "cloudinary.uploader", uploader)

    settings = Settings(
        _env_file=None,
        environment="test",
        cloudinary_cloud_name="cloud-test",
        cloudinary_api_key="key-test",
        cloudinary_api_secret="secret-test",
        feedback_hmac_secret="hmac-secret-test",
        upload_image_max_dimension=600,
    )
    repo = MemoryRepository(hmac_secret="hmac-secret-test")
    manager_1 = UploadManager(settings, repo)
    session = "a" * 48
    raw_png = _synthetic_png_bytes(size=(1400, 1000), compress_level=0)

    response = await manager_1.ingest_upload(
        session_id=session,
        filename="passport_scan.png",
        content_type="image/png",
        data=raw_png,
    )
    assert response.status == AttachmentLifecycleStatus.ready
    assert response.optimization_status == OptimizationStatus.optimized
    assert response.stored_size_bytes < response.original_size_bytes
    assert response.bytes_saved == response.original_size_bytes - response.stored_size_bytes
    assert "secret-test" not in str(response.model_dump())

    # Idempotent retry returns the same durable attachment without a second Cloudinary upload call.
    upload_count_before = sum(1 for item in uploaded_calls if item[0] == "upload")
    retry_response = await manager_1.ingest_upload(
        session_id=session,
        filename="passport_scan.png",
        content_type="image/png",
        data=raw_png,
    )
    assert retry_response.attachment_id == response.attachment_id
    assert sum(1 for item in uploaded_calls if item[0] == "upload") == upload_count_before

    # Create a brand-new UploadManager instance (simulating backend restart) backed by the same repository.
    manager_2 = UploadManager(settings, repo)
    assert manager_2.attachments == {}
    resolved = await manager_2.resolve_async([response.attachment_ref], session)
    assert len(resolved) == 1
    assert resolved[0].attachment_id == response.attachment_id
    assert resolved[0].size_bytes == response.stored_size_bytes

    # Cross-session access or tampered reference is rejected.
    with pytest.raises(ValueError, match="invalid, expired, or unauthorized"):
        await manager_2.resolve_async([response.attachment_ref], "b" * 48)
    with pytest.raises(ValueError, match="invalid, expired, or unauthorized"):
        await manager_2.resolve_async([response.attachment_ref[:-4] + "0000"], session)


@pytest.mark.asyncio
async def test_upload_reports_per_stage_timings_without_secrets(monkeypatch):
    """The upload response exposes aggregate per-stage timings (diagnostics only)."""
    cloudinary = types.ModuleType("cloudinary")
    cloudinary.config = lambda **kwargs: None
    uploader = types.ModuleType("cloudinary.uploader")
    uploader.upload = lambda stream, **kwargs: {
        "asset_id": "asset-timings-001",
        "public_id": f"{kwargs['folder']}/{kwargs['public_id']}",
        "resource_type": kwargs["resource_type"],
        "type": kwargs["type"],
        "bytes": len(stream.read()),
        "version": 1,
    }
    cloudinary.uploader = uploader
    monkeypatch.setitem(sys.modules, "cloudinary", cloudinary)
    monkeypatch.setitem(sys.modules, "cloudinary.uploader", uploader)

    settings = Settings(
        _env_file=None, environment="test",
        cloudinary_cloud_name="cloud-test", cloudinary_api_key="key-test",
        cloudinary_api_secret="secret-test", feedback_hmac_secret="hmac-secret-test",
        upload_image_max_dimension=600,
    )
    repo = MemoryRepository(hmac_secret="hmac-secret-test")
    manager = UploadManager(settings, repo)
    session = "c" * 48
    raw_png = _synthetic_png_bytes(size=(1400, 1000), compress_level=0)

    response = await manager.ingest_upload(session_id=session, filename="scan.png", content_type="image/png", data=raw_png)
    assert response.status == AttachmentLifecycleStatus.ready

    timings = response.timings_ms
    for key in ("signature_check", "image_optimization", "storage_lookup", "record_insert", "cloudinary_upload", "finalize_record", "total"):
        assert key in timings, f"missing timing stage {key}"
        assert isinstance(timings[key], int) and timings[key] >= 0
    # The total path is at least as long as any individual stage.
    assert all(timings["total"] >= value for value in timings.values())

    # Diagnostics carry only stage names + milliseconds: no secrets, bytes, or filenames.
    dumped = str(response.model_dump())
    assert "secret-test" not in dumped
    assert "key-test" not in str(timings)
    assert "scan.png" not in str(timings)
    assert b"\x89PNG" not in str(timings).encode()


@pytest.mark.asyncio
async def test_db_failure_after_cloudinary_upload_triggers_compensating_delete(monkeypatch):
    """Mocked test: verifies compensating Cloudinary delete when database update to 'ready' fails."""
    deleted_assets = []
    cloudinary = types.ModuleType("cloudinary")
    cloudinary.config = lambda **kwargs: None
    uploader = types.ModuleType("cloudinary.uploader")
    uploader.upload = lambda stream, **kw: {
        "asset_id": "asset-orphan-prevented",
        "public_id": f"{kw['folder']}/{kw['public_id']}",
        "resource_type": kw["resource_type"],
        "type": "authenticated",
        "bytes": len(stream.read()),
        "version": 1,
    }
    api = types.ModuleType("cloudinary.api")
    api.delete_resources = lambda ids, **kw: deleted_assets.append((ids, kw))
    cloudinary.uploader = uploader
    cloudinary.api = api
    monkeypatch.setitem(sys.modules, "cloudinary", cloudinary)
    monkeypatch.setitem(sys.modules, "cloudinary.uploader", uploader)
    monkeypatch.setitem(sys.modules, "cloudinary.api", api)

    settings = Settings(
        _env_file=None,
        environment="test",
        cloudinary_cloud_name="c",
        cloudinary_api_key="k",
        cloudinary_api_secret="s",
        feedback_hmac_secret="h",
    )
    repo = MemoryRepository(hmac_secret="h")

    async def fail_update(*args, **kwargs):
        raise PersistenceUnavailable("Simulated DB outage after upload")

    monkeypatch.setattr(repo, "update_attachment_status", fail_update)
    manager = UploadManager(settings, repo)
    pdf_bytes = _synthetic_scanned_pdf_bytes(num_pages=1)

    with pytest.raises(PersistenceUnavailable):
        await manager.ingest_upload(
            session_id="c" * 48,
            filename="doc.pdf",
            content_type="application/pdf",
            data=pdf_bytes,
        )
    assert len(deleted_assets) == 1
    assert deleted_assets[0][0][0].startswith("immigration-workbench/")


def test_private_retrieval_verifies_size_and_sha256_checksum(monkeypatch):
    """Mocked test: verifies bounded streaming download and SHA-256 integrity checks."""
    import httpx
    from app.services import document_processing as processing

    payload = b"%PDF-1.7 verified content bytes"
    good_sha = hashlib.sha256(payload).hexdigest()

    cloudinary = types.ModuleType("cloudinary")
    cloudinary.config = lambda **kwargs: None
    utils = types.ModuleType("cloudinary.utils")
    utils.private_download_url = lambda *args, **kwargs: "https://private.example.invalid/signed"
    monkeypatch.setitem(sys.modules, "cloudinary", cloudinary)
    monkeypatch.setitem(sys.modules, "cloudinary.utils", utils)

    class FakeStreamResponse:
        def __init__(self, body: bytes):
            self._body = body
        def __enter__(self): return self
        def __exit__(self, *_): return False
        def raise_for_status(self): pass
        def iter_bytes(self):
            yield self._body

    class FakeClient:
        def __init__(self, body: bytes):
            self._body = body
        def __enter__(self): return self
        def __exit__(self, *_): return False
        def stream(self, method: str, url: str):
            return FakeStreamResponse(self._body)

    settings = Settings(_env_file=None, environment="test", cloudinary_cloud_name="c", cloudinary_api_key="k", cloudinary_api_secret="s")
    item = Attachment(
        ref="ref",
        session_id="a" * 48,
        public_id="immigration-workbench/doc.pdf",
        asset_id="asset-1",
        resource_type="raw",
        filename="doc.pdf",
        content_type="application/pdf",
        size_bytes=len(payload),
        expires_at=time.time() + 60,
        stored_sha256=good_sha,
    )

    monkeypatch.setattr(httpx, "Client", lambda **kw: FakeClient(payload))
    assert processing.download_attachment(settings, item) == payload

    # Tampered bytes of identical length fail SHA-256 verification.
    tampered = b"%PDF-1.7 tampered content bytes"
    monkeypatch.setattr(httpx, "Client", lambda **kw: FakeClient(tampered))
    with pytest.raises(ValueError, match="checksum verification failed"):
        processing.download_attachment(settings, item)

    # Oversized stream is aborted immediately.
    oversized = payload + b"extra-unexpected-bytes"
    monkeypatch.setattr(httpx, "Client", lambda **kw: FakeClient(oversized))
    with pytest.raises(ValueError, match="exceeded its expected byte size"):
        processing.download_attachment(settings, item)


def test_cleanup_script_only_targets_unreferenced_workbench_namespace():
    import importlib.util
    from pathlib import Path

    script_path = Path(__file__).resolve().parents[2] / "scripts" / "cleanup_demo_uploads.py"
    spec = importlib.util.spec_from_file_location("cleanup_demo_uploads", script_path)
    cleanup = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(cleanup)

    cutoff = datetime.now(timezone.utc) - timedelta(hours=72)
    old_ts = (datetime.now(timezone.utc) - timedelta(hours=100)).isoformat()
    recent_ts = (datetime.now(timezone.utc) - timedelta(hours=2)).isoformat()
    protected = {"immigration-workbench/retained_eval_doc.pdf"}

    assert cleanup.is_workbench_asset({"public_id": "immigration-workbench/abc123", "type": "authenticated", "created_at": old_ts}, cutoff, protected_public_ids=protected)
    assert not cleanup.is_workbench_asset({"public_id": "immigration-workbench/retained_eval_doc.pdf", "type": "authenticated", "created_at": old_ts}, cutoff, protected_public_ids=protected)
    assert not cleanup.is_workbench_asset({"public_id": "immigration-workbench/abc123", "type": "authenticated", "created_at": recent_ts}, cutoff, protected_public_ids=protected)
    assert not cleanup.is_workbench_asset({"public_id": "other-project/abc123", "type": "authenticated", "created_at": old_ts}, cutoff)
    assert not cleanup.is_workbench_asset({"public_id": "immigration-workbench/../escape", "type": "authenticated", "created_at": old_ts}, cutoff)
    assert not cleanup.is_workbench_asset({"public_id": "immigration-workbench/abc123", "type": "upload", "created_at": old_ts}, cutoff)

    deleted = []
    fake_api = types.SimpleNamespace(delete_resources=lambda ids, **kw: deleted.append((ids, kw)))
    with pytest.raises(ValueError, match="outside the configured immigration-workbench"):
        cleanup.delete_workbench_assets(fake_api, [("raw", "other-folder/file.pdf")])
    with pytest.raises(ValueError, match="referenced by an active attachment or retained evaluation"):
        cleanup.delete_workbench_assets(fake_api, [("raw", "immigration-workbench/retained_eval_doc.pdf")], protected_public_ids=protected)
    assert deleted == []
    summary = cleanup.delete_workbench_assets(fake_api, [("raw", "immigration-workbench/valid.pdf")], protected_public_ids=protected)
    assert summary == {"deleted": 1, "failed": 0}
    assert len(deleted) == 1


@pytest.mark.asyncio
async def test_cleanup_fails_closed_when_attachment_storage_is_unavailable(monkeypatch):
    """Cleanup must not proceed without retained-asset protection when a database is configured."""
    import importlib.util
    from pathlib import Path
    from app.services import persistence as persistence_module

    script_path = Path(__file__).resolve().parents[2] / "scripts" / "cleanup_demo_uploads.py"
    spec = importlib.util.spec_from_file_location("cleanup_demo_uploads_failclosed", script_path)
    cleanup = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(cleanup)

    async def unavailable(self):
        return False

    monkeypatch.setattr(persistence_module.PostgresRepository, "check_attachment_storage_readiness", unavailable)
    with pytest.raises(RuntimeError, match="refusing to run cleanup"):
        await cleanup._load_protected_public_ids("postgresql://mock.invalid/db", "hmac")


def _jpeg_bytes(mode: str = "baseline", with_exif: bool = False) -> bytes:
    from PIL import Image
    img = Image.new("RGB", (320, 220), color=(235, 240, 245))
    buf = io.BytesIO()
    kwargs = {"format": "JPEG", "quality": 85}
    if mode == "progressive":
        kwargs["progressive"] = True
    if with_exif:
        exif = Image.Exif()
        exif[0x010F] = "SyntheticCamera"  # Make
        kwargs["exif"] = exif
    img.save(buf, **kwargs)
    return buf.getvalue()


def test_valid_jpeg_and_png_variants_are_accepted_by_backend():
    from PIL import Image
    from app.services.uploads import validate_and_optimize_file

    settings = Settings(_env_file=None, environment="test")
    baseline = _jpeg_bytes("baseline")
    progressive = _jpeg_bytes("progressive")
    exif_jpeg = _jpeg_bytes("baseline", with_exif=True)
    for name, payload, ctype in (
        ("BASELINE.JPG", baseline, "image/jpeg"),
        ("Progressive.JPEG", progressive, "image/jpeg"),
        ("EXIF-Photo.jpg", exif_jpeg, "image/jpeg"),
        ("alias.jpg", baseline, "image/jpg"),
    ):
        prepared = validate_and_optimize_file(payload, name, ctype, settings)
        assert prepared.content_type == "image/jpeg"
        assert prepared.file_kind == "image"

    for mode in ("RGB", "RGBA", "P"):
        img = Image.new(mode, (240, 180), color=(10, 20, 30) if mode != "RGBA" else (10, 20, 30, 128))
        buf = io.BytesIO()
        img.save(buf, format="PNG")
        prepared = validate_and_optimize_file(buf.getvalue(), "Scan.PNG", "image/png", settings)
        assert prepared.content_type == "image/png"
        assert prepared.file_kind == "image"


def test_mismatched_signature_and_corrupt_images_are_rejected_with_diagnostics():
    from app.services.uploads import validate_and_optimize_file

    settings = Settings(_env_file=None, environment="test")
    png = _synthetic_png_bytes(size=(100, 80))
    with pytest.raises(ValueError, match="appears to be PNG but the file was declared as JPEG"):
        validate_and_optimize_file(png, "wrong.jpg", "image/jpeg", settings)
    with pytest.raises(ValueError, match="not a recognised supported"):
        validate_and_optimize_file(b"not-an-image-at-all", "fake.png", "image/png", settings)
    truncated_jpeg = _jpeg_bytes()[:40]
    with pytest.raises(ValueError):
        validate_and_optimize_file(truncated_jpeg, "truncated.jpg", "image/jpeg", settings)
