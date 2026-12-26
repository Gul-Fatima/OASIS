"""Tests for the LangChain + Gemini optimization integration.

Gemini calls are always mocked; no real API call is made.
"""

from __future__ import annotations

import pytest
from langchain_core.runnables import Runnable
from pydantic import ValidationError

from modules.candidate_generation.ai_optimization import (
    CandidateCollection,
    CandidateEvaluationModel,
    CandidateValidationOrchestrator,
    EVALUATION_PROMPT_TEMPLATE,
    LangChainCandidateEvaluator,
    LangChainGeminiClient,
    LangChainOptimizer,
    OPTIMIZATION_PROMPT_TEMPLATE,
    OptimizationCandidateModel,
    apply_evaluation,
    apply_validation,
    candidate_model_to_candidate,
    prepare_prompt_inputs,
)
from modules.candidate_generation.ai_optimization.llm_client import (
    _classify_provider_error,
)
from modules.candidate_generation.generator import Candidate, CandidateGenerator
from modules.candidate_generation.llm_client import (
    LLMError,
    LLMNotConfigured,
    LLMRequestError,
)
from modules.candidate_ranking import rank_candidates, score_candidate
from modules.optimization_decision import record_decision, load_decision_history


# ============================================================
# HELPERS
# ============================================================

SAMPLE_SOURCE = """def total(items):
    result = 0
    for item in items:
        result = result + item
    return result
"""

SAMPLE_DETECTION = {
    "rule_id": "C1.S2.R1",
    "subcategory_id": "C1.S2",
    "subcategory_name": "Inefficient loop",
    "description": "Use a built-in sum instead of a Python loop.",
    "location": {"file": "sample.py", "function": "total", "line": 3},
    "strategy": "Replace the loop with sum(items).",
    "evidence": "for-loop accumulating a value",
    "confidence": "high",
}

OPTIMIZED_SOURCE = """def total(items):
    return sum(items)
"""


def _candidate_payload(**overrides):
    payload = {
        "candidate_id": "model-1",
        "source_code": OPTIMIZED_SOURCE,
        "explanation": "Replaced the loop with the built-in sum.",
        "target_rule_ids": ["C1.S2.R1"],
        "expected_performance_benefits": "Likely faster for large inputs (prediction).",
        "expected_energy_benefits": "Potential energy reduction (unmeasured).",
        "correctness_risks": ["Check numeric types match previous behaviour."],
        "trade_offs": ["May change iteration errors for invalid inputs."],
        "validation_requirements": ["Run functional tests on sample inputs."],
        "predicted_impact": "medium",
        "confidence": 0.7,
    }
    payload.update(overrides)
    return payload


def _fake_llm_client(config=None, invoke=None):
    """Build a LangChainGeminiClient without touching the network."""

    class FakeClient(LangChainGeminiClient):
        def __init__(self):
            self.api_key = "test-key"
            self.model = "gemini-test"
            self.timeout = 5
            self.max_output_tokens = 1000
            self.temperature = 0.2
            self.api_base = "https://example.invalid"
            self.calls = []

        @property
        def is_configured(self):
            return True

        def status(self):
            return {"provider": "gemini", "configured": True, "model": self.model}

        def invoke_structured(self, prompt_template, schema, inputs, **kwargs):
            if invoke is None:
                return schema.model_validate(config)
            self.calls.append((prompt_template, schema, inputs, kwargs))
            return invoke(prompt_template, schema, inputs, kwargs)

    return FakeClient()


class _FakeRunnable(Runnable):
    def __init__(self, outcomes):
        self.outcomes = list(outcomes)
        self.attempts = 0

    def invoke(self, inputs, config=None, **kwargs):
        self.attempts += 1
        outcome = self.outcomes.pop(0) if self.outcomes else None
        if isinstance(outcome, Exception):
            raise outcome
        return outcome


class _FakeModel:
    def __init__(self, outcomes):
        self.runnable = _FakeRunnable(outcomes)

    def with_structured_output(self, schema):
        self.schema = schema
        return self.runnable


