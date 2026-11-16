"""Optimization decision — the only place a candidate is called successful.

Decision hierarchy (module CLAUDE.md):

    Correctness → Benchmark validity → Measured energy → Performance → Resources

A candidate is IMPROVED only when it is verified *and* an empirical benchmark
shows a measured energy reduction larger than the measurement noise. Predicted
values never enter this calculation.

Adoption itself stays with the developer: ``record_decision`` stores an
ACCEPTED/REJECTED action in ``results/decisions.jsonl`` (experiment history).
"""

from __future__ import annotations

import json
import time
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from typing import Any

from modules.config import results_dir

# Outcomes (module CLAUDE.md).
IMPROVED = "IMPROVED"
NEUTRAL = "NEUTRAL"
REGRESSED = "REGRESSED"
FAILED = "FAILED"
REJECTED = "REJECTED"
ACCEPTED = "ACCEPTED"

DEFAULT_MIN_IMPROVEMENT_PERCENT = 5.0
MIN_NOISE_FLOOR_PERCENT = 2.0
MAX_NOISE_FLOOR_PERCENT = 25.0


# ------------------------------------------------------------
# REGRESSION / BASELINE HELPERS (CI MVP)
# ------------------------------------------------------------

class BaselineSnapshot:
    """A stored baseline for comparing one file across CI runs.

    MVP shape only: file identity + a small set of comparable signals.
    This is not a full profiling dataset; it is the smallest thing that
    lets ``compare_to_baseline`` report regressions and progressions.
    """

    def __init__(
        self,
        file_path: str,
        snapshot_at: str | None = None,
        baseline_summary: dict[str, Any] | None = None,
        baseline_detections: list[dict[str, Any]] | None = None,
        baseline_command: str | None = None,
        note: str | None = None,
    ) -> None:
        self.file_path = str(file_path)
        self.snapshot_at = snapshot_at or datetime.now(timezone.utc).isoformat()
        self.baseline_summary = baseline_summary or {}
        self.baseline_detections = list(baseline_detections or [])
        self.baseline_command = baseline_command or ""
        self.note = note or ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "file_path": self.file_path,
            "snapshot_at": self.snapshot_at,
            "baseline_summary": self.baseline_summary,
            "baseline_detections": self.baseline_detections,
            "baseline_command": self.baseline_command,
            "note": self.note,
        }


class RegressionResult:
    """Comparison of a current run against a stored baseline.

    Emphasises the question you asked for the MVP:

    * what changed vs baseline (detections and/or measurements)
    * whether the change is a regression, neutral, or improvement
    * which OKEB strategies are relevant to the changed signals
    """

    def __init__(
        self,
        file_path: str,
        baseline: BaselineSnapshot,
        current_summary: dict[str, Any] | None = None,
        current_detections: list[dict[str, Any]] | None = None,
        current_command: str | None = None,
        measured_improvement_percent: float | None = None,
        comparison_status: str = "INCONCLUSIVE",
        verdict: str = "NO_BASELINE",
        notes: list[str] | None = None,
        relevant_strategies: list[dict[str, Any]] | None = None,
    ) -> None:
        self.file_path = file_path
        self.baseline = baseline
        self.current_summary = current_summary or {}
        self.current_detections = list(current_detections or [])
        self.current_command = current_command or ""
        self.measured_improvement_percent = measured_improvement_percent
        self.comparison_status = comparison_status
        self.verdict = verdict
        self.notes = list(notes or [])
        self.relevant_strategies = list(relevant_strategies or [])

    def to_dict(self) -> dict[str, Any]:
        return {
            "file_path": self.file_path,
            "baseline": self.baseline.to_dict(),
            "current_summary": self.current_summary,
            "current_detections": self.current_detections,
            "current_command": self.current_command,
            "measured_improvement_percent": self.measured_improvement_percent,
            "comparison_status": self.comparison_status,
            "verdict": self.verdict,
            "notes": self.notes,
            "relevant_strategies": self.relevant_strategies,
        }


def _detection_location(detection: dict[str, Any]) -> dict[str, Any]:
    location = detection.get("location")
    return location if isinstance(location, dict) else {}


def _detection_line(detection: dict[str, Any]) -> int | None:
    """Line number for a detection, tolerating both record shapes."""
    line = detection.get("line")
    if line is None:
        line = _detection_location(detection).get("line")
    return line


