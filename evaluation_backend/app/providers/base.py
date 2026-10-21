from dataclasses import dataclass
from typing import Protocol


@dataclass
class ProviderReply:
    content: str
    input_tokens: int | None
    output_tokens: int | None
    finish_reason: str | None
    refusal: str | None = None


class ProviderAdapter(Protocol):
    async def complete(self, *, model_id: str, system_prompt: str, user_content: str, max_tokens: int, temperature: float) -> ProviderReply: ...