class _RetryingClient(LangChainGeminiClient):
    def __init__(self, outcomes):
        self.api_key = "test-key"
        self.model = "gemini-test"
        self.timeout = 5
        self.max_output_tokens = 1000
        self.temperature = 0.2
        self.api_base = "https://example.invalid"
        self.fake_model = _FakeModel(outcomes)

    @property
    def is_configured(self):
        return True

    def status(self):
        return {"provider": "gemini", "configured": True, "model": self.model}

    def _build_chat_model(self, temperature=None):
        return self.fake_model


# ============================================================
# 1. LANGCHAIN GEMINI INITIALIZATION
# ============================================================

def test_langchain_gemini_client_uses_existing_environment_config(monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "gemini")
    monkeypatch.setenv("GEMINI_API_KEY", "test-api-key")
    monkeypatch.setenv("GEMINI_MODEL", "gemini-test-model")
    monkeypatch.setenv("GEMINI_TIMEOUT_SECONDS", "45")
    monkeypatch.setenv("GEMINI_MAX_OUTPUT_TOKENS", "2048")
    monkeypatch.delenv("GEMINI_API_BASE", raising=False)

    client = LangChainGeminiClient()

    assert client.is_configured
    assert client.model == "gemini-test-model"
    assert client.timeout == 45
    assert client.max_output_tokens == 2048
    assert client.api_key == "test-api-key"

    chat_model = client._build_chat_model()
    assert chat_model.model == "gemini-test-model"


def test_langchain_gemini_client_reports_missing_key(monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "gemini")
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.setenv("GEMINI_API_KEY", "")

    client = LangChainGeminiClient()

    assert not client.is_configured
    with pytest.raises(LLMNotConfigured):
        client._build_chat_model()


# ============================================================
# 2. PROMPT TEMPLATE VARIABLE SUBSTITUTION
# ============================================================

def test_optimization_prompt_template_substitutes_all_variables():
    inputs = prepare_prompt_inputs(
        SAMPLE_SOURCE, [SAMPLE_DETECTION], "python", "sample.py"
    )
    inputs["num_candidates"] = 3

    rendered = str(OPTIMIZATION_PROMPT_TEMPLATE.format(**inputs))

    for expected in (
        "python",
        "C1.S2.R1",
        "Use a built-in sum instead of a Python loop.",
        "for-loop accumulating a value",
        "sample.py, function total, line 3",
        "Replace the loop with sum(items).",
        "result = result + item",
        "def total(items):",
        "Generate 3 genuinely different optimization candidates",
        "Do NOT invent performance or energy measurements",
    ):
        assert expected in rendered


def test_evaluation_prompt_template_substitutes_candidate_variables():
    inputs = prepare_prompt_inputs(
        SAMPLE_SOURCE, [SAMPLE_DETECTION], "python", "sample.py"
    )
    inputs.update(
        {
            "candidate_code": OPTIMIZED_SOURCE,
            "candidate_explanation": "Use sum.",
            "candidate_target_rule_ids": "C1.S2.R1",
            "candidate_predicted_benefits": "performance=medium; energy=low",
        }
    )

    rendered = str(EVALUATION_PROMPT_TEMPLATE.format(**inputs))

    assert "return sum(items)" in rendered
    assert "Use sum." in rendered
    assert "C1.S2.R1" in rendered
    assert "predictions only" in rendered


# ============================================================
# 3. STRUCTURED CANDIDATE PARSING
# ============================================================

def test_structured_candidate_schema_parses_and_coerces_fields():
    collection = CandidateCollection.model_validate(
        {
            "candidates": [
                _candidate_payload(
                    correctness_risks="Single string risk",
                    confidence=1.7,
                )
            ]
        }
    )

    candidate = collection.candidates[0]
    assert candidate.candidate_id == "model-1"
    assert candidate.source_code == OPTIMIZED_SOURCE
    assert candidate.target_rule_ids == ["C1.S2.R1"]
    assert candidate.correctness_risks == ["Single string risk"]
    assert candidate.confidence == 1.0
    assert candidate.predicted_impact == "medium"


def test_structured_candidate_schema_rejects_invalid_shape():
    with pytest.raises(ValidationError):
        CandidateCollection.model_validate({"candidates": [{"explanation": "missing code"}]})