def _detection_ids(detections: list[dict[str, Any]] | None) -> set[tuple[str | None, int | None]]:
    """Normalize detection records to comparable (rule/subcategory, line) keys.

    Some detectors still emit records without a concrete line number. Those are
    still comparable as presence/absence signals, but they are less useful for a
    PR comment. Keeping them in the set avoids false "no change" results.
    """
    if not detections:
        return set()
    return {
        (d.get("rule_id") or d.get("subcategory_id"), _detection_line(d))
        for d in detections
    }


def compare_to_baseline(
    baseline: BaselineSnapshot,
    current_summary: dict[str, Any] | None = None,
    current_detections: list[dict[str, Any]] | None = None,
    measured_improvement_percent: float | None = None,
    min_improvement_percent: float = DEFAULT_MIN_IMPROVEMENT_PERCENT,
) -> RegressionResult:
    """Compare the current run against a stored baseline.

    This is deliberately conservative for an MVP:

    * If there is no usable baseline measurement, the result is
      ``NO_BASELINE`` / ``INCONCLUSIVE`` rather than a guess.
    * If we have a measured energy delta, use the same threshold logic as
      the optimization decision module.
    * If we only have detection differences, report them as signals, not as
      measured regressions.
    """
    notes: list[str] = []
    strategies: list[dict[str, Any]] = []
    current_summary = current_summary or {}
    current_detections = list(current_detections or [])

    if not baseline.baseline_summary and measured_improvement_percent is None and not baseline.baseline_detections:
        return RegressionResult(
            file_path=baseline.file_path,
            baseline=baseline,
            current_summary=current_summary,
            current_detections=current_detections,
            current_command=baseline.baseline_command,
            comparison_status="INCONCLUSIVE",
            verdict="NO_BASELINE",
            notes=[
                "No baseline measurement is stored for this file, so no regression "
                "or improvement can be claimed.",
            ],
        )

    # --- detection delta ---
    baseline_ids = _detection_ids(baseline.baseline_detections)
    current_ids = _detection_ids(current_detections)

    new_ids = current_ids - baseline_ids
    resolved_ids = baseline_ids - current_ids

    if new_ids:
        notes.append(f"{len(new_ids)} new detection(s) vs baseline.")
    if resolved_ids:
        notes.append(f"{len(resolved_ids)} detection(s) resolved vs baseline.")

    # carry forward relevant strategy labels from the current detections
    for d in current_detections:
        rule_id = d.get("rule_id") or d.get("subcategory_id")
        line = _detection_line(d)
        if rule_id and (rule_id, line) in new_ids:
            strategies.append({
                "rule_id": rule_id,
                "category_id": d.get("category_id"),
                "subcategory_id": d.get("subcategory_id"),
                "subcategory_name": d.get("subcategory_name"),
                "strategy": d.get("strategy") or d.get("suggestion") or "",
                "severity": d.get("severity"),
                "function": _detection_location(d).get("function"),
                "description": d.get("description"),
                "line": line,
            })

    if new_ids:
        verdict = "REVIEW_REGRESSION_SIGNAL"
        comparison_status = "DETECTION_REGRESSION"
        notes.append(
            "Detections regressed vs baseline (" + str(len(new_ids)) + " new). "
            "The stored baseline does not contain a comparable measurement, "
            "so this is a detection signal, not a measured energy regression."
        )
    elif resolved_ids:
        verdict = "NO_REGRESSION"
        comparison_status = "IMPROVED_DETECTION"
        notes.append(f"Detections improved vs baseline ({len(resolved_ids)} resolved).")
    else:
        verdict = "NO_REGRESSION"
        comparison_status = "UNCHANGED"
        notes.append("No meaningful change vs baseline.")

    # --- measured energy delta, when available ---
    improvement = measured_improvement_percent
    if improvement is None:
        baseline_energy = baseline.baseline_summary.get("mean_energy_joules")
        current_energy = current_summary.get("mean_energy_joules")
        if baseline_energy and current_energy and baseline_energy > 0:
            improvement = (baseline_energy - current_energy) / baseline_energy * 100.0

    if improvement is not None:
        threshold = max(float(min_improvement_percent), MIN_NOISE_FLOOR_PERCENT)
        if improvement >= threshold:
            verdict = "IMPROVED"
            comparison_status = "MEASURED_IMPROVEMENT"
            notes.append(
                f"Measured energy change vs baseline: {improvement:+.2f}%."
            )
        elif improvement <= -threshold:
            verdict = "REGRESSION"
            comparison_status = "MEASURED_REGRESSION"
            notes.append(
                f"Measured energy regression vs baseline: {improvement:+.2f}%."
            )
        else:
            verdict = "NO_REGRESSION"
            comparison_status = "WITHIN_NOISE"
            notes.append(
                f"Measured energy change vs baseline: {improvement:+.2f}% "
                f"(within noise floor {threshold:.2f}%)."
            )

    return RegressionResult(
        file_path=baseline.file_path,
        baseline=baseline,
        current_summary=current_summary,
        current_detections=current_detections,
        current_command=baseline.baseline_command,
        measured_improvement_percent=improvement,
        comparison_status=comparison_status,
        verdict=verdict,
        notes=notes,
        relevant_strategies=strategies,
    )


