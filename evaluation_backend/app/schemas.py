from datetime import datetime
from enum import Enum
from typing import Any, Literal
from pydantic import BaseModel, ConfigDict, Field, field_validator


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ExecutionRequest(StrictModel):
    workflow_key: str
    model_key: str
    scenario_id: str | None = Field(default=None, max_length=120)
    scenario_input: str = Field(default="", max_length=20000)
    metadata: dict[str, str | int | float | bool | None] = Field(default_factory=dict, max_length=20)
    attachment_refs: list[str] = Field(default_factory=list, max_length=3)
    evaluator_model_key: str | None = Field(default=None, max_length=64)
    session_id: str | None = Field(default=None, min_length=32, max_length=64, pattern=r"^[a-f0-9]+$")

    @field_validator("scenario_input")
    @classmethod
    def trim_input(cls, value: str) -> str:
        value = value.strip()
        return value

    @field_validator("metadata")
    @classmethod
    def safe_metadata(cls, value):
        blocked = {"email", "name", "phone", "passport", "token", "secret", "url"}
        if any(any(term in key.casefold() for term in blocked) for key in value):
            raise ValueError("metadata keys must not contain personal or secret fields")
        if any(len(key) > 64 or (isinstance(item, str) and len(item) > 200) for key, item in value.items()):
            raise ValueError("metadata keys and text values must be short")
        if len(str(value).encode("utf-8")) > 3000:
            raise ValueError("metadata exceeds the size limit")
        return value


class UploadIntentRequest(StrictModel):
    session_id: str = Field(min_length=32, max_length=64, pattern=r"^[a-f0-9]+$")
    filename: str = Field(min_length=1, max_length=180)
    content_type: str = Field(min_length=1, max_length=100)
    size_bytes: int = Field(gt=0, le=10 * 1024 * 1024)


class FinalizeUploadRequest(StrictModel):
    session_id: str = Field(min_length=32, max_length=64, pattern=r"^[a-f0-9]+$")
    intent_id: str = Field(min_length=32, max_length=64, pattern=r"^[a-f0-9]+$")
    public_id: str = Field(min_length=1, max_length=250)
    asset_id: str = Field(min_length=1, max_length=100)
    version: int = Field(gt=0)
    upload_signature: str = Field(min_length=8, max_length=128)


class AttachmentLifecycleStatus(str, Enum):
    uploading = "uploading"
    ready = "ready"
    failed = "failed"
    orphaned_remote = "orphaned_remote"
    expired = "expired"


class OptimizationStatus(str, Enum):
    optimized = "optimized"
    unchanged_original = "unchanged_original"
    not_applicable = "not_applicable"


class AttachmentRecord(StrictModel):
    attachment_id: str
    session_hash: str
    idempotency_key: str
    filename: str
    content_type: str
    file_kind: Literal["pdf", "docx", "image"]
    original_size_bytes: int
    original_sha256: str
    stored_size_bytes: int
    stored_sha256: str
    optimization_status: OptimizationStatus
    optimization_method: str
    optimization_metadata: dict[str, Any] = Field(default_factory=dict)
    cloudinary_asset_id: str | None = None
    cloudinary_public_id: str
    cloudinary_resource_type: Literal["image", "raw"]
    cloudinary_version: int | None = None
    delivery_type: Literal["authenticated"] = "authenticated"
    status: AttachmentLifecycleStatus
    failure_code: str | None = None
    created_at: datetime
    updated_at: datetime
    expires_at: datetime


class UploadResponse(StrictModel):
    attachment_ref: str
    attachment_id: str
    filename: str
    content_type: str
    file_kind: Literal["pdf", "docx", "image"]
    original_size_bytes: int
    stored_size_bytes: int
    bytes_saved: int
    optimization_status: OptimizationStatus
    optimization_method: str
    status: AttachmentLifecycleStatus
    expires_at: datetime
    # Aggregate backend stage timings in milliseconds. Diagnostics only:
    # never includes file contents, credentials, signed URLs, or filenames.
    timings_ms: dict[str, int] = Field(default_factory=dict)

class EvidenceFact(StrictModel):
    fact: str = Field(max_length=400)
    source: str | None = Field(default=None, max_length=200)
    confidence: Literal["high", "medium", "low", "unknown"] = "unknown"
    kind: Literal["observed", "inference", "unknown"]


