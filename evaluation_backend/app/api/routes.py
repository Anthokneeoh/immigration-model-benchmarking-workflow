from email.parser import BytesFeedParser
from email.policy import default as default_email_policy
import hashlib
import hmac
import logging
import tempfile
import time
from urllib.parse import unquote
from fastapi import APIRouter, Depends, HTTPException, Request, Security
from fastapi.responses import JSONResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from ..core.config import Settings
from ..core.errors import AuthenticationError, NotFoundError, PersistenceUnavailable, WorkbenchError
from ..core.registry import list_models, compatible_models, document_evaluators, ocr_models, MODEL_ROUTING
from ..core.workflows import WORKFLOWS
from ..schemas import ExecutionRequest, ExecutionResponse, FeedbackRequest, FeedbackResponse, Scenario, UploadResponse
from ..services.execution import ExecutionService
from ..services.persistence import Repository
from ..services.scenarios import list_scenarios

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/v1")
bearer_scheme = HTTPBearer(auto_error=False, scheme_name="BearerAuth",
                           description="Enter the restricted prototype API token. Swagger adds the Bearer prefix.")


def get_repository(request: Request) -> Repository:
    return request.app.state.repository


def get_execution_service(request: Request) -> ExecutionService:
    return request.app.state.execution_service


async def require_auth(request: Request, credentials: HTTPAuthorizationCredentials | None = Security(bearer_scheme)):
    settings: Settings = request.app.state.settings
    supplied = credentials.credentials if credentials and credentials.scheme.casefold() == "bearer" else ""
    configured = settings.api_token or ""
    valid = hmac.compare_digest(supplied, configured)
    if not configured or not valid:
        raise AuthenticationError()


def error_handler(exc: WorkbenchError):
    raise HTTPException(status_code=exc.status_code, detail={"code":exc.code,"message":exc.public_message})


@router.get("/health")
async def health():
    return {"status":"ok"}


@router.get("/ready")
async def ready(request: Request):
    settings: Settings = request.app.state.settings
    missing = [k for k, v in (("API_TOKEN",settings.api_token),("OPENROUTER_API_KEY",settings.openrouter_api_key),("NOVITA_API_KEY",settings.novita_api_key),("DATABASE_URL",settings.database_url),("FEEDBACK_HMAC_SECRET",settings.feedback_hmac_secret)) if not v]
    try:
        database_ready, reason = await request.app.state.repository.readiness()
    except Exception as exc:
        logger.warning("Readiness check failed exception_type=%s", type(exc).__name__)
        database_ready, reason = False, "evaluation_database_unavailable"
    if not database_ready:
        missing.append(reason or "evaluation_database_unavailable")
    missing = list(dict.fromkeys(missing))
    ready_state = not missing
    return JSONResponse(status_code=200 if ready_state else 503,
        content={"status":"ready" if ready_state else "not_ready", "missing_configuration":missing})


@router.get("/workflows", dependencies=[Depends(require_auth)])
async def workflows():
    return {"items":[{"workflow_key":w.key,"name":w.name,"description":w.description,"prompt_version":w.prompt_version} for w in WORKFLOWS.values()]}


@router.get("/models", dependencies=[Depends(require_auth)])
async def models():
    return {"items":[{"model_key":m.key,"display_name":m.display_name,"provider":m.provider,"workflows":m.workflows,
                       "modalities":m.modalities,"document_routes":m.document_routes,"json_mode":m.json_mode,
                       "role":m.role,"capability_note":m.capability_note} for m in list_models()]}