# ------------------------------------------------------------
# EXISTING DECISION CODE
# ------------------------------------------------------------

@dataclass
class DecisionResult:
    """Outcome plus the evidence trail behind it."""

    status: str
    recommendation: str
    rationale: list[str] = field(default_factory=list)
    measured_improvement_percent: float | None = None
    predicted_impact: str | None = None
    considered_noise_floor_percent: float = MIN_NOISE_FLOOR_PERCENT
    correctness_status: str | None = None
    benchmark_status: str | None = None
    evidence: dict[str, Any] = field(default_factory=dict)
    decided_at: str = field(
        default_factory=lambda: datetime.now(timezone.utc).isoformat()
    )

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def noise_floor_percent(benchmark: dict[str, Any] | None) -> float:
    """Estimate the measurement noise floor from the benchmark spread.

    Small differences between runs are environmental noise; the threshold for
    calling something an improvement grows with the observed spread.
    """
    if not benchmark:
        return MIN_NOISE_FLOOR_PERCENT

    spreads = [
        benchmark.get("original_summary", {}).get("energy_spread_percent"),
        benchmark.get("candidate_summary", {}).get("energy_spread_percent"),
    ]
    observed = [float(s) for s in spreads if isinstance(s, (int, float))]
    if not observed:
        return MIN_NOISE_FLOOR_PERCENT

    return round(
        min(MAX_NOISE_FLOOR_PERCENT, max(MIN_NOISE_FLOOR_PERCENT, max(observed))), 2
    )