def test_adapter_maps_structured_candidate_to_existing_candidate_interface():
    model = OptimizationCandidateModel.model_validate(_candidate_payload())

    candidate = candidate_model_to_candidate(
        model,
        1,
        source_code=SAMPLE_SOURCE,
        parent_code_id="parent1",
        opportunity_id="opp-parent1",
        model_name="gemini-test",
    )

    assert isinstance(candidate, Candidate)
    assert candidate.source_code == OPTIMIZED_SOURCE.strip()
    assert candidate.target_smells == ["C1.S2.R1"]
    assert candidate.predicted_impact == "medium"
    assert candidate.predicted_impact_score == 0.7
    assert candidate.correctness_status == "VERIFICATION_PENDING"
    assert candidate.expected_performance_benefits.startswith("Likely faster")
    assert candidate.expected_energy_benefits
    assert candidate.correctness_risks
    assert candidate.trade_offs
    assert candidate.validation_requirements
    data = candidate.to_dict()
    assert data["expected_energy_benefits"] == candidate.expected_energy_benefits
    assert "measured_energy" in data and data["measured_energy"] is None


# ============================================================
# 4. MULTIPLE CANDIDATE GENERATION
# ============================================================

def test_langchain_optimizer_generates_multiple_candidates():
    second = _candidate_payload(
        candidate_id="model-2",
        source_code="def total(items):\n    return __builtins__.sum(items)\n",
        explanation="Alternative implementation.",
    )
    client = _fake_llm_client(
        config={"candidates": [_candidate_payload(), second]}
    )
    optimizer = LangChainOptimizer(client=client)

    candidates = optimizer.generate(
        source_code=SAMPLE_SOURCE,
        detections=[SAMPLE_DETECTION],
        language="python",
        num_candidates=2,
        path="sample.py",
    )

    assert len(candidates) == 2
    assert all(isinstance(item, Candidate) for item in candidates)
    assert {item.target_smells[0] for item in candidates} == {"C1.S2.R1"}
    assert candidates[0].source_code != candidates[1].source_code


def test_langchain_optimizer_returns_original_when_no_safe_optimization():
    client = _fake_llm_client(
        config={
            "candidates": [],
            "no_safe_optimization": True,
            "explanation": "The change would alter behaviour for generator inputs.",
        }
    )
    optimizer = LangChainOptimizer(client=client)

    candidates = optimizer.generate(
        source_code=SAMPLE_SOURCE,
        detections=[SAMPLE_DETECTION],
        language="python",
        num_candidates=1,
        path="sample.py",
    )

    assert len(candidates) == 1
    assert candidates[0].source_code.strip() == SAMPLE_SOURCE.strip()
    assert "alter behaviour" in candidates[0].explanation
    assert candidates[0].correctness_status == "VERIFICATION_PENDING"


# ============================================================
# 5. INVALID MODEL RESPONSES
# ============================================================

def test_invalid_structured_output_retries_then_raises_safe_error():
    client = _RetryingClient(
        [
            ValidationError.from_exception_data("CandidateCollection", []),
            ValueError("empty response"),
        ]
    )

    prompt_inputs = prepare_prompt_inputs(
        SAMPLE_SOURCE, [SAMPLE_DETECTION], "python", "sample.py"
    )
    prompt_inputs["num_candidates"] = 1

    with pytest.raises(LLMRequestError) as error:
        client.invoke_structured(
            OPTIMIZATION_PROMPT_TEMPLATE,
            CandidateCollection,
            prompt_inputs,
            max_retries=1,
        )

    assert "valid structured output" in str(error.value)
    assert client.fake_model.runnable.attempts == 2


def test_invalid_structured_output_recovers_on_retry():
    collection = CandidateCollection.model_validate(
        {"candidates": [_candidate_payload()]}
    )
    client = _RetryingClient([ValueError("bad json"), collection])

    prompt_inputs = prepare_prompt_inputs(
        SAMPLE_SOURCE, [SAMPLE_DETECTION], "python", "sample.py"
    )
    prompt_inputs["num_candidates"] = 1

    result = client.invoke_structured(
        OPTIMIZATION_PROMPT_TEMPLATE,
        CandidateCollection,
        prompt_inputs,
        max_retries=1,
    )

    assert len(result.candidates) == 1
    assert client.fake_model.runnable.attempts == 2


