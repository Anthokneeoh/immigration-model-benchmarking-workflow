from dataclasses import dataclass
from .errors import NotFoundError


@dataclass(frozen=True)
class ModelConfig:
    key: str
    display_name: str
    provider: str
    model_id: str
    workflows: tuple[str, ...] = ("documentation_intelligence", "case_intake", "case_intelligence")
    enabled: bool = True
    max_tokens: int = 1400
    temperature: float = 0.1


# Keys are backend-owned. See docs for evidence limitations before using as a curated portfolio.
MODELS = {
    m.key: m for m in (
        ModelConfig("gemma-4-31b", "Gemma 4 31B", "openrouter", "google/gemma-4-31b-it"),
        ModelConfig("mimo-v2-6-flash", "Xiaomi MiMo-V2.6-Flash", "openrouter", "xiaomi/mimo-v2.6-flash"),
        ModelConfig("qwen-3-8-27b", "Qwen3.8-27B", "openrouter", "qwen/qwen3.8-27b"),
        ModelConfig("minimax-m2-1", "MiniMax M2.1", "novita", "minimax/minimax-m2.1"),
        ModelConfig("glm-5-1", "Zai GLM 5.1", "novita", "zai-org/glm-5.1"),
        ModelConfig("deepseek-v3-2", "DeepSeek V3.2", "novita", "deepseek/deepseek-v3.2"),
    )
}


def get_model(key: str, *, include_disabled: bool = False) -> ModelConfig:
    model = MODELS.get(key)
    if not model or (not model.enabled and not include_disabled):
        raise NotFoundError("Unknown or disabled model key")
    return model


def list_models() -> list[ModelConfig]:
    return [m for m in MODELS.values() if m.enabled]
