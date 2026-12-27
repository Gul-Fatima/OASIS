"""LangChain chat model initialization for Google Gemini.

Reuses the existing Gemini configuration (``GEMINI_API_KEY``, ``GEMINI_MODEL``,
``GEMINI_TIMEOUT_SECONDS``, ``GEMINI_MAX_OUTPUT_TOKENS``) from
``modules.candidate_generation.llm_client.LLMClient``. Keys are never logged,
included in errors, or serialized into responses.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from typing import Any, TypeVar

from pydantic import BaseModel, ValidationError

from modules.candidate_generation.llm_client import (
    LLMClient,
    LLMError,
    LLMNotConfigured,
    LLMRequestError,
)

logger = logging.getLogger(__name__)

SchemaT = TypeVar("SchemaT", bound=BaseModel)

RATE_LIMIT_MARKERS = ("429", "rate limit", "quota", "resource_exhausted", "too many requests")
NETWORK_MARKERS = ("timeout", "timed out", "connection", "network", "unreachable", "dns")


def langchain_available() -> bool:
    """Return True when the required LangChain packages can be imported."""
    try:
        import langchain_core  # noqa: F401
        import langchain_google_genai  # noqa: F401
    except Exception:
        return False
    return True


def _redact(message: str, secret: str | None) -> str:
    if secret:
        return message.replace(secret, "[redacted]")
    return message


class _EmptyModelResponseError(ValueError):
    """The provider returned no response content at all."""


class _StructuredResponseRejected(ValueError):
    """The schema parsed, but the caller rejected the response content."""


def _safe_error_reason(error: Exception | None, api_key: str | None) -> str:
    """Describe an error without exposing secrets or source code."""
    if error is None:
        return "invalid structured output"
    if isinstance(error, ValidationError):
        parts: list[str] = []
        for item in error.errors()[:3]:
            location = ".".join(str(part) for part in item.get("loc", ())) or "root"
            parts.append(f"{location}: {item.get('type', 'invalid')}")
        summary = "; ".join(parts) or "validation failed"
        return f"validation failed ({summary})"
    text = _redact(str(error) or error.__class__.__name__, api_key)
    return text[:200]


def _extract_structured_result(
    result: Any, schema: type[SchemaT]
) -> tuple[SchemaT, str]:
    """Convert a supported LangChain result into the requested schema model."""
    if result is None:
        raise _EmptyModelResponseError("The model returned an empty response.")
    if isinstance(result, schema):
        return result, "schema_instance"
    if isinstance(result, BaseModel):
        return schema.model_validate(result.model_dump()), "pydantic_model"
    if isinstance(result, dict):
        return schema.model_validate(result), "dict"
    raise TypeError(
        f"Unsupported structured response type {type(result).__name__}"
    )


def _classify_provider_error(error: Exception, api_key: str | None) -> LLMRequestError:
    text = _redact(str(error) or error.__class__.__name__, api_key)
    lowered = text.lower()
    if any(marker in lowered for marker in RATE_LIMIT_MARKERS):
        message = f"Gemini API rate limit or quota reached: {text}"
    elif any(marker in lowered for marker in NETWORK_MARKERS):
        message = f"Could not reach Gemini: {text}"
    else:
        message = f"Gemini request failed: {text}"
    return LLMRequestError(message)


class LangChainGeminiClient:
    """Creates and calls the LangChain Google Gemini chat model."""

    def __init__(
        self,
        model: str | None = None,
        temperature: float = 0.2,
        max_output_tokens: int | None = None,
        timeout: float | None = None,
    ) -> None:
        base = LLMClient(provider="gemini")
        self.api_key = base.api_key
        self.model = model or base.model
        self.timeout = timeout or base.timeout
        self.max_output_tokens = max_output_tokens or base.max_output_tokens
        self.temperature = temperature
        self.api_base = base.api_base
        self._chat_model: Any | None = None

    @property
    def is_configured(self) -> bool:
        return LLMClient(provider="gemini").is_configured

    def status(self) -> dict[str, Any]:
        return LLMClient(provider="gemini").status()

    def _build_chat_model(self, temperature: float | None = None) -> Any:
        if not self.is_configured:
            hint = self.status().get("hint") or "Gemini is not configured."
            raise LLMNotConfigured(hint)

        try:
            from langchain_google_genai import ChatGoogleGenerativeAI
        except Exception as exc:
            raise LLMError(
                "LangChain Google Gemini integration is not installed. "
                "Install langchain-google-genai to use this workflow."
            ) from exc

        kwargs: dict[str, Any] = {
            "model": self.model,
            "google_api_key": self.api_key,
            "temperature": self.temperature if temperature is None else temperature,
            "max_output_tokens": self.max_output_tokens,
            "timeout": self.timeout,
        }
        from modules.config import get_env

        configured_base = get_env("GEMINI_API_BASE")
        if configured_base:
            kwargs["base_url"] = configured_base

        try:
            return ChatGoogleGenerativeAI(**kwargs)
        except Exception as exc:
            logger.warning("LangChain Gemini initialization failed: %s", exc.__class__.__name__)
            raise LLMError(
                f"Could not initialize the LangChain Gemini client: "
                f"{_redact(str(exc), self.api_key)}"
            ) from exc

    def invoke_structured(
        self,
        prompt_template: Any,
        schema: type[SchemaT],
        inputs: dict[str, Any],
        temperature: float | None = None,
        max_retries: int = 2,
        response_validator: Callable[[SchemaT], None] | None = None,
    ) -> SchemaT:
        """Run prompt | chat model | structured output with safe retries.

        Invalid or empty model responses are retried and then converted into
        ``LLMRequestError`` so callers can handle them without crashing. An
        optional ``response_validator`` can reject a schema-valid response
        (for example, one that carries no candidate code) so it is retried too.
        """
        if not self.is_configured:
            raise LLMNotConfigured(self.status().get("hint") or "Gemini is not configured.")

        attempts = max(1, int(max_retries) + 1)
        last_error: Exception | None = None

        for attempt in range(1, attempts + 1):
            try:
                logger.info(
                    "LangChain structured request attempt %s/%s: provider=gemini model=%s",
                    attempt,
                    attempts,
                    self.model,
                )
                model = self._build_chat_model(temperature=temperature)
                structured = model.with_structured_output(schema)
                chain = prompt_template | structured
                result = chain.invoke(inputs)
                logger.info(
                    "LangChain structured response received: provider=gemini type=%s",
                    type(result).__name__ if result is not None else "NoneType",
                )
                parsed, method = _extract_structured_result(result, schema)
                if response_validator is not None:
                    try:
                        response_validator(parsed)
                    except ValueError as exc:
                        raise _StructuredResponseRejected(str(exc)) from exc
                logger.info(
                    "LangChain structured output extraction succeeded: method=%s schema=%s",
                    method,
                    schema.__name__,
                )
                return parsed
            except LLMError:
                raise
            except (ValidationError, ValueError, TypeError) as exc:
                last_error = exc
                logger.warning(
                    "Gemini structured output attempt %s/%s failed: %s reason=%s",
                    attempt,
                    attempts,
                    exc.__class__.__name__,
                    _safe_error_reason(exc, self.api_key),
                )
            except Exception as exc:
                wrapped = _classify_provider_error(exc, self.api_key)
                last_error = wrapped
                logger.warning(
                    "Gemini request attempt %s/%s failed: %s",
                    attempt,
                    attempts,
                    wrapped,
                )

        if isinstance(last_error, LLMRequestError):
            raise last_error
        if isinstance(last_error, _EmptyModelResponseError):
            logger.error("Gemini returned an empty response after %s attempt(s).", attempts)
            raise LLMRequestError(
                f"Gemini returned an empty response after {attempts} attempt(s)."
            )
        if isinstance(last_error, _StructuredResponseRejected):
            detail = _safe_error_reason(last_error, self.api_key)
            logger.error(
                "Gemini structured response was rejected after %s attempt(s): %s",
                attempts,
                detail,
            )
            raise LLMRequestError(
                f"Gemini returned a valid structured response, but candidate "
                f"extraction was rejected after {attempts} attempt(s): {detail}"
            )
        detail = _safe_error_reason(last_error, self.api_key)
        logger.error(
            "Gemini structured output extraction failed after %s attempt(s): %s",
            attempts,
            detail,
        )
        raise LLMRequestError(
            f"Gemini did not return valid structured output after {attempts} attempt(s): {detail[:300]}"
        )


__all__ = ["LangChainGeminiClient", "langchain_available"]