def decide(
    candidate: dict[str, Any] | None = None,
    verification: dict[str, Any] | None = None,
    benchmark: dict[str, Any] | None = None,
    min_improvement_percent: float = DEFAULT_MIN_IMPROVEMENT_PERCENT,
) -> DecisionResult:
    """Classify a candidate using correctness first, then measured energy."""
    candidate = candidate or {}
    rationale: list[str] = []

    predicted_impact = candidate.get("predicted_impact")

    # ----------------------------------------------------------
    # 1. CORRECTNESS GATE
    # ----------------------------------------------------------
    if verification is None:
        return DecisionResult(
            status="VERIFICATION_PENDING",
            recommendation="Run correctness verification before any energy claim.",
            rationale=["No verification result supplied."],
            predicted_impact=predicted_impact,
            benchmark_status=(benchmark or {}).get("status"),
        )

    correctness_status = verification.get("status")
    if not verification.get("passed"):
        if verification.get("inconclusive"):
            rationale.append(
                "Correctness could not be established automatically, so the "
                "candidate cannot be promoted."
            )
            rationale.append("Supply test cases or run the project's test suite.")
            return DecisionResult(
                status="VERIFICATION_PENDING",
                recommendation="Collect stronger correctness evidence.",
                rationale=rationale,
                predicted_impact=predicted_impact,
                correctness_status=correctness_status,
                benchmark_status=(benchmark or {}).get("status"),
                evidence={"verification": verification},
            )

        rationale.append("Candidate failed correctness verification.")
        rationale.append("Correctness has priority over energy: the candidate is rejected.")
        return DecisionResult(
            status=FAILED,
            recommendation="Discard the candidate — behaviour changed.",
            rationale=rationale,
            predicted_impact=predicted_impact,
            correctness_status=correctness_status,
            benchmark_status=(benchmark or {}).get("status"),
            evidence={"verification": verification},
        )

    rationale.append("Correctness verification passed.")

    # ----------------------------------------------------------
    # 2. BENCHMARK VALIDITY GATE
    # ----------------------------------------------------------
    if benchmark is None:
        return DecisionResult(
            status="BENCHMARK_PENDING",
            recommendation="Correct — now measure energy before claiming a saving.",
            rationale=rationale + ["No benchmark has been run yet."],
            predicted_impact=predicted_impact,
            correctness_status=correctness_status,
            evidence={"verification": verification},
        )

    benchmark_status = benchmark.get("status")
    improvement = benchmark.get("improvement_percent")

    if benchmark_status != "MEASURED" or improvement is None:
        rationale.append(
            f"Benchmark did not produce usable measurements (status: {benchmark_status})."
        )
        errors = benchmark.get("errors") or []
        rationale.extend(str(error) for error in errors[:3])
        return DecisionResult(
            status=FAILED,
            recommendation="Fix the benchmark before drawing conclusions.",
            rationale=rationale,
            predicted_impact=predicted_impact,
            correctness_status=correctness_status,
            benchmark_status=benchmark_status,
            evidence={"verification": verification, "benchmark": benchmark},
        )

    # ----------------------------------------------------------
    # 3. MEASURED ENERGY
    # ----------------------------------------------------------
    floor = noise_floor_percent(benchmark)
    threshold = round(max(float(min_improvement_percent), floor), 2)

    rationale.append(
        f"Measured energy change: {improvement:+.2f}% "
        f"(positive means the candidate used less energy)."
    )
    rationale.append(
        f"Decision threshold: {threshold:.2f}% (measurement noise floor {floor:.2f}%)."
    )

    if improvement >= threshold:
        status = IMPROVED
        recommendation = "Measured improvement exceeds the noise floor — safe to review."
    elif improvement <= -threshold:
        status = REGRESSED
        recommendation = "Measured regression — do not adopt."
    else:
        status = NEUTRAL
        recommendation = (
            "Difference is within measurement noise; not evidence of a real saving."
        )

    # ----------------------------------------------------------
    # 4. PERFORMANCE / RESOURCE TRADE-OFFS (context, never the decider)
    # ----------------------------------------------------------
    original_summary = benchmark.get("original_summary") or {}
    candidate_summary = benchmark.get("candidate_summary") or {}
    original_time = original_summary.get("mean_duration_seconds")
    candidate_time = candidate_summary.get("mean_duration_seconds")

    time_change = None
    if original_time and candidate_time and original_time > 0:
        time_change = (original_time - candidate_time) / original_time * 100

    if time_change is not None:
        rationale.append(f"Execution time change: {time_change:+.2f}% (faster is positive).")
        if status == IMPROVED and time_change < -threshold:
            rationale.append(
                "The candidate saved energy but ran measurably slower — confirm the "
                "trade-off is acceptable."
            )
        if status != IMPROVED and time_change > threshold and improvement <= 0:
            rationale.append(
                "The candidate is faster but used no less energy: performance alone "
                "does not imply an energy improvement."
            )

    if predicted_impact and predicted_impact != "unknown":
        rationale.append(
            f"Note: the model predicted '{predicted_impact}' impact. Prediction is "
            "recorded for comparison only and did not affect this verdict."
        )

    return DecisionResult(
        status=status,
        recommendation=recommendation,
        rationale=rationale,
        measured_improvement_percent=round(float(improvement), 4),
        predicted_impact=predicted_impact,
        considered_noise_floor_percent=threshold,
        correctness_status=correctness_status,
        benchmark_status=benchmark_status,
        evidence={
            "verification": verification,
            "benchmark": benchmark,
            "time_change_percent": time_change,
        },
    )


def record_decision(
    candidate_id: str,
    status: str,
    developer_action: str,
    rationale: list[str] | None = None,
    measured_improvement_percent: float | None = None,
) -> dict[str, Any]:
    """Persist a human accept/reject decision to the experiment history."""
    action = developer_action.strip().upper()
    if action not in {ACCEPTED, REJECTED}:
        raise ValueError("developer_action must be ACCEPTED or REJECTED.")

    record = {
        "candidate_id": candidate_id,
        "status": status,
        "measured_improvement_percent": measured_improvement_percent,
        "rationale": rationale or [],
        "developer_action": action,
        "timestamp": time.time(),
        "recorded_at": datetime.now(timezone.utc).isoformat(),
    }

    history_file = results_dir() / "decisions.jsonl"
    with history_file.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(record, default=str) + "\n")

    record["history_file"] = str(history_file)
    return record


def load_decision_history(limit: int = 50) -> list[dict[str, Any]]:
    """Read the most recent decisions (newest first)."""
    history_file = results_dir() / "decisions.jsonl"
    if not history_file.exists():
        return []

    records: list[dict[str, Any]] = []
    for line in history_file.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            records.append(json.loads(line))
        except json.JSONDecodeError:
            continue

    records.reverse()
    return records[:limit]


__all__ = [
    "ACCEPTED",
    "DEFAULT_MIN_IMPROVEMENT_PERCENT",
    "DecisionResult",
    "FAILED",
    "IMPROVED",
    "NEUTRAL",
    "REGRESSED",
    "REJECTED",
    "decide",
    "load_decision_history",
    "noise_floor_percent",
    "record_decision",
]
