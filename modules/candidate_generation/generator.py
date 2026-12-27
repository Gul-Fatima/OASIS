"""LLM-assisted candidate generation.

Takes the energy smells detected in a file and asks the LLM for alternative
implementations that preserve functional correctness.

Design rules from CLAUDE.md:

* The LLM is an assistant, never an authority: an "estimated_impact" from the
  model is recorded as a *prediction* and never as a measured saving.
* Generated code is untrusted input — nothing here executes it. Execution
  belongs to the verification and benchmarking services.
* Every candidate carries enough metadata to be reproduced and audited
  (see CLAUDE.md section 13).
"""

from __future__ import annotations

import difflib
import hashlib
import json
import logging
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

from modules.candidate_generation.llm_client import (
    LLMError,
    LLMClient,
    LLMNotConfigured,
)
from modules.candidate_generation.prompts import (
    PROMPT_MULTI_CANDIDATE,
    PROMPT_OPTIMIZATION,
    PROMPT_SYSTEM,
)

logger = logging.getLogger(__name__)

FALLBACK_CHANGE_DESCRIPTION = (
    "No detailed change description was returned by the model."
)

# Predicted impact tiers -> a coarse numeric weight used by the ranker.
IMPACT_WEIGHTS = {"low": 0.4, "medium": 0.7, "high": 1.0}


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def code_fingerprint(code: str) -> str:
    """Stable short id for a piece of source code."""
    return hashlib.sha256(code.encode("utf-8")).hexdigest()[:12]


def generate_code_diff(original_code: str, optimized_code: str) -> str:
    """Return a unified diff of real changes, or an empty string if identical."""
    original_text = original_code or ""
    optimized_text = optimized_code or ""
    if not original_text.strip() and not optimized_text.strip():
        return ""
    if original_text.strip() == optimized_text.strip():
        return ""
    diff = difflib.unified_diff(
        original_text.splitlines(),
        optimized_text.splitlines(),
        fromfile="original",
        tofile="candidate",
        lineterm="",
    )
    return "\n".join(diff)


@dataclass
class Candidate:
    """One generated optimization candidate (CLAUDE.md section 13)."""

    candidate_id: str
    source_code: str
    parent_code_id: str
    opportunity_id: str
    strategy: str
    generation_method: str
    model: str
    target_smells: list[str] = field(default_factory=list)
    changes_made: list[dict[str, Any]] = field(default_factory=list)
    explanation: str = ""
    predicted_impact: str = "unknown"
    predicted_impact_score: float = 0.0
    confidence: float = 0.0
    correctness_status: str = "VERIFICATION_PENDING"
    benchmark_status: str = "BENCHMARK_PENDING"
    measured_energy: dict[str, Any] | None = None
    measured_time: dict[str, Any] | None = None
    measured_resources: dict[str, Any] | None = None
    final_status: str = "PREDICTED"
    # Structured outputs from the LangChain/Gemini workflow (predictions only).
    expected_performance_benefits: str = ""
    expected_energy_benefits: str = ""
    correctness_risks: list[str] = field(default_factory=list)
    trade_offs: list[str] = field(default_factory=list)
    validation_requirements: list[str] = field(default_factory=list)
    structured_candidate_id: str = ""
    # Original source code preserved next to the optimized ``source_code``.
    original_code: str = ""
    code_diff: str = ""
    # Actual generation path metadata (never inferred from configuration only).
    llm_provider: str = ""
    llm_framework: str = ""
    generation_backend: str = ""
    langchain_used: bool = False
    fallback_used: bool = False
    fallback_reason: str = ""
    created_at: str = field(default_factory=_now)

    def to_dict(self) -> dict[str, Any]:
        return {
            "candidate_id": self.candidate_id,
            "source_code": self.source_code,
            "parent_code_id": self.parent_code_id,
            "opportunity_id": self.opportunity_id,
            "strategy": self.strategy,
            "generation_method": self.generation_method,
            "model": self.model,
            "target_smells": self.target_smells,
            "changes_made": self.changes_made,
            "explanation": self.explanation,
            "predicted_impact": self.predicted_impact,
            "predicted_impact_score": self.predicted_impact_score,
            "confidence": self.confidence,
            "correctness_status": self.correctness_status,
            "benchmark_status": self.benchmark_status,
            "measured_energy": self.measured_energy,
            "measured_time": self.measured_time,
            "measured_resources": self.measured_resources,
            "final_status": self.final_status,
            "expected_performance_benefits": self.expected_performance_benefits,
            "expected_energy_benefits": self.expected_energy_benefits,
            "correctness_risks": self.correctness_risks,
            "trade_offs": self.trade_offs,
            "validation_requirements": self.validation_requirements,
            "structured_candidate_id": self.structured_candidate_id,
            "original_code": self.original_code,
            "code_diff": self.code_diff,
            "llm_provider": self.llm_provider,
            "llm_framework": self.llm_framework,
            "generation_backend": self.generation_backend,
            "langchain_used": self.langchain_used,
            "fallback_used": self.fallback_used,
            "fallback_reason": self.fallback_reason,
            "created_at": self.created_at,
            # Explicit reminder for the UI: nothing measured yet.
            "measurement_available": self.measured_energy is not None,
        }