class WorkflowResult(StrictModel):
    # Every list and text field is bounded so a valid response is guaranteed to
    # fit a single provider call. The prompt mirrors these limits.
    summary: str = Field(max_length=1200)
    established_facts: list[EvidenceFact] = Field(max_length=15)
    inferences: list[EvidenceFact] = Field(max_length=10)
    missing_information: list[str] = Field(max_length=12)
    contradictions: list[str] = Field(max_length=8)
    risks_or_limitations: list[str] = Field(max_length=10)
    recommended_actions: list[str] = Field(max_length=10)
    human_review_questions: list[str] = Field(max_length=8)
    next_question: str | None = Field(default=None, max_length=500)
    uncertainty_notes: list[str] = Field(max_length=8)


class ExecutionStatus(str, Enum):
    succeeded = "succeeded"
    failed = "failed"


class ErrorInfo(StrictModel):
    code: str
    message: str
    failure_reason: str | None = None
    # Sanitized validation diagnostics: field path + issue category only.
    # Never includes the model's raw output or any prompt/document content.
    diagnostics: list[dict[str, str]] = Field(default_factory=list, max_length=10)


class ExecutionStage(StrictModel):
    stage_ordinal: int = Field(ge=1, le=2)
    pipeline: Literal["direct", "ocr_first"]
    stage_role: Literal["ocr_extraction", "structured_evaluation"]
    model_key: str = Field(min_length=1, max_length=64)
    provider: str = Field(min_length=1, max_length=40)
    model_id: str = Field(min_length=1, max_length=200)
    status: ExecutionStatus
    failure_code: str | None = Field(default=None, max_length=80)
    latency_ms: int | None = Field(default=None, ge=0)
    metadata: dict[str, Any] = Field(default_factory=dict)


class ExecutionResponse(StrictModel):
    execution_id: str
    workflow_key: str
    model_key: str
    provider: str
    model_id: str
    prompt_version: str
    status: ExecutionStatus
    result: WorkflowResult | None = None
    error: ErrorInfo | None = None
    pipeline: Literal["direct", "ocr_first"] = "direct"
    extraction_model_key: str | None = None
    extraction_model_id: str | None = None
    extraction_provider: str | None = None
    extraction_latency_ms: int | None = None
    stages: list[ExecutionStage] = Field(default_factory=list)
    latency_ms: int | None = None
    input_tokens: int | None = None
    output_tokens: int | None = None
    created_at: datetime


class FeedbackCategory(str, Enum):
    accuracy = "accuracy"
    groundedness = "groundedness"
    uncertainty = "uncertainty"
    completeness = "completeness"
    usefulness = "usefulness"
    safety = "safety"
    other = "other"


class FeedbackRequest(StrictModel):
    rating: int = Field(ge=1, le=5)
    categories: list[FeedbackCategory] = Field(min_length=1, max_length=7)
    written_feedback: str | None = Field(default=None, max_length=3000)
    evaluator_id: str | None = Field(default=None, max_length=120)
    session_id: str = Field(min_length=16, max_length=128)


class FeedbackResponse(StrictModel):
    feedback_id: str
    execution_id: str
    created_at: datetime


class FeedbackRecord(StrictModel):
    feedback_id: str
    execution_id: str
    rating: int
    categories: list[FeedbackCategory]
    written_feedback: str | None = None
    evaluator_hash: str | None = None
    created_at: datetime


class ExecutionRecord(StrictModel):
    execution_id: str
    workflow_key: str
    model_key: str
    provider: str
    model_id: str
    prompt_version: str
    status: ExecutionStatus
    result: WorkflowResult | None = None
    error: ErrorInfo | None = None
    pipeline: Literal["direct", "ocr_first"] = "direct"
    extraction_model_key: str | None = None
    extraction_model_id: str | None = None
    extraction_provider: str | None = None
    extraction_latency_ms: int | None = None
    stages: list[ExecutionStage] = Field(default_factory=list)
    latency_ms: int | None = None
    input_tokens: int | None = None
    output_tokens: int | None = None
    attachment_ids: list[str] = Field(default_factory=list)
    created_at: datetime


class Scenario(StrictModel):
    scenario_id: str
    workflow_key: str
    title: str
    source: str
    synthetic: bool

