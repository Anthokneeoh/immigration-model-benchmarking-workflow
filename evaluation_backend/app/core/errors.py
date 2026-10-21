class WorkbenchError(Exception):
    code = "internal_error"
    status_code = 500
    public_message = "The request could not be completed."

    def __init__(self, detail: str | None = None, *, failure_reason: str | None = None):
        super().__init__(detail or self.public_message)
        self.failure_reason = failure_reason


class NotFoundError(WorkbenchError):
    code, status_code, public_message = "not_found", 404, "The requested resource was not found."


class AuthenticationError(WorkbenchError):
    code, status_code, public_message = "unauthorized", 401, "A valid staging API token is required."


class ProviderError(WorkbenchError):
    code, status_code, public_message = "provider_error", 502, "The selected model provider could not complete the request."

    def __init__(self, detail: str | None = None, *, failure_reason: str | None = None):
        super().__init__(detail, failure_reason=failure_reason or "provider_error")


class ProviderTimeout(ProviderError):
    code, status_code, public_message = "provider_timeout", 504, "The selected model provider timed out."

    def __init__(self, detail: str | None = None, *, failure_reason: str | None = None):
        super().__init__(detail, failure_reason=failure_reason or "provider_timeout")


class InvalidModelOutput(WorkbenchError):
    code, status_code, public_message = "invalid_model_output", 502, "The model response did not match the required workflow contract."

    def __init__(self, detail: str | None = None, *, failure_reason: str):
        super().__init__(detail, failure_reason=failure_reason)


class PersistenceUnavailable(WorkbenchError):
    code, status_code, public_message = "persistence_unavailable", 503, "Persistent evaluation storage is unavailable. Configure the evaluation database and apply its migration."
