"""LangChain optimizer: OKEB finding -> prompt -> Gemini -> structured candidates.

The output is adapted to the existing ``Candidate`` dataclass so the current
ranking, verification, benchmarking and approval workflow stays unchanged.
"""

from __future__ import annotations

import logging
import uuid
from typing import Any

from modules.candidate_generation.ai_optimization.llm_client import (
    LangChainGeminiClient,
    langchain_available,
)
from modules.candidate_generation.ai_optimization.prompts import (
    OPTIMIZATION_PROMPT_TEMPLATE,
    prepare_prompt_inputs,
)
from modules.candidate_generation.ai_optimization.schemas import (
    CandidateCollection,
    OptimizationCandidateModel,
)
from modules.candidate_generation.generator import (
    IMPACT_WEIGHTS,
    Candidate,
    code_fingerprint,
)
from modules.candidate_generation.llm_client import LLMError, LLMNotConfigured

logger = logging.getLogger(__name__)


def candidate_model_to_candidate(
    model: OptimizationCandidateModel,
    index: int,
    *,
    source_code: str,
    parent_code_id: str,
    opportunity_id: str,
    model_name: str,
    fallback_rule_ids: list[str] | None = None,
) -> Candidate | None:
    """Adapt one structured Gemini candidate to the existing Candidate shape."""
    optimized_code = (model.source_code or "").strip()
    if not optimized_code:
        return None

    impact = str(model.predicted_impact or "unknown").strip().lower()
    if impact not in IMPACT_WEIGHTS:
        impact = "unknown"

    target_rule_ids = [str(item) for item in model.target_rule_ids if str(item).strip()]
    if not target_rule_ids and fallback_rule_ids:
        target_rule_ids = list(fallback_rule_ids)

    explanation = (model.explanation or "").strip()
    strategy = explanation.splitlines()[0][:160] if explanation else "LLM optimization"

    changes_made: list[dict[str, Any]] = []
    for rule_id in target_rule_ids:
        changes_made.append(
            {
                "smell_id": rule_id,
                "description": explanation or "Applied OKEB optimization guidance.",
                "before": "",
                "after": "",
            }
        )

    return Candidate(
        candidate_id=f"cand-{uuid.uuid4().hex[:10]}",
        source_code=optimized_code,
        parent_code_id=parent_code_id,
        opportunity_id=opportunity_id,
        strategy=strategy,
        generation_method="llm",
        model=model_name,
        target_smells=target_rule_ids,
        changes_made=changes_made,
        explanation=explanation,
        predicted_impact=impact,
        predicted_impact_score=IMPACT_WEIGHTS.get(impact, 0.0),
        confidence=max(0.0, min(1.0, float(model.confidence))),
        correctness_status="VERIFICATION_PENDING",
        benchmark_status="BENCHMARK_PENDING",
        final_status="PREDICTED",
        expected_performance_benefits=model.expected_performance_benefits,
        expected_energy_benefits=model.expected_energy_benefits,
        correctness_risks=list(model.correctness_risks),
        trade_offs=list(model.trade_offs),
        validation_requirements=list(model.validation_requirements),
        structured_candidate_id=model.candidate_id or f"model-candidate-{index}",
    )


class LangChainOptimizer:
    """Generates optimization candidates through LangChain + Gemini."""

    def __init__(
        self,
        client: LangChainGeminiClient | None = None,
        max_retries: int = 2,
    ) -> None:
        self.client = client or LangChainGeminiClient()
        self.max_retries = max_retries

    @property
    def is_available(self) -> bool:
        return langchain_available() and self.client.is_configured

    def generate(
        self,
        source_code: str,
        detections: list[dict[str, Any]],
        language: str = "python",
        num_candidates: int = 1,
        path: str = "<unknown>",
    ) -> list[Candidate]:
        if not detections:
            raise ValueError(
                "No energy smell detections were provided; nothing to optimise."
            )
        if not langchain_available():
            raise LLMError(
                "LangChain Google Gemini integration is not installed."
            )
        if not self.client.is_configured:
            hint = self.client.status().get("hint") or "Gemini is not configured."
            raise LLMNotConfigured(hint)

        num_candidates = max(1, min(int(num_candidates), 5))
        inputs = prepare_prompt_inputs(source_code, detections, language, path)
        inputs["num_candidates"] = num_candidates

        collection = self.client.invoke_structured(
            OPTIMIZATION_PROMPT_TEMPLATE,
            CandidateCollection,
            inputs,
            max_retries=self.max_retries,
        )

        parent_code_id = code_fingerprint(source_code)
        opportunity_id = f"opp-{parent_code_id}"
        fallback_rule_ids = [
            str(item).strip()
            for item in inputs["rule_id"].split(",")
            if str(item).strip() and str(item).strip() != "unknown"
        ]

        candidates: list[Candidate] = []
        for index, raw in enumerate(collection.candidates, start=1):
            candidate = candidate_model_to_candidate(
                raw,
                index,
                source_code=source_code,
                parent_code_id=parent_code_id,
                opportunity_id=opportunity_id,
                model_name=self.client.model,
                fallback_rule_ids=fallback_rule_ids,
            )
            if candidate is not None:
                candidates.append(candidate)

        if not candidates and collection.no_safe_optimization:
            explanation = (
                collection.explanation
                or "No safe optimization was identified; the original code is returned."
            )
            return [
                Candidate(
                    candidate_id=f"cand-{uuid.uuid4().hex[:10]}",
                    source_code=source_code.strip(),
                    parent_code_id=parent_code_id,
                    opportunity_id=opportunity_id,
                    strategy="No safe optimization",
                    generation_method="llm",
                    model=self.client.model,
                    target_smells=fallback_rule_ids,
                    explanation=explanation,
                    predicted_impact="unknown",
                    predicted_impact_score=0.0,
                    confidence=0.0,
                    correctness_status="VERIFICATION_PENDING",
                    benchmark_status="BENCHMARK_PENDING",
                    final_status="PREDICTED",
                    validation_requirements=[
                        "No optimization was proposed; review the explanation before use."
                    ],
                )
            ]

        if not candidates:
            raise LLMError("The model response contained no usable candidate code.")

        return candidates[:num_candidates]


__all__ = ["LangChainOptimizer", "candidate_model_to_candidate"]