def test_optimizer_handles_empty_candidate_response():
    client = _fake_llm_client(config={"candidates": []})
    optimizer = LangChainOptimizer(client=client)

    with pytest.raises(LLMError):
        optimizer.generate(
            source_code=SAMPLE_SOURCE,
            detections=[SAMPLE_DETECTION],
            language="python",
            num_candidates=1,
        )


def test_provider_error_messages_redact_key_and_classify_rate_limit():
    error = _classify_provider_error(
        RuntimeError("429 quota exceeded for key secret-key"), "secret-key"
    )
    assert "rate limit" in str(error).lower()
    assert "secret-key" not in str(error)


# ============================================================
# 6. CANDIDATE EVALUATION
# ============================================================

def test_candidate_evaluation_returns_prediction_metadata():
    evaluation_output = CandidateEvaluationModel.model_validate(
        {
            "addresses_target_rule": True,
            "technical_reasonableness": 0.8,
            "functionality_likely_preserved": True,
            "readability_maintainability": 0.9,
            "performance_benefit_potential": "medium",
            "energy_benefit_potential": "medium",
            "estimated_risk": 0.2,
            "predicted_impact": "medium",
            "risks": ["Numeric types may differ."],
            "trade_offs": ["None significant."],
            "rationale": "Built-in sum is equivalent.",
            "recommendation": "Validate with tests.",
        }
    )
    client = _fake_llm_client(config=evaluation_output)
    evaluator = LangChainCandidateEvaluator(client=client)

    candidate = {"source_code": OPTIMIZED_SOURCE, "explanation": "sum", "target_smells": ["C1.S2.R1"]}
    result = evaluator.evaluate(
        candidate,
        [SAMPLE_DETECTION],
        language="python",
        original_code=SAMPLE_SOURCE,
        path="sample.py",
    )

    assert result["status"] == "EVALUATED"
    assert result["source"] == "llm_prediction"
    assert result["measured"] is False
    assert result["addresses_target_rule"] is True
    assert result["estimated_risk"] == 0.2


def test_candidate_evaluation_failure_is_recorded_not_raised():
    client = _fake_llm_client(
        invoke=lambda *args: (_ for _ in ()).throw(LLMRequestError("rate limited"))
    )
    evaluator = LangChainCandidateEvaluator(client=client)

    result = evaluator.evaluate(
        {"source_code": OPTIMIZED_SOURCE, "target_smells": ["C1.S2.R1"]},
        [SAMPLE_DETECTION],
        language="python",
        original_code=SAMPLE_SOURCE,
    )

    assert result["status"] == "EVALUATION_FAILED"
    assert result["measured"] is False
    assert "rate limited" in result["error"]


# ============================================================
# 7. INTEGRATION WITH EXISTING RANKING MECHANISM
# ============================================================

def test_evaluation_feeds_existing_ranking_inputs_without_changing_weights():
    strong = {
        "candidate_id": "strong",
        "source_code": OPTIMIZED_SOURCE,
        "target_smells": ["C1.S2.R1"],
        "changes_made": [],
        "predicted_impact": "unknown",
        "confidence": 0.5,
    }
    weak = {
        "candidate_id": "weak",
        "source_code": OPTIMIZED_SOURCE + "\n# extra\n",
        "target_smells": ["C1.S2.R1"],
        "changes_made": [],
        "predicted_impact": "unknown",
        "confidence": 0.5,
    }
    evaluation = {
        "status": "EVALUATED",
        "predicted_impact": "high",
        "estimated_risk": 0.1,
    }
    failed_evaluation = {
        "status": "EVALUATED",
        "predicted_impact": "low",
        "estimated_risk": 0.9,
    }

    strong = apply_evaluation(strong, evaluation)
    weak = apply_evaluation(weak, failed_evaluation)

    ranked = rank_candidates(
        [weak, strong],
        original_code=SAMPLE_SOURCE,
        detection_count=1,
    )

    assert ranked[0]["candidate_id"] == "strong"
    assert ranked[0]["rank"] == 1
    assert ranked[0]["weights"] == {
        "energy_potential": 0.35,
        "correctness_confidence": 0.20,
        "smell_coverage": 0.15,
        "low_risk": 0.30,
    }
    assert ranked[0]["factors"]["energy_potential"] == 1.0
    assert ranked[0]["factors"]["transformation_risk"] == 0.1
    assert ranked[1]["factors"]["energy_potential"] == 0.4
    assert "llm_evaluation" in ranked[0]


