
from dataclasses import dataclass

from .errors import NotFoundError


WORKFLOWS = (
    "documentation_intelligence",
    "case_intake",
    "case_intelligence",
)

DOCUMENT_MODES = ("image", "pdf_text", "pdf_scan", "docx_text")


@dataclass(frozen=True)
class ModelConfig:
    key: str
    display_name: str
    provider: str
    model_id: str
    workflows: tuple[str, ...] = WORKFLOWS
    enabled: bool = True
    max_tokens: int = 1800
    temperature: float = 0.1
    timeout_seconds: float | None = None
    modalities: tuple[str, ...] = ("text",)
    document_routes: tuple[str, ...] = ()
    json_mode: bool = True
    role: str = "structured"  # "structured" or "ocr"
    capability_note: str | None = None


# Backend-owned model registry.
MODELS: dict[str, ModelConfig] = {
    model.key: model
    for model in (
        # Structured evaluator with image-input support.
        # PDFs and DOCX files are preprocessed server-side.
        ModelConfig(
            "gemma-4-31b",
            "Gemma 4 31B",
            "openrouter",
            "google/gemma-4-31b-it",
            max_tokens=2500,
            modalities=("text", "image"),
            document_routes=(
                "image",
                "pdf_text",
                "pdf_scan",
                "docx_text",
            ),
        ),

        # OCR extraction only. Raw OCR output must never be
        # represented as a completed structured workflow evaluation.
        ModelConfig(
            "deepseek-ocr-2",
            "DeepSeek OCR 2",
            "novita",
            "deepseek/deepseek-ocr-2",
            workflows=(),
            # OCR output scales with the document's text length (no fixed
            # schema ceiling like a structured evaluation). The prior 2000
            # ceiling truncated a real document image (finish_reason=length),
            # so this is a moderate, document-appropriate ceiling. Stage-level
            # output-token usage is now logged for precise tuning.
            max_tokens=4000,
            timeout_seconds=120,
            modalities=("image",),
            document_routes=(),
            json_mode=False,
            role="ocr",
            capability_note=(
                "OCR extraction stage only (image-to-text). "
                "Runs before the fixed structured evaluator in the "
                "OCR-first pipeline. Verify live provider availability."
            ),
        ),

        ModelConfig(
            "mimo-v2-6-flash",
            "Xiaomi MiMo-V2.6-Flash",
            "openrouter",
            "xiaomi/mimo-v2.6-flash",
            # 3000: headroom for the bounded 10-field WorkflowResult at this
            # model's floor budget; concision + schema bounds keep it in range.
            max_tokens=3000,
        ),

        ModelConfig(
            "kimi-k2-6",
            "Moonshot Kimi K2.6",
            "novita",
            "moonshotai/kimi-k2.6",
            # 8192: Novita enforces max_tokens for this model, and complete
            # WorkflowResult outputs were observed at ~4.7-5.5k tokens (Qwen
            # completions of 4754/5353 tokens prove the volume this workflow
            # needs). 4096 truncated with finish_reason=length; 8192 is the
            # evidence-based ceiling.
            max_tokens=8192,
            timeout_seconds=90,
        ),

        ModelConfig(
            "qwen-3-6-27b",
            "Qwen 3.6 27B",
            "novita",
            "qwen/qwen3.6-27b",
            max_tokens=4096,
            timeout_seconds=90,
        ),

        ModelConfig(
            "minimax-m2-5",
            "MiniMax M2.5",
            "novita",
            "minimax/minimax-m2.5",
            max_tokens=4096,
            timeout_seconds=90,
        ),

        ModelConfig(
            "qwen-3-8-27b",
            "Qwen3.8-27B",
            "novita",
            "qwen/qwen3.8-27b",
            max_tokens=4096,
            timeout_seconds=120,
        ),

        ModelConfig(
            "glm-5-3-flash",
            "Zai GLM 5.3 Flash",
            "novita",
            "zai-org/glm-5.3-flash",
            # 8192: Novita enforces max_tokens for this model (finish_reason=
            # length at 4096). Complete WorkflowResult outputs need ~4.7-5.5k
            # tokens, so the prior 4096 ceiling caused intermittent truncation.
            max_tokens=8192,
            timeout_seconds=90,
        ),

        ModelConfig(
            "deepseek-v4-1-flash-1017",
            "DeepSeek V4.1 Flash (1017)",
            "novita",
            "deepseek/deepseek-v4.1-flash-1017",
            # 3000: headroom above the 2500 budget where it previously truncated.
            max_tokens=3000,
            timeout_seconds=60,
        ),
    )
}


@dataclass(frozen=True)
class OcrPipeline:
    """Server-owned mapping from an OCR extraction strategy to its fixed evaluator."""
    ocr_model_key: str
    evaluator_model_key: str


# The OCR-first strategy is a product-level pipeline. The client selects the OCR
# model (the strategy); the structured evaluator is resolved here and cannot be
# overridden or pointed at the OCR model itself by the request.
OCR_PIPELINES: dict[str, OcrPipeline] = {
    "deepseek-ocr-2": OcrPipeline(
        ocr_model_key="deepseek-ocr-2",
        evaluator_model_key="gemma-4-31b",
    ),
}


