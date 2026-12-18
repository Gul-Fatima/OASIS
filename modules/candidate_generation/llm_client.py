"""LLM client — the only place in OASIS that calls an LLM.

Deliberately small and dependency-light (httpx only, which the backend
already ships). One HTTP call per generation, JSON-mode responses, and
explicit error types so the API layer can return a useful status code
instead of a stack trace.

Configuration (environment variables, ``backend/.env``, or ``OASIS/.env``):

    LLM_PROVIDER                            "ollama", "huggingface", "gemini", or "openai"
    AI_PROVIDER                             legacy provider setting
    GEMINI_API_KEY                          required for Gemini
    GEMINI_MODEL                            default Gemini model
    GEMINI_TIMEOUT_SECONDS                  default 120
    GEMINI_MAX_OUTPUT_TOKENS                default 10000

    HF_TOKEN                                required for Hugging Face
    HF_MODEL                                default Hugging Face model
    HF_BASE_URL                             default Hugging Face router
    HF_TIMEOUT_SECONDS                      default 120
    HF_MAX_OUTPUT_TOKENS                    default 8192

    OpenAI compatibility variables:
    OPENAI_API_KEY                          required
    OPENAI_MODEL                            default OpenAI model

    Ollama variables:
    OLLAMA_BASE_URL                         default http://localhost:11434
    OLLAMA_MODEL                            default qwen2.5-coder:7b
    OLLAMA_TIMEOUT                          default 300

The key is never logged, serialized into a response, or included in errors.
"""

from __future__ import annotations

import json
import re
from typing import Any

import httpx

from modules.config import get_env, get_env_float, get_env_int

DEFAULT_HF_MODEL = "Qwen/Qwen2.5-Coder-32B-Instruct:cheapest"
DEFAULT_HF_API_BASE = "https://router.huggingface.co/v1"
DEFAULT_OPENAI_MODEL = "gpt-6.3-astra"
DEFAULT_OPENAI_API_BASE = "https://api.openai.com/v1"
DEFAULT_GEMINI_MODEL = "gemini-3.8-flash"
DEFAULT_GEMINI_API_BASE = "https://generativelanguage.googleapis.com/v1beta"
DEFAULT_OLLAMA_MODEL = "qwen2.5-coder:7b"
DEFAULT_OLLAMA_API_BASE = "http://localhost:11434"

_FENCE_RE = re.compile(r"```(?:json|python|[\w+-]*)?\s*(.*?)```", re.DOTALL)


class LLMError(RuntimeError):
    """Base class for LLM failures."""


class LLMNotConfigured(LLMError):
    """No API key is available, so generation cannot run."""


class LLMRequestError(LLMError):
    """The provider rejected the request or returned an unusable payload."""


def _strip_code_fences(text: str) -> str:
    """Remove markdown fences an LLM may add despite instructions."""
    text = text.strip()
    match = _FENCE_RE.search(text)
    if match:
        return match.group(1).strip()
    return text


def _first_json_object(text: str) -> str:
    """Extract the first balanced ``{...}`` block from surrounding prose."""
    start = text.find("{")
    if start == -1:
        return text

    depth = 0
    in_string = False
    escaped = False

    for index in range(start, len(text)):
        char = text[index]

        if in_string:
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == '"':
                in_string = False
            continue

        if char == '"':
            in_string = True
        elif char == "{":
            depth += 1
        elif char == "}":
            depth -= 1
            if depth == 0:
                return text[start : index + 1]

    return text[start:]