def test_evaluation_does_not_claim_correctness_or_measured_energy():
    candidate = {
        "source_code": OPTIMIZED_SOURCE,
        "correctness_status": "VERIFICATION_PENDING",
        "measured_energy": None,
        "measured_time": None,
    }
    updated = apply_evaluation(
        candidate,
        {
            "status": "EVALUATED",
            "predicted_impact": "high",
            "estimated_risk": 0.0,
        },
    )

    assert updated["correctness_status"] == "VERIFICATION_PENDING"
    assert updated["measured_energy"] is None
    assert updated["llm_evaluation"]["status"] == "EVALUATED"


# ============================================================
# 8. VALIDATION FAILURE HANDLING
# ============================================================

class _FakeVerificationService:
    def __init__(self, result):
        self.result = result
        self.calls = 0

    def verify(self, **kwargs):
        self.calls += 1
        if isinstance(self.result, Exception):
            raise self.result
        return _FakeVerificationResult(self.result)


class _FakeVerificationResult:
    def __init__(self, data):
        self.data = data

    def to_dict(self):
        return self.data


def test_validation_failure_updates_status_and_ranker_risk():
    failed = {
        "status": "VERIFICATION_FAILED",
        "passed": False,
        "inconclusive": False,
        "syntax_ok": True,
        "behaviour_ok": False,
        "checks": [],
        "tests_total": 0,
        "tests_passed": 0,
        "tests_failed": 0,
        "errors": ["Output differs between the original and the candidate."],
        "notes": [],
    }
    service = _FakeVerificationService(failed)
    orchestrator = CandidateValidationOrchestrator(service=service)

    candidate = {
        "candidate_id": "c1",
        "source_code": OPTIMIZED_SOURCE,
        "predicted_impact": "high",
        "confidence": 1.0,
        "target_smells": ["C1.S2.R1"],
        "changes_made": [],
    }
    validated = orchestrator.validate(
        candidate, SAMPLE_SOURCE, language="python"
    )

    assert service.calls == 1
    assert validated["correctness_status"] == "VERIFICATION_FAILED"
    assert validated["validation_failed"] is True
    assert validated["risk"] == 1.0
    assert validated["validation"]["passed"] is False

    score_before = score_candidate(
        candidate, original_code=SAMPLE_SOURCE, detection_count=1
    )["score"]
    score_after = score_candidate(
        validated, original_code=SAMPLE_SOURCE, detection_count=1
    )["score"]
    assert score_after < score_before


def test_validation_error_is_recorded_instead_of_crashing():
    service = _FakeVerificationService(RuntimeError("sandbox unavailable"))
    orchestrator = CandidateValidationOrchestrator(service=service)

    validated = orchestrator.validate(
        {"candidate_id": "c2", "source_code": OPTIMIZED_SOURCE},
        SAMPLE_SOURCE,
        language="python",
    )

    assert validated["correctness_status"] == "VALIDATION_ERROR"
    assert validated["validation_failed"] is True
    assert validated["risk"] == 1.0
    assert "Validation error" in validated["verification"]["errors"][0]


def test_apply_validation_keeps_passing_candidate_status():
    verified = {
        "status": "VERIFIED",
        "passed": True,
        "inconclusive": False,
        "syntax_ok": True,
        "behaviour_ok": True,
        "errors": [],
    }
    updated = apply_validation({"candidate_id": "ok", "risk": 0.3}, verified)

    assert updated["correctness_status"] == "VERIFIED"
    assert updated["validation_failed"] is False
    assert updated["risk"] == 0.3