def ocr_pipeline_for(ocr_model_key: str) -> OcrPipeline | None:
    return OCR_PIPELINES.get(ocr_model_key)


def get_model(
    key: str,
    *,
    include_disabled: bool = False,
) -> ModelConfig:
    """Return a registered model by its backend-owned key."""
    model = MODELS.get(key)

    if not model or (not model.enabled and not include_disabled):
        raise NotFoundError("Unknown or disabled model key")

    return model


def list_models() -> list[ModelConfig]:
    """Return all enabled models."""
    return [
        model
        for model in MODELS.values()
        if model.enabled
    ]


def ocr_models() -> list[ModelConfig]:
    """Return enabled image-capable OCR extraction models."""
    return [
        model
        for model in list_models()
        if model.role == "ocr"
        and "image" in model.modalities
    ]


def document_evaluators(workflow_key: str) -> list[ModelConfig]:
    """Return unique structured models compatible with document inputs."""
    seen: dict[str, ModelConfig] = {}

    for mode in DOCUMENT_MODES:
        for model in compatible_models(workflow_key, mode):
            seen.setdefault(model.key, model)

    return list(seen.values())


# Authoritative routing policy, keyed by workflow and input mode.
# None means that the mode has no exclusive preferred model.
STRUCTURED_TEXT_MODELS = (
    "gemma-4-31b",
    "mimo-v2-6-flash",
    "kimi-k2-6",
    "qwen-3-6-27b",
    "minimax-m2-5",
    "qwen-3-8-27b",
    "glm-5-3-flash",
    "deepseek-v4-1-flash-1017",
)

MODEL_ROUTING = {
    "documentation_intelligence": {
        # Documentation Intelligence exposes exactly two strategies:
        # Gemma direct evaluation and the OCR 2 -> Gemma pipeline.
        "text": {"preferred": "gemma-4-31b", "alternatives": []},
        "image": {"preferred": "gemma-4-31b", "alternatives": []},
        "pdf_text": {"preferred": "gemma-4-31b", "alternatives": []},
        "pdf_scan": {"preferred": "gemma-4-31b", "alternatives": []},
        "docx_text": {"preferred": "gemma-4-31b", "alternatives": []},
    },
    **{
        workflow: {
            "text": {"preferred": None, "alternatives": list(STRUCTURED_TEXT_MODELS)},
            # Documents belong to Documentation Intelligence only.
            "image": {"preferred": None, "alternatives": []},
            "pdf_text": {"preferred": None, "alternatives": []},
            "pdf_scan": {"preferred": None, "alternatives": []},
            "docx_text": {"preferred": None, "alternatives": []},
        }
        for workflow in ("case_intake", "case_intelligence")
    },
}


def _supports_mode(model: ModelConfig, mode: str) -> bool:
    """Check whether a model supports a requested input mode."""
    if not model.enabled or not model.json_mode:
        return False

    if model.role != "structured":
        return False

    if mode == "text":
        return "text" in model.modalities

    if mode in {"image", "pdf_scan"}:
        return (
            mode in model.document_routes
            and "image" in model.modalities
        )

    if mode in {"pdf_text", "docx_text"}:
        return (
            mode in model.document_routes
            and "text" in model.modalities
        )

    return False


def compatible_models(
    workflow_key: str,
    input_mode: str,
) -> list[ModelConfig]:
    """Return eligible structured models in routing-policy order."""
    if not workflow_key or not input_mode:
        return []

    modes = {
        mode.strip()
        for mode in input_mode.split("+")
        if mode.strip()
    }

    if not modes:
        return []

    routes = MODEL_ROUTING.get(workflow_key)

    if not routes:
        return []

    # Text and document inputs must be routed separately.
    if "text" in modes and len(modes) > 1:
        return []

    # Every requested mode must have an explicit routing policy.
    if any(mode not in routes for mode in modes):
        return []

    candidate_sets: list[set[str]] = []

    for mode in modes:
        route = routes[mode]

        route_keys = (
            ([route["preferred"]] if route.get("preferred") else [])
            + list(route.get("alternatives", []))
        )

        candidate_sets.append(set(route_keys))

    # A model must be permitted by every requested input mode.
    allowed_keys = (
        set.intersection(*candidate_sets)
        if candidate_sets
        else set()
    )

    ordered_keys: list[str] = []

    for mode in sorted(
        modes,
        key=lambda item: (
            not bool(routes[item].get("preferred")),
            item,
        ),
    ):
        route = routes[mode]

        route_keys = (
            ([route["preferred"]] if route.get("preferred") else [])
            + list(route.get("alternatives", []))
        )

        for key in route_keys:
            if key in allowed_keys and key not in ordered_keys:
                ordered_keys.append(key)

    enabled_models = {
        model.key: model
        for model in list_models()
    }

    return [
        enabled_models[key]
        for key in ordered_keys
        if key in enabled_models
        and workflow_key in enabled_models[key].workflows
        and all(
            _supports_mode(enabled_models[key], mode)
            for mode in modes
        )
    ]
