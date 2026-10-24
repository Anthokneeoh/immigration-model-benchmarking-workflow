from dataclasses import dataclass
from typing import Protocol
from typing import Any


@dataclass
class ProviderReply:
    content: str
    input_tokens: int | None
    output_tokens: int | None
    finish_reason: str | None
    refusal: str | None = None
    reasoning_present: bool = False


class ProviderAdapter(Protocol):
    async def complete(self, *, model_id: str, system_prompt: str, user_content: str | list[dict[str, Any]], max_tokens: int, temperature: float, json_mode: bool = True, timeout: float | None = None) -> ProviderReply: ...