# ============================================================
# 9. EXISTING ACCEPT / REJECT WORKFLOW
# ============================================================

def test_accept_reject_workflow_persists_decisions(monkeypatch, tmp_path):
    monkeypatch.setattr(
        "modules.optimization_decision.service.results_dir",
        lambda: tmp_path,
    )

    accepted = record_decision(
        candidate_id="cand-1",
        status="VERIFIED",
        developer_action="ACCEPTED",
        rationale=["Verified and measured."],
    )
    rejected = record_decision(
        candidate_id="cand-2",
        status="VERIFICATION_FAILED",
        developer_action="REJECTED",
        rationale=["Behaviour changed."],
    )

    history = load_decision_history(limit=10)

    assert accepted["developer_action"] == "ACCEPTED"
    assert rejected["developer_action"] == "REJECTED"
    assert {item["candidate_id"] for item in history} == {"cand-1", "cand-2"}
    assert (tmp_path / "decisions.jsonl").exists()

    with pytest.raises(ValueError):
        record_decision(
            candidate_id="cand-3",
            status="VERIFIED",
            developer_action="MAYBE",
        )


# ============================================================
# 10. BACKWARD COMPATIBILITY
# ============================================================

class _LegacyClient:
    def __init__(self, provider="ollama", payload=None):
        self.provider = provider
        self.model = "legacy-model"
        self.is_configured = True
        self.payload = payload or {
            "optimized_code": OPTIMIZED_SOURCE,
            "description": "Legacy optimization",
            "explanation": "Legacy path",
            "target_smells": ["C1.S2.R1"],
            "estimated_impact": "low",
            "confidence": 0.5,
            "changes_made": [],
        }
        self.calls = 0

    def generate_json(self, prompt, system_instruction=None):
        self.calls += 1
        return self.payload


def test_non_gemini_providers_keep_existing_manual_generation_path():
    client = _LegacyClient(provider="ollama")
    generator = CandidateGenerator(client=client)

    candidates = generator.generate(
        source_code=SAMPLE_SOURCE,
        detections=[SAMPLE_DETECTION],
        language="python",
        num_candidates=1,
    )

    assert client.calls == 1
    assert len(candidates) == 1
    assert candidates[0].source_code == OPTIMIZED_SOURCE.strip()
    assert candidates[0].generation_method == "llm"
    assert candidates[0].expected_energy_benefits == ""


def test_gemini_can_fall_back_to_legacy_path_via_environment_flag(monkeypatch):
    monkeypatch.setenv("OASIS_USE_LANGCHAIN_GEMINI", "false")
    client = _LegacyClient(provider="gemini")
    generator = CandidateGenerator(client=client)

    candidates = generator.generate(
        source_code=SAMPLE_SOURCE,
        detections=[SAMPLE_DETECTION],
        language="python",
        num_candidates=1,
    )

    assert client.calls == 1
    assert candidates[0].source_code == OPTIMIZED_SOURCE.strip()


def test_gemini_uses_langchain_optimizer_by_default(monkeypatch):
    monkeypatch.setenv("OASIS_USE_LANGCHAIN_GEMINI", "true")
    sentinel = Candidate(
        candidate_id="cand-lc",
        source_code=OPTIMIZED_SOURCE,
        parent_code_id="parent",
        opportunity_id="opp",
        strategy="LangChain",
        generation_method="llm",
        model="gemini-test",
    )
    calls = []

    def fake_generate(self, **kwargs):
        calls.append(kwargs)
        return [sentinel]

    monkeypatch.setattr(LangChainOptimizer, "generate", fake_generate)
    client = _LegacyClient(provider="gemini")
    generator = CandidateGenerator(client=client)

    candidates = generator.generate(
        source_code=SAMPLE_SOURCE,
        detections=[SAMPLE_DETECTION],
        language="python",
        num_candidates=2,
        path="sample.py",
    )

    assert candidates == [sentinel]
    assert client.calls == 0
    assert calls and calls[0]["num_candidates"] == 2
