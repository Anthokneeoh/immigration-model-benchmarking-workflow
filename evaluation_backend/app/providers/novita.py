import asyncio
import logging
from openai import AsyncOpenAI, APIError, APITimeoutError
from ..core.errors import ProviderError, ProviderTimeout
from .base import ProviderReply

logger = logging.getLogger(__name__)


class NovitaAdapter:
    def __init__(self, api_key: str | None, timeout: float, retries: int = 1):
        # Match the base URL in Novita's model API examples and the existing
        # vision benchmark runner; the OpenAI SDK appends /chat/completions.
        self.client = AsyncOpenAI(api_key=api_key or "missing", base_url="https://api.novita.ai/openai/v1", timeout=timeout, max_retries=0)
        self.retries = retries

    async def complete(self, *, model_id, system_prompt, user_content, max_tokens, temperature, json_mode=True, timeout=None):
        for attempt in range(self.retries + 1):
            try:
                params = dict(
                    model=model_id, messages=[{"role":"system","content":system_prompt},{"role":"user","content":user_content}],
                    max_tokens=max_tokens, temperature=temperature)
                if json_mode: params["response_format"] = {"type":"json_object"}
                client = self.client.with_options(timeout=timeout) if timeout is not None else self.client
                response = await client.chat.completions.create(**params)
                choices = getattr(response, "choices", None)
                if not isinstance(choices, (list, tuple)) or not choices:
                    raise ProviderError("Empty provider choices", failure_reason="unexpected_provider_response")
                choice = choices[0]
                message = getattr(choice, "message", None)
                content = getattr(message, "content", None) if message is not None else None
                if message is None or (content is not None and not isinstance(content, str)):
                    raise ProviderError("Provider choice has an unexpected structure", failure_reason="unexpected_provider_response")
                reasoning = getattr(message, "reasoning_content", None) or getattr(message, "reasoning", None)
                reasoning_present = bool(isinstance(reasoning, str) and reasoning.strip())
                usage = getattr(response, "usage", None)
                return ProviderReply(content or "", getattr(usage, "prompt_tokens", None),
                    getattr(usage, "completion_tokens", None), getattr(choice, "finish_reason", None),
                    getattr(message, "refusal", None), reasoning_present=reasoning_present)
            except (APITimeoutError, asyncio.TimeoutError) as exc:
                # The provider may have completed and billed the request before
                # the response timed out. Never replay it automatically.
                logger.warning("Novita request timed out provider=novita model_id=%s", model_id)
                raise ProviderTimeout() from exc
            except APIError as exc:
                status_code = getattr(exc, "status_code", None)
                logger.warning(
                    "Novita request failed provider=novita model_id=%s http_status=%s exception_type=%s attempt=%d",
                    model_id, status_code, type(exc).__name__, attempt + 1,
                )
                if attempt < self.retries and (status_code == 429 or (isinstance(status_code, int) and status_code >= 500)):
                    await asyncio.sleep(0.2 * (attempt + 1)); continue
                raise ProviderError(http_status=status_code if isinstance(status_code, int) else None) from exc
