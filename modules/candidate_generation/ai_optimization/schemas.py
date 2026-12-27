"""Pydantic models for LangChain structured Gemini responses.

These models validate the model output before it reaches the existing
``Candidate`` dataclass. They are the only place the new workflow relies on
model-provided scores, and those scores are always predictions, never measured
results.
"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator

ImpactLevel = Literal["low", "medium", "high", "unknown"]


def _as_string_list(value: Any) -> list[str]:
    if value is None:
        return []
    if isinstance(value, str):
        text = value.strip()
        return [text] if text else []
    if isinstance(value, (list, tuple)):
        return [str(item).strip() for item in value if str(item).strip()]
    return [str(value)]


def _clamp(value: Any, low: float = 0.0, high: float = 1.0) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return low
    return max(low, min(high, number))


def _normalise_impact(value: Any) -> str:
    text = str(value or "unknown").strip().lower()
    return text if text in {"low", "medium", "high", "unknown"} else "unknown"


class CandidateChangeModel(BaseModel):
    """One candidate-specific modification reported by Gemini."""

    smell_id: str = ""
    description: str = ""
    before: str = ""
    after: str = ""

    @field_validator("smell_id", "description", "before", "after", mode="before")
    @classmethod
    def _coerce_text(cls, value: Any) -> str:
        return "" if value is None else str(value).strip()


class OptimizationCandidateModel(BaseModel):
    """One optimized candidate returned by Gemini."""

    candidate_id: str = Field(default="")
    source_code: str
    explanation: str = ""
    changes_made: list[CandidateChangeModel] = Field(default_factory=list)
    target_rule_ids: list[str] = Field(default_factory=list)
    expected_performance_benefits: str = ""
    expected_energy_benefits: str = ""
    correctness_risks: list[str] = Field(default_factory=list)
    trade_offs: list[str] = Field(default_factory=list)
    validation_requirements: list[str] = Field(default_factory=list)
    predicted_impact: ImpactLevel = "unknown"
    confidence: float = Field(default=0.5, ge=0.0, le=1.0)

    @field_validator("changes_made", mode="before")
    @classmethod
    def _coerce_changes(cls, value: Any) -> list[Any]:
        if value is None:
            return []
        if isinstance(value, dict):
            value = [value]
        if isinstance(value, str):
            text = value.strip()
            return [{"description": text}] if text else []
        if not isinstance(value, (list, tuple)):
            return []
        changes: list[Any] = []
        for item in value:
            if isinstance(item, dict):
                changes.append(item)
            elif item is not None and str(item).strip():
                changes.append({"description": str(item).strip()})
        return changes

    @field_validator(
        "target_rule_ids",
        "correctness_risks",
        "trade_offs",
        "validation_requirements",
        mode="before",
    )
    @classmethod
    def _coerce_lists(cls, value: Any) -> list[str]:
        return _as_string_list(value)

    @field_validator("predicted_impact", mode="before")
    @classmethod
    def _coerce_impact(cls, value: Any) -> str:
        return _normalise_impact(value)

    @field_validator("confidence", mode="before")
    @classmethod
    def _coerce_confidence(cls, value: Any) -> float:
        return _clamp(value, 0.0, 1.0)

    @field_validator("expected_performance_benefits", "expected_energy_benefits", mode="before")
    @classmethod
    def _coerce_text(cls, value: Any) -> str:
        return "" if value is None else str(value).strip()


class CandidateCollection(BaseModel):
    """Top-level structured response with all candidates."""

    # Required on purpose: an omitted list must not silently become an empty
    # candidate set after schema validation.
    candidates: list[OptimizationCandidateModel]
    no_safe_optimization: bool = False
    explanation: str = ""


class CandidateEvaluationModel(BaseModel):
    """Structured prediction about one candidate.

    Every score here is a model prediction. It never marks a candidate as
    verified, correct or energy-efficient on its own.
    """

    addresses_target_rule: bool = False
    technical_reasonableness: float = Field(default=0.0, ge=0.0, le=1.0)
    functionality_likely_preserved: bool = False
    readability_maintainability: float = Field(default=0.0, ge=0.0, le=1.0)
    performance_benefit_potential: ImpactLevel = "unknown"
    energy_benefit_potential: ImpactLevel = "unknown"
    estimated_risk: float = Field(default=1.0, ge=0.0, le=1.0)
    predicted_impact: ImpactLevel = "unknown"
    risks: list[str] = Field(default_factory=list)
    trade_offs: list[str] = Field(default_factory=list)
    rationale: str = ""
    recommendation: str = ""

    @field_validator(
        "technical_reasonableness",
        "readability_maintainability",
        "estimated_risk",
        mode="before",
    )
    @classmethod
    def _coerce_scores(cls, value: Any) -> float:
        return _clamp(value, 0.0, 1.0)

    @field_validator(
        "performance_benefit_potential",
        "energy_benefit_potential",
        "predicted_impact",
        mode="before",
    )
    @classmethod
    def _coerce_impact(cls, value: Any) -> str:
        return _normalise_impact(value)

    @field_validator("risks", "trade_offs", mode="before")
    @classmethod
    def _coerce_lists(cls, value: Any) -> list[str]:
        return _as_string_list(value)

    @field_validator("rationale", "recommendation", mode="before")
    @classmethod
    def _coerce_text(cls, value: Any) -> str:
        return "" if value is None else str(value).strip()


__all__ = [
    "CandidateChangeModel",
    "CandidateCollection",
    "CandidateEvaluationModel",
    "OptimizationCandidateModel",
]
