from modules.candidate_generation.llm_client import LLMClient


def test_ollama_configuration_overrides_legacy_provider(monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "ollama")
    monkeypatch.setenv("AI_PROVIDER", "gemini")
    monkeypatch.setenv("OLLAMA_BASE_URL", "http://localhost:11434")
    monkeypatch.setenv("OLLAMA_MODEL", "qwen2.5-coder:7b")
    monkeypatch.setenv("OLLAMA_TIMEOUT", "300")

    client = LLMClient()

    assert client.provider == "ollama"
    assert client.is_configured
    assert client.status()["hint"] is None
    assert client.api_key is None
    assert client.api_base == "http://localhost:11434/v1"
    assert client.model == "qwen2.5-coder:7b"
    assert client.timeout == 300


def test_ollama_generation_uses_local_openai_compatible_endpoint(monkeypatch):
    client = LLMClient(provider="ollama", model="qwen2.5-coder:7b")
    request = {}

    class Response:
        status_code = 200

        @staticmethod
        def json():
            return {
                "choices": [
                    {"message": {"content": '{"optimized_code": "print(1)"}'}}
                ]
            }

    def fake_post(url, **kwargs):
        request["url"] = url
        request.update(kwargs)
        return Response()

    monkeypatch.setattr("modules.candidate_generation.llm_client.httpx.post", fake_post)

    result = client.generate_json("optimize this", system_instruction="Return JSON")

    assert result == {"optimized_code": "print(1)"}
    assert request["url"] == "http://localhost:11434/v1/chat/completions"
    assert "Authorization" not in request["headers"]
    assert request["json"]["model"] == "qwen2.5-coder:7b"
    assert request["json"]["max_tokens"] == client.max_output_tokens
    assert request["json"]["response_format"] == {"type": "json_object"}
