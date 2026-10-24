class WorkbenchError(Exception):
    code = "internal_error"
    status_code = 500
    public_message = "The request could not be completed."

    def __init__(self, detail: str | None = None, *, failure_reason: str | None = None, diagnostics: list[dict[str, str]] | None = None):
        super().__init__(detail or self.public_message)
        self.failure_reason = failure_reason
        self.diagnostics = list(diagnostics or [])


class NotFoundError(WorkbenchError):
    code, status_code, public_message = "not_found", 404, "The requested resource was not found."


class InvalidInputError(WorkbenchError):
    code, status_code, public_message = "invalid_document_input", 422, "The uploaded document could not be processed for this workflow."

    def __init__(self, detail: str | None = None):
        super().__init__(detail)
        if detail:
            # Validation messages are authored server-side and contain no document contents or secrets.
            self.public_message = detail


class AuthenticationError(WorkbenchError):
    code, status_code, public_message = "unauthorized", 401, "A valid staging API token is required."


class ProviderError(WorkbenchError):
    code, status_code, public_message = "provider_error", 502, "The selected model provider could not complete the request."

    def __init__(self, detail: str | None = None, *, failure_reason: str | None = None, http_status: int | None = None):
        if failure_reason is None:
            if http_status == 429:
                failure_reason = "provider_rate_limit"
            elif isinstance(http_status, int) and 400 <= http_status < 500:
                failure_reason = "provider_http_4xx"
            elif isinstance(http_status, int) and http_status >= 500:
                failure_reason = "provider_http_5xx"
            else:
                failure_reason = "provider_error"
        super().__init__(detail, failure_reason=failure_reason)
        self.http_status = http_status


class ProviderTimeout(ProviderError):
    code, status_code, public_message = "provider_timeout", 504, "The selected model provider timed out."

    def __init__(self, detail: str | None = None, *, failure_reason: str | None = None):
        super().__init__(detail, failure_reason=failure_reason or "provider_timeout")


class InvalidModelOutput(WorkbenchError):
    code, status_code, public_message = "invalid_model_output", 502, "The model response did not match the required workflow contract."

    def __init__(self, detail: str | None = None, *, failure_reason: str, diagnostics: list[dict[str, str]] | None = None):
        super().__init__(detail, failure_reason=failure_reason, diagnostics=diagnostics)


class PersistenceUnavailable(WorkbenchError):
    code, status_code, public_message = "persistence_unavailable", 503, "Persistent evaluation storage is unavailable. Configure the evaluation database and apply its migration."