@router.get("/capabilities", dependencies=[Depends(require_auth)])
async def capabilities(request: Request):
    settings: Settings = request.app.state.settings
    return {"limits":{"max_file_bytes":settings.max_upload_bytes,"max_files":3,"max_total_bytes":settings.max_upload_total_bytes,
                      "max_pdf_pages":settings.max_pdf_pages,"max_rendered_pdf_pages":settings.max_rendered_pdf_pages,
                      "pdf_render_dpi":settings.pdf_render_dpi,"max_rendered_page_dimension":settings.max_rendered_page_dimension,
                      "max_rendered_page_bytes":settings.max_rendered_page_bytes,"max_total_image_bytes":settings.max_total_image_bytes},
            "routes":{w:{mode:[m.key for m in compatible_models(w,mode)] for mode in ("text","image","pdf_text","pdf_scan","docx_text")}
                      for w in ("documentation_intelligence","case_intake","case_intelligence")},
            "direct_models":{w:[m.key for m in compatible_models(w,"text")]
                             for w in ("documentation_intelligence","case_intake","case_intelligence")},
            "ocr_pipelines":{
                "documentation_intelligence":{"ocr_models":[m.key for m in ocr_models()],
                                              "evaluators":[m.key for m in document_evaluators("documentation_intelligence")]},
                "case_intake":{"ocr_models":[],"evaluators":[]},
                "case_intelligence":{"ocr_models":[],"evaluators":[]},
            },
            "routing":MODEL_ROUTING}


def _parse_multipart_upload(raw_body: bytes, content_type_header: str) -> tuple[bytes, str, str, str | None, str | None]:
    parser = BytesFeedParser(policy=default_email_policy)
    parser.feed(f"Content-Type: {content_type_header}\r\nMIME-Version: 1.0\r\n\r\n".encode("latin-1"))
    parser.feed(raw_body)
    msg = parser.close()
    if not msg.is_multipart():
        raise ValueError("Invalid multipart upload payload.")
    file_bytes: bytes | None = None
    filename = ""
    file_content_type = ""
    session_id: str | None = None
    idempotency_key: str | None = None
    for part in msg.iter_parts():
        if part.get_content_disposition() != "form-data":
            continue
        field_name = part.get_param("name", header="content-disposition")
        part_filename = part.get_filename()
        payload = part.get_payload(decode=True) or b""
        if part_filename is not None or field_name == "file":
            file_bytes = payload
            filename = part_filename or ""
            file_content_type = part.get_content_type() or ""
        elif field_name == "session_id":
            session_id = payload.decode("utf-8", errors="replace").strip()
        elif field_name == "idempotency_key":
            idempotency_key = payload.decode("utf-8", errors="replace").strip()
    if file_bytes is None:
        raise ValueError("Upload request must include a file.")
    return file_bytes, filename, file_content_type, session_id, idempotency_key


@router.post("/uploads", response_model=UploadResponse, status_code=201, dependencies=[Depends(require_auth)])
async def ingest_upload(request: Request):
    settings: Settings = request.app.state.settings
    manager = request.app.state.upload_manager
    content_type_header = (request.headers.get("content-type") or "").strip()
    is_multipart = content_type_header.lower().startswith("multipart/form-data")
    stream_limit = settings.max_upload_bytes + (65536 if is_multipart else 0)

    total = 0
    t_read = time.monotonic()
    with tempfile.SpooledTemporaryFile(max_size=1024 * 1024) as temp_buf:
        async for chunk in request.stream():
            total += len(chunk)
            if total > stream_limit:
                raise HTTPException(413, detail={"code": "upload_too_large", "message": "Each file must be 10 MB or smaller."})
            temp_buf.write(chunk)
        if total == 0:
            raise HTTPException(422, detail={"code": "empty_upload", "message": "Uploaded file is empty."})
        temp_buf.seek(0)
        raw_bytes = temp_buf.read()
    read_ms = int((time.monotonic() - t_read) * 1000)

    session_id = (request.headers.get("x-session-id") or "").strip()
    idempotency_key = (request.headers.get("x-idempotency-key") or "").strip() or None
    if is_multipart:
        try:
            file_bytes, filename, file_content_type, form_session_id, form_idem = _parse_multipart_upload(raw_bytes, content_type_header)
        except ValueError as exc:
            raise HTTPException(422, detail={"code": "invalid_upload", "message": str(exc)}) from exc
        session_id = session_id or (form_session_id or "")
        idempotency_key = idempotency_key or form_idem
    else:
        file_bytes = raw_bytes
        raw_filename = (request.headers.get("x-upload-filename") or "").strip()
        filename = unquote(raw_filename)
        declared_ct = (request.headers.get("x-upload-content-type") or "").strip()
        base_ct = content_type_header.split(";", 1)[0].strip().lower()
        file_content_type = declared_ct or ("" if base_ct == "application/octet-stream" else base_ct)

    if len(file_bytes) > settings.max_upload_bytes:
        raise HTTPException(413, detail={"code": "upload_too_large", "message": "Each file must be 10 MB or smaller."})

    try:
        result = await manager.ingest_upload(
            session_id=session_id,
            filename=filename,
            content_type=file_content_type,
            data=file_bytes,
            idempotency_key=idempotency_key,
        )
        result.timings_ms["request_read"] = read_ms
        return result
    except RuntimeError as exc:
        raise HTTPException(503, detail={"code": "uploads_not_configured", "message": "Document uploads are not configured on this demonstration."}) from exc
    except PersistenceUnavailable as exc:
        error_handler(exc)
    except ValueError as exc:
        raise HTTPException(422, detail={"code": "invalid_upload", "message": str(exc)}) from exc


