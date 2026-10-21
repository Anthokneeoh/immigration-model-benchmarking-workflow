import hashlib
import hmac
import logging
from fastapi import APIRouter, Depends, HTTPException, Request, Security
from fastapi.responses import JSONResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from ..core.config import Settings
from ..core.errors import AuthenticationError, NotFoundError, PersistenceUnavailable, WorkbenchError
from ..core.registry import list_models
from ..core.workflows import WORKFLOWS
from ..schemas import ExecutionRequest, ExecutionResponse, FeedbackRequest, FeedbackResponse, Scenario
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
    return {"items":[{"model_key":m.key,"display_name":m.display_name,"provider":m.provider,"workflows":m.workflows} for m in list_models()]}


@router.get("/scenarios", response_model=list[Scenario], dependencies=[Depends(require_auth)])
async def scenarios():
    return list_scenarios()


@router.post("/executions", response_model=ExecutionResponse,
             description="Returns the persisted attempt; inspect response status to distinguish succeeded and failed model executions.",
             dependencies=[Depends(require_auth)])
async def execute(payload: ExecutionRequest, request: Request, service: ExecutionService = Depends(get_execution_service)):
    settings: Settings = request.app.state.settings
    if len(payload.scenario_input) > settings.max_input_chars:
        raise HTTPException(413, detail={"code":"input_too_large","message":"Scenario input exceeds the configured size limit."})
    if not await request.app.state.repository.check_database_readiness():
        raise PersistenceUnavailable()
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
