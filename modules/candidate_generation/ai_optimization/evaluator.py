"""Optional LangChain candidate evaluation that feeds the existing ranker.

The evaluator never marks a candidate correct or energy-efficient. Its output
is stored under ``llm_evaluation`` with ``measured: false``. Only when an
evaluation succeeds do its predicted impact and estimated risk feed the
fields the existing ranker already reads (``predicted_impact`` and ``risk``),
without changing any ranking weights.
"""

from __future__ import annotations

import logging
from typing import Any

from modules.candidate_generation.ai_optimization.llm_client import (
    LangChainGeminiClient,
    langchain_available,
)
from modules.candidate_generation.ai_optimization.prompts import (
    EVALUATION_PROMPT_TEMPLATE,
    prepare_prompt_inputs,
)
from modules.candidate_generation.ai_optimization.schemas import (
    CandidateEvaluationModel,
)
from modules.candidate_generation.llm_client import LLMError

logger = logging.getLogger(__name__)

VALID_IMPACTS = {"low", "medium", "high"}


class LangChainCandidateEvaluator:
    """Evaluates candidates with structured LangChain output."""

    def __init__(
        self,
        client: LangChainGeminiClient | None = None,
        max_retries: int = 1,
    ) -> None:
        self.client = client or LangChainGeminiClient(temperature=0.0)
        self.max_retries = max_retries

    @property
    def is_available(self) -> bool:
        return langchain_available() and self.client.is_configured

    def evaluate(
        self,
        candidate: dict[str, Any],
        detections: list[dict[str, Any]],
        language: str = "python",
        original_code: str = "",
        path: str = "<unknown>",
    ) -> dict[str, Any]:
        """Return an evaluation record. Failures never raise."""
        if not self.is_available:
            return {"status": "SKIPPED", "reason": "LangChain Gemini is not available."}

        inputs = prepare_prompt_inputs(original_code, detections, language, path)
        inputs.update(
            {
                "candidate_code": str(candidate.get("source_code") or ""),
                "candidate_explanation": str(candidate.get("explanation") or ""),
                "candidate_target_rule_ids": ", ".join(
                    str(item) for item in (candidate.get("target_smells") or [])
                )
                or "unknown",
                "candidate_predicted_benefits": (
                    f"performance={candidate.get('expected_performance_benefits') or 'unknown'}; "
                    f"energy={candidate.get('expected_energy_benefits') or 'unknown'}; "
                    f"impact={candidate.get('predicted_impact') or 'unknown'}"
                ),
            }
        )

        try:
            model_output = self.client.invoke_structured(
                EVALUATION_PROMPT_TEMPLATE,
                CandidateEvaluationModel,
                inputs,
                temperature=0.0,
                max_retries=self.max_retries,
            )
        except LLMError as exc:
            logger.warning("Candidate evaluation failed: %s", exc)
            return {
                "status": "EVALUATION_FAILED",
                "source": "llm_prediction",
                "measured": False,
                "error": str(exc)[:300],
            }
        except Exception as exc:  # never break candidate generation
            logger.warning(
                "Candidate evaluation failed unexpectedly: %s", exc.__class__.__name__
            )
            return {
                "status": "EVALUATION_FAILED",
                "source": "llm_prediction",
                "measured": False,
                "error": f"Evaluation failed: {exc.__class__.__name__}",
            }

        return {
            "status": "EVALUATED",
            "source": "llm_prediction",
            "measured": False,
            "prediction_note": (
                "LLM evaluation is a prediction only; verification and measurement "
                "decide correctness and energy savings."
            ),
            **model_output.model_dump(),
        }


def apply_evaluation(
    candidate: dict[str, Any], evaluation: dict[str, Any]
) -> dict[str, Any]:
    """Attach evaluation metadata and feed existing ranking inputs.

    Only ``predicted_impact`` and ``risk`` (existing ranker inputs) are
    updated. Correctness and measured fields are never changed here.
    """
    updated = dict(candidate)
    updated["llm_evaluation"] = evaluation

    if evaluation.get("status") == "EVALUATED":
        impact = str(evaluation.get("predicted_impact") or "").lower()
        if impact in VALID_IMPACTS:
            updated["predicted_impact"] = impact

        try:
            risk = float(evaluation.get("estimated_risk"))
            if 0.0 <= risk <= 1.0:
                updated["risk"] = round(risk, 4)
        except (TypeError, ValueError):
            pass

    return updated


def evaluate_candidates(
    candidates: list[dict[str, Any]],
    detections: list[dict[str, Any]],
    language: str = "python",
    original_code: str = "",
    path: str = "<unknown>",
    evaluator: LangChainCandidateEvaluator | None = None,
) -> list[dict[str, Any]]:
    """Evaluate each candidate; skip cleanly when the evaluator is unavailable."""
    evaluator = evaluator or LangChainCandidateEvaluator()
    if not evaluator.is_available:
        return candidates

    evaluated: list[dict[str, Any]] = []
    for candidate in candidates:
        result = evaluator.evaluate(
            candidate,
            detections,
            language=language,
            original_code=original_code,
            path=path,
        )
        evaluated.append(apply_evaluation(candidate, result))
    return evaluated


__all__ = [
    "LangChainCandidateEvaluator",
    "apply_evaluation",
    "evaluate_candidates",
]