@router.get("/uploads/{attachment_ref}", response_model=UploadResponse, dependencies=[Depends(require_auth)])
async def get_upload(attachment_ref: str, request: Request):
    session_id = (request.headers.get("x-session-id") or "").strip()
    manager = request.app.state.upload_manager
    try:
        attachment_id = manager.parse_and_verify_ref(attachment_ref, session_id) if session_id else None
        if not attachment_id:
            raise NotFoundError("Attachment was not found for this session.")
        record = await request.app.state.repository.get_attachment(attachment_id)
        if record.session_hash != request.app.state.repository.hash_session(session_id):
            raise NotFoundError("Attachment was not found for this session.")
        return manager.to_upload_response(record, session_id)
    except WorkbenchError as exc:
        error_handler(exc)


@router.get("/scenarios", response_model=list[Scenario], dependencies=[Depends(require_auth)])
async def scenarios():
    return list_scenarios()


@router.post("/executions", response_model=ExecutionResponse,
             description="Returns the persisted attempt; inspect response status to distinguish succeeded and failed model executions.",
             dependencies=[Depends(require_auth)])
async def execute(payload: ExecutionRequest, request: Request, service: ExecutionService = Depends(get_execution_service)):
    settings: Settings = request.app.state.settings
    if not payload.scenario_input and not payload.attachment_refs:
        raise HTTPException(422, detail={"code":"empty_input","message":"Enter scenario instructions or attach at least one validated file."})
    if len(payload.scenario_input) > settings.max_input_chars:
        raise HTTPException(413, detail={"code":"input_too_large","message":"Scenario input exceeds the configured size limit."})
    if not await request.app.state.repository.check_database_readiness():
        raise PersistenceUnavailable()
    try:
        if payload.attachment_refs:
            await request.app.state.upload_manager.resolve_async(payload.attachment_refs, payload.session_id or "")
    except ValueError as exc:
        raise HTTPException(422, detail={"code":"invalid_attachment","message":str(exc)}) from exc
    except WorkbenchError as exc:
        error_handler(exc)
    try:
        return await service.execute(payload)
    except WorkbenchError as exc:
        error_handler(exc)


@router.get("/executions/{execution_id}", dependencies=[Depends(require_auth)])
async def get_execution(execution_id: str, repository: Repository = Depends(get_repository)):
    try:
        return await repository.get_execution(execution_id)
    except WorkbenchError as exc:
        error_handler(exc)


@router.post("/executions/{execution_id}/feedback", response_model=FeedbackResponse, status_code=201, dependencies=[Depends(require_auth)])
async def submit_feedback(execution_id: str, payload: FeedbackRequest, repository: Repository = Depends(get_repository)):
    try:
        return await repository.save_feedback(execution_id, payload)
    except ValueError as exc:
        raise HTTPException(409, detail={"code":"duplicate_feedback","message":"Feedback was already submitted for this session and execution."}) from exc
    except WorkbenchError as exc:
        error_handler(exc)


@router.get("/executions/{execution_id}/feedback", dependencies=[Depends(require_auth)])
async def get_feedback(execution_id: str, repository: Repository = Depends(get_repository)):
    try:
        return {"items":await repository.list_feedback(execution_id)}
    except WorkbenchError as exc:
        error_handler(exc)
