"""CI regression endpoints for the OASIS MVP.

Smallest useful slice of the "Energy Regression and Optimization Tracking in
CI/CD" idea:

* store a baseline for a file (measurement summary + detections + command)
* compare a current run against that baseline
* return a PR-style verdict: which signals changed, whether it is a regression,
  and which OKEB strategies are relevant

This deliberately does **not** generate candidates. It reuses the existing
detection pipeline and the existing decision threshold logic, and it treats
missing baselines and missing measurements as inconclusive rather than
inventing evidence.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from modules.code_understanding.language_config import get_language_config_manager
from modules.code_understanding.parser import parse_code
from modules.energy_detection.detector import detect_smells
from modules.optimization_decision import (
    BaselineSnapshot,
    RegressionResult,
    compare_file_to_baseline,
    delete_baseline,
    detection_summary,
    export_snapshot_file,
    get_baseline,
    list_snapshots,
    mark_baseline_current,
    store_baseline,
)

router = APIRouter(prefix="/api/ci", tags=["ci-regression"])


# ------------------------------------------------------------------
# REQUEST / RESPONSE MODELS
# ------------------------------------------------------------------


class BaselineStoreRequest(BaseModel):
    """Persist a baseline for one file."""

    file_path: str
    baseline_summary: dict[str, Any] | None = None
    baseline_detections: list[dict[str, Any]] | None = None
    baseline_command: str | None = None
    note: str | None = None


class BaselineCaptureRequest(BaseModel):
    """Capture a baseline directly from a file on disk.

    Useful for the demo: point OASIS at a file and store the current
    detections (and optional measurement summary) as the baseline.
    """

    file_path: str
    language: str = "auto"
    baseline_command: str | None = None
    note: str | None = None


class RegressionCompareRequest(BaseModel):
    """Compare a current run against the stored baseline for one file."""

    file_path: str
    current_summary: dict[str, Any] | None = None
    current_detections: list[dict[str, Any]] | None = None
    current_command: str | None = None
    measured_improvement_percent: float | None = None
    min_improvement_percent: float = Field(default=5.0, ge=0, le=100)


class SnapshotListResponse(BaseModel):
    snapshots: list[dict[str, Any]]
    count: int


class RegressionRun(BaseModel):
    """One current run to check against its stored baseline."""

    file_path: str
    current_summary: dict[str, Any] | None = None
    current_detections: list[dict[str, Any]] | None = None
    current_command: str | None = None
    measured_improvement_percent: float | None = None


class RegressionListRequest(BaseModel):
    """Return regressions only, for a PR comment style summary.

    A CI job passes the runs it just produced; only the runs whose verdict is a
    regression or a review signal are returned.
    """

    runs: list[RegressionRun] = Field(default_factory=list)
    min_improvement_percent: float = Field(default=5.0, ge=0, le=100)


# ------------------------------------------------------------------
# HELPERS
# ------------------------------------------------------------------


def _file_exists(path: str) -> Path:
    p = Path(path)
    if not p.exists():
        raise HTTPException(status_code=404, detail=f"File not found: {path}")
    return p


def _resolve_language(path: Path, source: str, requested: str) -> str:
    if requested and requested != "auto":
        return requested
    manager = get_language_config_manager()
    return (
        manager.detect_language_from_filename(str(path))
        or manager.detect_language_from_content(source)
        or "python"
    )


def _capture_detections_from_file(path: Path, language: str) -> list[dict[str, Any]]:
    source = path.read_text(encoding="utf-8")
    resolved = _resolve_language(path, source, language)
    if resolved != "python":
        raise HTTPException(
            status_code=400,
            detail=(
                "Baseline capture from disk currently supports Python only "
                "(detection pipeline limitation)."
            ),
        )
    state = parse_code(source, path=str(path), language=resolved)
    return detect_smells(state, source, resolved)


# ------------------------------------------------------------------
# BASELINE MANAGEMENT
# ------------------------------------------------------------------


@router.post("/baseline/store")
def store_baseline_route(request: BaselineStoreRequest) -> dict[str, Any]:
    """Store a baseline snapshot for one file."""
    if not request.file_path:
        raise HTTPException(status_code=400, detail="file_path is required.")
    snapshot = store_baseline(
        file_path=request.file_path,
        baseline_summary=request.baseline_summary,
        baseline_detections=request.baseline_detections,
        baseline_command=request.baseline_command,
        note=request.note,
    )
    return {
        "file_path": snapshot.file_path,
        "snapshot_at": snapshot.snapshot_at,
        "baseline_summary_keys": list(snapshot.baseline_summary.keys()),
        "baseline_detection_count": len(snapshot.baseline_detections),
        "note": snapshot.note,
    }


@router.post("/baseline/capture")
def capture_baseline_route(request: BaselineCaptureRequest) -> dict[str, Any]:
    """Capture a baseline from a file on disk."""
    path = _file_exists(request.file_path)
    detections = _capture_detections_from_file(path, request.language)

    snapshot = store_baseline(
        file_path=request.file_path,
        baseline_summary=detection_summary(detections),
        baseline_detections=detections,
        baseline_command=request.baseline_command,
        note=request.note,
    )
    return {
        "file_path": snapshot.file_path,
        "language": _resolve_language(path, path.read_text(encoding="utf-8"), request.language),
        "snapshot_at": snapshot.snapshot_at,
        "baseline_detection_count": len(snapshot.baseline_detections),
        "note": snapshot.note,
    }


@router.get("/baseline/{file_path:path}")
def get_baseline_route(file_path: str) -> dict[str, Any]:
    """Return the stored baseline for one file."""
    baseline = get_baseline(file_path)
    if baseline is None:
        raise HTTPException(status_code=404, detail=f"No baseline for {file_path}.")
    return baseline.to_dict()


@router.get("/baseline")
def list_baseline_route() -> SnapshotListResponse:
    """Return every stored baseline snapshot."""
    rows = list_snapshots()
    return SnapshotListResponse(snapshots=rows, count=len(rows))


@router.post("/baseline/{file_path:path}/refresh")
def refresh_baseline_route(file_path: str) -> dict[str, Any]:
    """Refresh the stored baseline timestamp to now."""
    snapshot = mark_baseline_current(file_path)
    return {
        "file_path": snapshot.file_path,
        "snapshot_at": snapshot.snapshot_at,
    }


@router.delete("/baseline/{file_path:path}")
def delete_baseline_route(file_path: str) -> dict[str, Any]:
    removed = delete_baseline(file_path)
    if not removed:
        raise HTTPException(status_code=404, detail=f"No baseline for {file_path}.")
    return {"file_path": file_path, "removed": True}


@router.get("/baseline/{file_path:path}/download")
def download_baseline_route(file_path: str) -> dict[str, Any]:
    """Return one baseline snapshot as a JSON payload for CI artifacts."""
    baseline = get_baseline(file_path)
    if baseline is None:
        raise HTTPException(status_code=404, detail=f"No baseline for {file_path}.")
    return baseline.to_dict()


# ------------------------------------------------------------------
# REGRESSION COMPARISON
# ------------------------------------------------------------------


@router.post("/compare")
def compare_route(request: RegressionCompareRequest) -> dict[str, Any]:
    """Compare a current run against the stored baseline for one file."""
    result = compare_file_to_baseline(
        file_path=request.file_path,
        current_summary=request.current_summary,
        current_detections=request.current_detections,
        current_command=request.current_command,
        measured_improvement_percent=request.measured_improvement_percent,
        min_improvement_percent=request.min_improvement_percent,
    )
    return result.to_dict()


@router.post("/regressions")
def list_regressions_route(request: RegressionListRequest) -> dict[str, Any]:
    """Return the runs whose verdict indicates a regression or review signal.

    A CI job posts the runs it just produced; OASIS compares each one against
    its stored baseline and keeps only the regressions. For a real integration
    this would be paired with a CI diff provider.
    """

    min_imp = request.min_improvement_percent
    regressions: list[dict[str, Any]] = []
    skipped: list[str] = []

    for run in request.runs:
        if get_baseline(run.file_path) is None:
            skipped.append(run.file_path)
            continue
        result = compare_file_to_baseline(
            file_path=run.file_path,
            current_summary=run.current_summary,
            current_detections=run.current_detections,
            current_command=run.current_command,
            measured_improvement_percent=run.measured_improvement_percent,
            min_improvement_percent=min_imp,
        )
        if result.verdict in {"REGRESSION", "REVIEW_REGRESSION_SIGNAL"}:
            regressions.append(result.to_dict())

    return {
        "count": len(regressions),
        "checked": len(request.runs),
        "skipped_no_baseline": skipped,
        "min_improvement_percent": min_imp,
        "regressions": regressions,
    }


@router.post("/regressions/check")
def regression_check_route(request: RegressionCompareRequest) -> dict[str, Any]:
    """PR-style check result for one file.

    Returns a machine-friendly verdict plus the human message you would paste
    into a PR comment for the MVP demo.
    """

    result = compare_file_to_baseline(
        file_path=request.file_path,
        current_summary=request.current_summary,
        current_detections=request.current_detections,
        current_command=request.current_command,
        measured_improvement_percent=request.measured_improvement_percent,
        min_improvement_percent=request.min_improvement_percent,
    )

    strategies = result.relevant_strategies
    strategy_lines = []
    for s in strategies[:5]:
        rule_id = s.get("rule_id") or s.get("subcategory_id")
        where = ""
        if s.get("line"):
            where = f" (line {s['line']}"
            where += f", {s['function']})" if s.get("function") else ")"
        strategy_lines.append(
            f"- {rule_id}{where}: {s.get('strategy') or s.get('subcategory_id') or 'review'}"
        )
    if len(strategies) > 5:
        strategy_lines.append(f"- ...plus {len(strategies) - 5} more")

    pr_message_parts = [f"File: `{result.file_path}`"]
    pr_message_parts.append(f"Verdict: {result.verdict}")

    if result.measured_improvement_percent is not None:
        pr_message_parts.append(
            f"Measured energy vs baseline: {result.measured_improvement_percent:+.2f}%"
        )

    if result.notes:
        pr_message_parts.append("Notes:")
        pr_message_parts.extend(f"- {n}" for n in result.notes)

    if strategy_lines:
        pr_message_parts.append("Relevant OKEB strategies:")
        pr_message_parts.extend(strategy_lines)

    return {
        "file_path": result.file_path,
        "verdict": result.verdict,
        "comparison_status": result.comparison_status,
        "measured_improvement_percent": result.measured_improvement_percent,
        "pr_message": "\n".join(pr_message_parts),
        "notes": result.notes,
        "relevant_strategies": result.relevant_strategies,
        "baseline": result.baseline.to_dict(),
        "current_summary": result.current_summary,
        "current_detections": result.current_detections,
    }