def format_detections(detections: list[dict[str, Any]]) -> str:
    """Render detections as the compact text block the prompts expect."""
    if not detections:
        return "No specific energy smells were detected."

    lines: list[str] = []
    for index, detection in enumerate(detections, start=1):
        identifier = detection.get("subcategory_id") or detection.get("category_id")
        name = detection.get("subcategory_name") or detection.get("category_name")
        location = detection.get("location") or {}
        where = location.get("function") or location.get("file") or "file"
        line_no = location.get("line")
        position = f"{where} line {line_no}" if line_no else str(where)

        # The regex detector emits description/suggestion; the structural
        # matcher emits pattern/strategy from okeb.json. Accept both rather than
        # handing the model an empty Issue line.
        description = detection.get("description") or detection.get("pattern") or ""
        direction = detection.get("suggestion") or detection.get("strategy") or ""

        lines.append(
            f"{index}. [{identifier}] {name} ({detection.get('severity', 'unknown')} severity)\n"
            f"   Location: {position}\n"
            f"   Issue: {description}\n"
            f"   Suggested direction: {direction}"
        )

    return "\n".join(lines)


class CandidateGenerator:
    """Generates optimization candidates with the configured LLM."""

    def __init__(self, client: LLMClient | None = None) -> None:
        self.client = client or LLMClient()

    @property
    def is_available(self) -> bool:
        return self.client.is_configured

    # ------------------------------------------------------------
    # PUBLIC API
    # ------------------------------------------------------------

    def generate(
        self,
        source_code: str,
        detections: list[dict[str, Any]],
        language: str = "python",
        num_candidates: int = 1,
        path: str = "<unknown>",
    ) -> list[Candidate]:
        """Generate ``num_candidates`` optimization candidates.

        Raises ``LLMNotConfigured`` when no API key is set and ``LLMError``
        when the provider fails, so the caller can pick the right HTTP status.
        """
        if not detections:
            raise ValueError(
                "No energy smell detections were provided; nothing to optimise."
            )

        # Use the LangChain Gemini workflow when available (default) and keep
        # the existing manual client path for other providers or fallback.
        from modules.config import get_env_bool

        is_gemini = self._uses_langchain_gemini()
        use_langchain_flag = get_env_bool("OASIS_USE_LANGCHAIN_GEMINI", True)
        fallback_reason = ""

        if is_gemini:
            if not use_langchain_flag:
                fallback_reason = (
                    "OASIS_USE_LANGCHAIN_GEMINI is false; using legacy Gemini HTTP generation."
                )
            else:
                from modules.candidate_generation.ai_optimization import (
                    LangChainOptimizer,
                    langchain_available,
                )

                if langchain_available():
                    logger.info(
                        "Candidate generation starting: backend=LangChainOptimizer "
                        "provider=gemini model=%s",
                        getattr(self.client, "model", "unknown"),
                    )
                    optimizer = LangChainOptimizer()
                    candidates = optimizer.generate(
                        source_code=source_code,
                        detections=detections,
                        language=language,
                        num_candidates=num_candidates,
                        path=path,
                    )
                    logger.info(
                        "Candidate generation succeeded: backend=LangChainOptimizer "
                        "provider=gemini candidates=%d",
                        len(candidates),
                    )
                    return candidates
                fallback_reason = (
                    "LangChain Gemini integration is not available; "
                    "using legacy Gemini HTTP generation."
                )

        is_fallback = is_gemini and bool(fallback_reason)
        if is_fallback:
            logger.warning("LangChain fallback: %s", fallback_reason)

        logger.info(
            "Candidate generation starting: backend=LegacyLLMClient provider=%s model=%s",
            getattr(self.client, "provider", "unknown"),
            getattr(self.client, "model", "unknown"),
        )

        num_candidates = max(1, min(int(num_candidates), 5))
        parent_code_id = code_fingerprint(source_code)
        detections_text = format_detections(detections)
        opportunity_id = f"opp-{parent_code_id}"

        if num_candidates == 1:
            payload = self.client.generate_json(
                PROMPT_OPTIMIZATION.format(
                    detections=detections_text,
                    language=language,
                    original_code=source_code,
                ),
                system_instruction=PROMPT_SYSTEM,
            )
            raw_candidates = [payload]
        else:
            payload = self.client.generate_json(
                PROMPT_MULTI_CANDIDATE.format(
                    detections=detections_text,
                    language=language,
                    original_code=source_code,
                    num_candidates=num_candidates,
                ),
                system_instruction=PROMPT_SYSTEM,
            )
            raw_candidates = payload.get("candidates") or []
            if not raw_candidates:
                raise LLMError("The model returned no candidates.")

        candidates: list[Candidate] = []
        for index, raw in enumerate(raw_candidates, start=1):
            if not isinstance(raw, dict):
                continue
            candidate = self._build_candidate(
                raw=raw,
                index=index,
                source_code=source_code,
                parent_code_id=parent_code_id,
                opportunity_id=opportunity_id,
                language=language,
                path=path,
            )
            if candidate is not None:
                candidate.llm_provider = getattr(self.client, "provider", "") or ""
                candidate.llm_framework = "legacy_http"
                candidate.generation_backend = "LegacyLLMClient"
                candidate.langchain_used = False
                candidate.fallback_used = is_fallback
                candidate.fallback_reason = fallback_reason
                candidates.append(candidate)

        if not candidates:
            raise LLMError("The model response contained no usable candidate code.")

        logger.info(
            "Candidate generation succeeded: backend=LegacyLLMClient provider=%s candidates=%d",
            getattr(self.client, "provider", "unknown"),
            len(candidates),
        )

        return candidates

    def explain(
        self,
        original_code: str,
        candidate: Candidate,
        language: str = "python",
    ) -> str:
        """Ask the model for a human-readable rationale (optional extra call)."""
        from modules.candidate_generation.prompts import PROMPT_EXPLANATION

        prompt = PROMPT_EXPLANATION.format(
            language=language,
            original_code=original_code,
            optimized_code=candidate.source_code,
            changes=json.dumps(candidate.changes_made, indent=2, default=str),
        )
        return self.client.generate_text(prompt, system_instruction=PROMPT_SYSTEM)

    def _uses_langchain_gemini(self) -> bool:
        return getattr(self.client, "provider", None) == "gemini"

    # ------------------------------------------------------------
    # INTERNALS
    # ------------------------------------------------------------

    def _build_candidate(
        self,
        raw: dict[str, Any],
        index: int,
        source_code: str,
        parent_code_id: str,
        opportunity_id: str,
        language: str,
        path: str,
    ) -> Candidate | None:
        # Legacy JSON shape; see ai_optimization.optimizer for the structured
        # LangChain shape.
        optimized_code = raw.get("optimized_code") or raw.get("code")
        if not isinstance(optimized_code, str) or not optimized_code.strip():
            return None

        impact = str(raw.get("estimated_impact", "unknown")).strip().lower()
        if impact not in IMPACT_WEIGHTS:
            impact = "unknown"

        confidence = _clamp_float(raw.get("confidence"), 0.0, 1.0)

        target_smells = raw.get("target_smells") or []
        if not isinstance(target_smells, list):
            target_smells = [str(target_smells)]

        changes = raw.get("changes_made") or []
        if not isinstance(changes, list):
            changes = []
        valid_changes = [c for c in changes if isinstance(c, dict)]
        optimized_code = optimized_code.strip()
        if not valid_changes and optimized_code != source_code.strip():
            valid_changes = [
                {
                    "smell_id": "",
                    "description": FALLBACK_CHANGE_DESCRIPTION,
                    "before": "",
                    "after": "",
                }
            ]
        return Candidate(
            candidate_id=f"cand-{uuid.uuid4().hex[:10]}",
            source_code=optimized_code,
            original_code=source_code,
            code_diff=generate_code_diff(source_code, optimized_code),
            parent_code_id=parent_code_id,
            opportunity_id=opportunity_id,
            strategy=str(raw.get("description") or raw.get("strategy") or "LLM optimization"),
            generation_method="llm",
            model=self.client.model,
            target_smells=[str(s) for s in target_smells],
            changes_made=valid_changes,
            explanation=str(raw.get("explanation", "")),
            predicted_impact=impact,
            predicted_impact_score=IMPACT_WEIGHTS.get(impact, 0.0),
            confidence=confidence,
            # Predictions are not measurements: nothing is verified or measured yet.
            correctness_status="VERIFICATION_PENDING",
            benchmark_status="BENCHMARK_PENDING",
            final_status="PREDICTED",
        )


def _clamp_float(value: Any, low: float, high: float) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return low
    return max(low, min(high, number))


__all__ = [
    "Candidate",
    "CandidateGenerator",
    "FALLBACK_CHANGE_DESCRIPTION",
    "LLMError",
    "LLMNotConfigured",
    "code_fingerprint",
    "format_detections",
    "generate_code_diff",
]