class LLMClient:
    """Minimal synchronous client for OpenAI-compatible Chat Completions APIs."""

    def __init__(
        self,
        api_key: str | None = None,
        model: str | None = None,
        api_base: str | None = None,
        timeout: float | None = None,
        provider: str | None = None,
    ) -> None:
        self.provider = (
            provider
            or get_env("LLM_PROVIDER")
            or get_env("AI_PROVIDER", "huggingface")
            or "huggingface"
        ).strip().lower()
        if self.provider not in {"gemini", "huggingface", "openai", "ollama"}:
            self.provider = "huggingface"

        if self.provider == "gemini":
            self.api_key = (
                api_key.strip()
                if api_key is not None
                else get_env("GEMINI_API_KEY")
            )
            self.model = model or get_env("GEMINI_MODEL", DEFAULT_GEMINI_MODEL) or DEFAULT_GEMINI_MODEL
            self.api_base = (
                api_base or get_env("GEMINI_API_BASE", DEFAULT_GEMINI_API_BASE) or DEFAULT_GEMINI_API_BASE
            ).rstrip("/")
            self.timeout = timeout or get_env_float("GEMINI_TIMEOUT_SECONDS", 120.0)
            self.max_output_tokens = get_env_int("GEMINI_MAX_OUTPUT_TOKENS", 10000)
        elif self.provider == "huggingface":
            self.api_key = (
                api_key.strip()
                if api_key is not None
                else get_env("HF_TOKEN")
            )
            self.model = model or get_env("HF_MODEL", DEFAULT_HF_MODEL) or DEFAULT_HF_MODEL
            self.api_base = (
                api_base or get_env("HF_BASE_URL", DEFAULT_HF_API_BASE) or DEFAULT_HF_API_BASE
            ).rstrip("/")
            self.timeout = timeout or get_env_float("HF_TIMEOUT_SECONDS", 120.0)
            self.max_output_tokens = get_env_int("HF_MAX_OUTPUT_TOKENS", 8192)
        elif self.provider == "openai":
            self.api_key = (
                api_key.strip()
                if api_key is not None
                else get_env("OPENAI_API_KEY")
            )
            self.model = model or get_env("OPENAI_MODEL", DEFAULT_OPENAI_MODEL) or DEFAULT_OPENAI_MODEL
            self.api_base = (
                api_base or get_env("OPENAI_API_BASE", DEFAULT_OPENAI_API_BASE) or DEFAULT_OPENAI_API_BASE
            ).rstrip("/")
            self.timeout = timeout or get_env_float("OPENAI_TIMEOUT_SECONDS", 120.0)
            self.max_output_tokens = get_env_int("OPENAI_MAX_OUTPUT_TOKENS", 8192)
        else:
            self.api_key = None
            self.model = model or get_env("OLLAMA_MODEL", DEFAULT_OLLAMA_MODEL) or DEFAULT_OLLAMA_MODEL
            base_url = (
                api_base or get_env("OLLAMA_BASE_URL", DEFAULT_OLLAMA_API_BASE) or DEFAULT_OLLAMA_API_BASE
            ).rstrip("/")
            self.api_base = base_url if base_url.endswith("/v1") else f"{base_url}/v1"
            self.timeout = timeout or get_env_float("OLLAMA_TIMEOUT", 300.0)
            self.max_output_tokens = get_env_int("OLLAMA_MAX_OUTPUT_TOKENS", 8192)

    @property
    def provider_name(self) -> str:
        names = {
            "gemini": "Gemini",
            "huggingface": "Hugging Face",
            "openai": "OpenAI",
            "ollama": "Ollama",
        }
        return names[self.provider]

    @property
    def is_configured(self) -> bool:
        if self.provider == "ollama":
            return True
        if not self.api_key:
            return False
        placeholders = {
            "gemini": "your_gemini_api_key_here",
            "huggingface": "hf_your_actual_token",
            "openai": "your_openai_api_key_here",
        }
        return self.api_key != placeholders.get(self.provider)

    def status(self) -> dict[str, Any]:
        """Connection info safe to return to a client (never the key)."""
        if self.provider == "gemini" and not self.is_configured:
            hint = "Set GEMINI_API_KEY in backend/.env to enable Gemini candidate generation."
        elif self.provider == "huggingface" and not self.is_configured:
            hint = "Set HF_TOKEN in backend/.env to enable Hugging Face candidate generation."
        elif self.provider == "openai" and not self.is_configured:
            hint = "Set OPENAI_API_KEY in backend/.env to enable OpenAI candidate generation."
        elif self.provider == "ollama":
            hint = None
        else:
            hint = None

        return {
            "provider": self.provider,
            "configured": self.is_configured,
            "model": self.model,
            "api_base": self.api_base,
            "timeout_seconds": self.timeout,
            "hint": hint,
        }

    def _build_payload(
        self,
        prompt: str,
        system_instruction: str | None,
        temperature: float,
        max_output_tokens: int,
        json_mode: bool,
    ) -> dict[str, Any]:
        if self.provider == "gemini":
            contents: list[dict[str, Any]] = []
            if system_instruction:
                contents.append({
                    "role": "user",
                    "parts": [{"text": f"System instruction:\n{system_instruction}"}],
                })
            contents.append({"role": "user", "parts": [{"text": prompt}]})
            payload: dict[str, Any] = {
                "contents": contents,
                "generationConfig": {
                    "temperature": temperature,
                    "maxOutputTokens": max_output_tokens,
                },
            }
            if json_mode:
                payload["generationConfig"]["responseMimeType"] = "application/json"
            return payload

        messages = []
        if system_instruction:
            messages.append({"role": "system", "content": system_instruction})
        messages.append({"role": "user", "content": prompt})

        payload: dict[str, Any] = {
            "model": self.model,
            "messages": messages,
            "temperature": temperature,
        }
        if self.provider in {"huggingface", "ollama"}:
            payload["max_tokens"] = max_output_tokens
        else:
            payload["max_completion_tokens"] = max_output_tokens
        if json_mode:
            payload["response_format"] = {"type": "json_object"}
        return payload

    def _post(self, payload: dict[str, Any]) -> dict[str, Any]:
        if not self.is_configured:
            raise LLMNotConfigured(self.status()["hint"] or f"{self.provider_name} is not configured.")

        try:
            if self.provider == "gemini":
                response = httpx.post(
                    f"{self.api_base}/models/{self.model}:generateContent",
                    params={"key": self.api_key},
                    headers={"Content-Type": "application/json"},
                    json=payload,
                    timeout=self.timeout,
                )
            else:
                headers = {"Content-Type": "application/json"}
                if self.provider != "ollama":
                    headers["Authorization"] = f"Bearer {self.api_key}"
                response = httpx.post(
                    f"{self.api_base}/chat/completions",
                    headers=headers,
                    json=payload,
                    timeout=self.timeout,
                )
        except httpx.TimeoutException as exc:
            raise LLMRequestError(
                f"{self.provider_name} request timed out after {self.timeout:.0f}s."
            ) from exc
        except httpx.HTTPError as exc:
            raise LLMRequestError(f"Could not reach {self.provider_name}: {exc}") from exc

        if response.status_code >= 400:
            detail = _provider_error_message(response)
            if self.api_key:
                detail = detail.replace(self.api_key, "[redacted]")
            raise LLMRequestError(f"{self.provider_name} returned HTTP {response.status_code}: {detail}")

        try:
            return response.json()
        except json.JSONDecodeError as exc:
            raise LLMRequestError(f"{self.provider_name} returned a non-JSON response.") from exc

    def generate_text(
        self,
        prompt: str,
        system_instruction: str | None = None,
        temperature: float = 0.2,
        max_output_tokens: int | None = None,
    ) -> str:
        """Generate plain text."""
        payload = self._build_payload(
            prompt,
            system_instruction,
            temperature,
            max_output_tokens or self.max_output_tokens,
            json_mode=False,
        )
        return self._extract_text(self._post(payload))

    def generate_json(
        self,
        prompt: str,
        system_instruction: str | None = None,
        temperature: float = 0.2,
        max_output_tokens: int | None = None,
    ) -> dict[str, Any]:
        """Generate a JSON object, tolerating prose or fences around it."""
        payload = self._build_payload(
            prompt,
            system_instruction,
            temperature,
            max_output_tokens or self.max_output_tokens,
            json_mode=True,
        )
        text = self._extract_text(self._post(payload))

        for candidate_text in (_strip_code_fences(text), _first_json_object(text)):
            try:
                parsed = json.loads(candidate_text)
            except json.JSONDecodeError:
                continue
            if isinstance(parsed, dict):
                return parsed

        raise LLMRequestError(
            f"{self.provider_name} did not return a JSON object. First 200 characters: "
            f"{text[:200]!r}"
        )

    def list_models(self) -> list[str]:
        """List models available to the configured key (diagnostics only)."""
        if not self.is_configured:
            raise LLMNotConfigured(self.status()["hint"] or f"{self.provider_name} is not configured.")

        try:
            if self.provider == "gemini":
                response = httpx.get(
                    f"{self.api_base}/models",
                    params={"key": self.api_key},
                    timeout=min(self.timeout, 30.0),
                )
            elif self.provider == "ollama":
                response = httpx.get(
                    f"{self.api_base}/models",
                    timeout=min(self.timeout, 30.0),
                )
            else:
                response = httpx.get(
                    f"{self.api_base}/models",
                    headers={"Authorization": f"Bearer {self.api_key}"},
                    timeout=min(self.timeout, 30.0),
                )
        except httpx.HTTPError as exc:
            raise LLMRequestError(f"Could not reach {self.provider_name}: {exc}") from exc

        if response.status_code >= 400:
            detail = _provider_error_message(response)
            if self.api_key:
                detail = detail.replace(self.api_key, "[redacted]")
            raise LLMRequestError(f"{self.provider_name} returned HTTP {response.status_code}: {detail}")

        payload = response.json()
        if self.provider == "gemini":
            names = []
            for model in payload.get("models", []):
                if not isinstance(model, dict):
                    continue
                name = str(model.get("name", "")).removeprefix("models/")
                if name:
                    names.append(name)
            return names
        if self.provider == "ollama":
            return [
                str(model.get("id"))
                for model in payload.get("data", [])
                if isinstance(model, dict) and model.get("id")
            ]
        return [
            str(model.get("id"))
            for model in payload.get("data", [])
            if isinstance(model, dict) and model.get("id")
        ]

    def _extract_text(self, payload: dict[str, Any]) -> str:
        """Pull generated text out of a Chat Completions response."""
        if self.provider == "gemini":
            candidates = payload.get("candidates") or []
            if not candidates:
                prompt_feedback = payload.get("promptFeedback") or {}
                block_reason = prompt_feedback.get("blockReason")
                if block_reason:
                    raise LLMRequestError(f"Gemini blocked the prompt ({block_reason}).")
                raise LLMRequestError("Gemini returned no completion candidates.")

            finish_reason = (candidates[0].get("finishReason") or "unknown").lower()
            if finish_reason in {"safety", "recitation", "blocked"}:
                raise LLMRequestError(f"Gemini refused to answer ({finish_reason}).")

            content = candidates[0].get("content") or {}
            parts = content.get("parts") or []
            text = "".join(
                str(part.get("text", ""))
                for part in parts
                if isinstance(part, dict)
            ).strip()
            if not text:
                raise LLMRequestError(
                    f"Gemini returned an empty response (finishReason={finish_reason})."
                )
            if finish_reason in {"max_tokens", "length"}:
                limit_hint = "Increase GEMINI_MAX_OUTPUT_TOKENS."
                raise LLMRequestError(
                    f"Gemini stopped at the output token limit; the code was truncated. {limit_hint}"
                )
            return text

        choices = payload.get("choices") or []
        if not choices:
            raise LLMRequestError(f"{self.provider_name} returned no completion choices.")

        first = choices[0]
        finish_reason = first.get("finish_reason")
        if finish_reason == "content_filter":
            raise LLMRequestError(f"{self.provider_name} refused to answer (content_filter).")

        content = (first.get("message") or {}).get("content")
        if isinstance(content, list):
            text = "".join(
                str(part.get("text", ""))
                for part in content
                if isinstance(part, dict)
            ).strip()
        else:
            text = str(content or "").strip()

        if not text:
            raise LLMRequestError(
                f"{self.provider_name} returned an empty response (finish_reason={finish_reason})."
            )
        if finish_reason == "length":
            limit_hint = (
                "Increase HF_MAX_OUTPUT_TOKENS."
                if self.provider == "huggingface"
                else (
                    "Increase OLLAMA_MAX_OUTPUT_TOKENS."
                    if self.provider == "ollama"
                    else "Increase OPENAI_MAX_OUTPUT_TOKENS."
                )
            )
            raise LLMRequestError(
                f"{self.provider_name} stopped at the output token limit; the code was truncated. "
                f"{limit_hint}"
            )
        return text


class OpenAIClient(LLMClient):
    """Backward-compatible OpenAI-specific client name."""

    def __init__(
        self,
        api_key: str | None = None,
        model: str | None = None,
        api_base: str | None = None,
        timeout: float | None = None,
        provider: str | None = None,
    ) -> None:
        super().__init__(
            api_key=api_key,
            model=model,
            api_base=api_base,
            timeout=timeout,
            provider="openai",
        )


def _provider_error_message(response: httpx.Response) -> str:
    """Best-effort human-readable message from a provider error body."""
    try:
        body = response.json()
    except Exception:
        return response.text[:300] or "no details"

    error = body.get("error") if isinstance(body, dict) else None
    if isinstance(error, dict):
        message = str(error.get("message", "")).strip()
        status = str(error.get("status", "")).strip()
        if message and status:
            return f"{message} ({status})"
        if message:
            return message
    return str(body)[:300]
