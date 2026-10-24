import logging
import uuid
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from .api.routes import router
from .core.config import Settings, get_settings
from .core.errors import WorkbenchError
from .providers.openrouter import OpenRouterAdapter
from .providers.novita import NovitaAdapter
from .services.execution import ExecutionService
from .services.persistence import create_repository
from .services.uploads import UploadManager

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
logger = logging.getLogger(__name__)


def create_app(settings: Settings | None = None, repository=None, adapters=None) -> FastAPI:
    settings = settings or get_settings()
    app = FastAPI(title=settings.app_name, version="1.0.0", description="Controlled staging evaluation API. Outputs are experimental and require human review.")
    app.add_middleware(CORSMiddleware, allow_origins=settings.cors_origin_list, allow_credentials=False, allow_methods=["GET","POST"], allow_headers=["Authorization","Content-Type","X-Request-ID"])
    app.state.settings = settings
    app.state.repository = repository or create_repository(settings)
    app.state.upload_manager = UploadManager(settings, app.state.repository)
    if adapters is None:
        adapters = {
            "openrouter": OpenRouterAdapter(settings.openrouter_api_key, settings.request_timeout_seconds, settings.provider_retries),
            "novita": NovitaAdapter(settings.novita_api_key, settings.request_timeout_seconds, settings.provider_retries),
        }
    app.state.execution_service = ExecutionService(settings, app.state.repository, adapters, app.state.upload_manager)

    @app.middleware("http")
    async def correlation_and_size(request: Request, call_next):
        request_id = request.headers.get("X-Request-ID", "")[:100] or str(uuid.uuid4())
        request.state.request_id = request_id
        is_upload = request.url.path.rstrip("/") == "/api/v1/uploads" and request.method == "POST"
        max_bytes = (settings.max_upload_bytes + 65536) if is_upload else (settings.max_input_chars * 4 + 8192)
        try:
            if int(request.headers.get("content-length", "0")) > max_bytes:
                return JSONResponse(status_code=413, content={"detail":{"code":"request_too_large","message":"Request body exceeds configured limit."}}, headers={"X-Request-ID":request_id})
        except ValueError:
            return JSONResponse(status_code=400, content={"detail":{"code":"invalid_content_length","message":"Invalid request size."}}, headers={"X-Request-ID":request_id})
        response = await call_next(request)
        response.headers["X-Request-ID"] = request_id
        return response

    @app.exception_handler(WorkbenchError)
    async def workbench_error_handler(request: Request, exc: WorkbenchError):
        logger.warning("Request failed request_id=%s code=%s", getattr(request.state,"request_id","unknown"), exc.code)
        return JSONResponse(status_code=exc.status_code, content={"detail":{"code":exc.code,"message":exc.public_message}})

    @app.exception_handler(RequestValidationError)
    async def validation_error_handler(request: Request, exc: RequestValidationError):
        # Pydantic's default response includes rejected input values; omit them to avoid echoing scenario data.
        errors = [{"location":[str(part) for part in error.get("loc",())], "code":error.get("type","invalid"), "message":error.get("msg","Invalid value")}
                  for error in exc.errors()]
        return JSONResponse(status_code=422, content={"detail":{"code":"validation_error","message":"Request validation failed.","errors":errors}})

    app.include_router(router)
    return app


app = create_app()
