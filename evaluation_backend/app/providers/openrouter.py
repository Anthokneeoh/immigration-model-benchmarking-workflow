import asyncio
import logging
from openai import AsyncOpenAI, APIError, APITimeoutError
from ..core.errors import ProviderError, ProviderTimeout
from .base import ProviderReply

logger = logging.getLogger(__name__)


class OpenRouterAdapter:
    def __init__(self, api_key: str | None, timeout: float, retries: int = 1):
        self.client = AsyncOpenAI(api_key=api_key or "missing", base_url="https://openrouter.ai/api/v1", timeout=timeout, max_retries=0)
        self.retries = retries

    async def complete(self, *, model_id, system_prompt, user_content, max_tokens, temperature):
        for attempt in range(self.retries + 1):
            try:
                response = await self.client.chat.completions.create(
                    model=model_id, messages=[{"role":"system","content":system_prompt},{"role":"user","content":user_content}],
                    max_tokens=max_tokens, temperature=temperature, response_format={"type":"json_object"})
                choices = getattr(response, "choices", None)
                if not isinstance(choices, (list, tuple)) or not choices:
                    raise ProviderError("Empty provider choices", failure_reason="unexpected_provider_response")
                choice = choices[0]
                message = getattr(choice, "message", None)
                content = getattr(message, "content", None) if message is not None else None
                if message is None or (content is not None and not isinstance(content, str)):
                    raise ProviderError("Provider choice has an unexpected structure", failure_reason="unexpected_provider_response")
                usage = getattr(response, "usage", None)
                return ProviderReply(content or "", getattr(usage, "prompt_tokens", None),
                    getattr(usage, "completion_tokens", None), getattr(choice, "finish_reason", None),
                    getattr(message, "refusal", None))
            except APITimeoutError as exc:
                if attempt < self.retries: await asyncio.sleep(0.2 * (attempt + 1)); continue
                raise ProviderTimeout() from exc
            except APIError as exc:
                logger.warning("OpenRouter request failed (%s)", type(exc).__name__)
                if attempt < self.retries and (getattr(exc, "status_code", 0) == 429 or (getattr(exc, "status_code", 0) or 0) >= 500):
                    await asyncio.sleep(0.2 * (attempt + 1)); continue
                raise ProviderError() from exc
