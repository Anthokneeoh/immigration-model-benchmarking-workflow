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
    scenario_input: str = Field(min_length=1, max_length=20000)
    metadata: dict[str, str | int | float | bool | None] = Field(default_factory=dict, max_length=20)

    @field_validator("scenario_input")
    @classmethod
    def trim_input(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("scenario_input cannot be blank")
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


class EvidenceFact(StrictModel):
    fact: str
    source: str | None = None
    confidence: Literal["high", "medium", "low", "unknown"] = "unknown"
    kind: Literal["observed", "inference", "unknown"]


class WorkflowResult(StrictModel):
    summary: str
    established_facts: list[EvidenceFact]
    inferences: list[EvidenceFact]
    missing_information: list[str]
    contradictions: list[str]
    risks_or_limitations: list[str]
    recommended_actions: list[str]
    human_review_questions: list[str]
    next_question: str | None
    uncertainty_notes: list[str]


class ExecutionStatus(str, Enum):
    succeeded = "succeeded"
    failed = "failed"


class ErrorInfo(StrictModel):
    code: str
    message: str
    failure_reason: str | None = None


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
    latency_ms: int | None = None
    input_tokens: int | None = None
    output_tokens: int | None = None
    created_at: datetime


class Scenario(StrictModel):
    scenario_id: str
    workflow_key: str
    title: str
    source: str
    synthetic: bool

