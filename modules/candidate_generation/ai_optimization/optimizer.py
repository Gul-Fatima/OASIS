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
    FALLBACK_CHANGE_DESCRIPTION,
    IMPACT_WEIGHTS,
    Candidate,
    code_fingerprint,
    generate_code_diff,
)
from modules.candidate_generation.llm_client import LLMError, LLMNotConfigured

logger = logging.getLogger(__name__)


def _langchain_metadata() -> dict[str, Any]:
    return {
        "llm_provider": "gemini",
        "llm_framework": "langchain",
        "generation_backend": "LangChainOptimizer",
        "langchain_used": True,
        "fallback_used": False,
        "fallback_reason": "",
    }


def _validate_candidate_collection(collection: CandidateCollection) -> None:
    """Reject schema-valid responses that carry no candidate source code."""
    if collection.candidates:
        if all(
            not (candidate.source_code or "").strip()
            for candidate in collection.candidates
        ):
            raise ValueError(
                "The model returned candidate entries with empty source_code."
            )
        return
    if collection.no_safe_optimization:
        return
    raise ValueError(
        "The model returned a valid response without candidate entries."
    )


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
    for change in model.changes_made:
        description = (change.description or "").strip()
        before = (change.before or "").strip()
        after = (change.after or "").strip()
        if not (description or before or after):
            continue
        changes_made.append(
            {
                "smell_id": (change.smell_id or "").strip(),
                "description": description or FALLBACK_CHANGE_DESCRIPTION,
                "before": before,
                "after": after,
            }
        )

    if not changes_made and optimized_code != source_code.strip():
        # Never invent changes: show a clear fallback message when the model did
        # not return structured change details for a modified candidate.
        changes_made.append(
            {
                "smell_id": "",
                "description": FALLBACK_CHANGE_DESCRIPTION,
                "before": "",
                "after": "",
            }
        )

    return Candidate(
        candidate_id=f"cand-{uuid.uuid4().hex[:10]}",
        source_code=optimized_code,
        original_code=source_code,
        code_diff=generate_code_diff(source_code, optimized_code),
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
        **_langchain_metadata(),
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

        logger.info(
            "LangChainOptimizer generation starting: provider=gemini model=%s candidates=%d",
            self.client.model,
            num_candidates,
        )
        collection = self.client.invoke_structured(
            OPTIMIZATION_PROMPT_TEMPLATE,
            CandidateCollection,
            inputs,
            max_retries=self.max_retries,
            response_validator=_validate_candidate_collection,
        )
        logger.info(
            "LangChainOptimizer response parsed: candidates=%d no_safe_optimization=%s",
            len(collection.candidates),
            collection.no_safe_optimization,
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
            else:
                logger.warning(
                    "LangChainOptimizer skipped candidate %d: empty source_code",
                    index,
                )

        if not candidates and collection.no_safe_optimization:
            explanation = (
                collection.explanation
                or "No safe optimization was identified; the original code is returned."
            )
            return [
                Candidate(
                    candidate_id=f"cand-{uuid.uuid4().hex[:10]}",
                    source_code=source_code.strip(),
                    original_code=source_code,
                    code_diff="",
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
                    **_langchain_metadata(),
                )
            ]

        if not candidates:
            if collection.candidates:
                reason = (
                    "The model returned a valid response, but candidate entries "
                    "contained no usable source_code."
                )
            else:
                reason = (
                    "Candidate extraction failed: the model response contained "
                    "no candidate entries."
                )
            logger.error("LangChainOptimizer generation failed: %s", reason)
            raise LLMError(reason)

        result = candidates[:num_candidates]
        logger.info(
            "LangChainOptimizer generation succeeded: provider=gemini candidates=%d",
            len(result),
        )
        return result


__all__ = ["LangChainOptimizer", "candidate_model_to_candidate", "FALLBACK_CHANGE_DESCRIPTION"]
