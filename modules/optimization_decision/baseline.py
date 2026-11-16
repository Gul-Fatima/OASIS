"""Baseline snapshot + regression comparison for the CI MVP.

Smallest possible layer that lets OASIS answer:

* what changed vs the previous run
* whether the change looks like a regression
* which OKEB strategies are relevant to the changed signals

It reuses the existing detection pipeline and the existing decision
threshold logic, but it is aimed at comparing two runs of the same
file rather than at generating and benchmarking candidates.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from modules.config import results_dir
from modules.optimization_decision.service import (
    BaselineSnapshot,
    RegressionResult,
    compare_to_baseline,
)

SNAPSHOTS_FILE = results_dir() / "baseline_snapshots.json"

ORDER_BY = "file_path"


def detection_summary(detections: list[dict[str, Any]] | None) -> dict[str, Any]:
    """Smallest comparable summary of a detection run.

    Always returns a non-empty dict so a stored baseline with zero detections is
    still recognisable as a captured baseline (a clean file is a real baseline).
    """
    by_sub: dict[str, int] = {}
    for d in detections or []:
        key = d.get("subcategory_id") or d.get("category_id") or "unknown"
        by_sub[key] = by_sub.get(key, 0) + 1
    return {"detection_count": len(detections or []), "by_subcategory": by_sub}


def load_snapshots() -> dict[str, Any]:
    """Return the current snapshot store (empty dict if missing/corrupt)."""
    if not SNAPSHOTS_FILE.exists():
        return {}
    try:
        data = json.loads(SNAPSHOTS_FILE.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            return data
    except (json.JSONDecodeError, OSError):
        pass
    return {}


def save_snapshots(store: dict[str, Any]) -> None:
    SNAPSHOTS_FILE.parent.mkdir(parents=True, exist_ok=True)
    SNAPSHOTS_FILE.write_text(
        json.dumps(store, indent=2, default=str), encoding="utf-8"
    )


def store_baseline(
    file_path: str,
    baseline_summary: dict[str, Any] | None = None,
    baseline_detections: list[dict[str, Any]] | None = None,
    baseline_command: str | None = None,
    note: str | None = None,
) -> BaselineSnapshot:
    """Persist a new baseline snapshot for one file."""
    snapshot = BaselineSnapshot(
        file_path=file_path,
        baseline_summary=baseline_summary or {},
        baseline_detections=list(baseline_detections or []),
        baseline_command=baseline_command or "",
        note=note or "",
    )
    store = load_snapshots()
    store[snapshot.file_path] = snapshot.to_dict()
    save_snapshots(store)
    return snapshot


def get_baseline(file_path: str) -> BaselineSnapshot | None:
    """Return the stored baseline for one file, if any."""
    store = load_snapshots()
    record = store.get(file_path)
    if not record:
        return None
    return BaselineSnapshot(**record)


def list_snapshots() -> list[dict[str, Any]]:
    """Return every stored baseline, newest snapshot_at first."""
    store = load_snapshots()
    rows = list(store.values())
    rows.sort(
        key=lambda row: row.get("snapshot_at") or "",
        reverse=True,
    )
    return rows


def compare_file_to_baseline(
    file_path: str,
    current_summary: dict[str, Any] | None = None,
    current_detections: list[dict[str, Any]] | None = None,
    current_command: str | None = None,
    measured_improvement_percent: float | None = None,
    min_improvement_percent: float = 5.0,
) -> RegressionResult:
    """ Compare one file against its stored baseline, if one exists. """
    baseline = get_baseline(file_path)
    if baseline is None:
        return RegressionResult(
            file_path=file_path,
            baseline=BaselineSnapshot(file_path=file_path),
            current_summary=current_summary or {},
            current_detections=list(current_detections or []),
            current_command=current_command or "",
            comparison_status="INCONCLUSIVE",
            verdict="NO_BASELINE",
            notes=[f"No baseline snapshot found for {file_path}."],
        )
    return compare_to_baseline(
        baseline,
        current_summary=current_summary,
        current_detections=current_detections,
        measured_improvement_percent=measured_improvement_percent,
        min_improvement_percent=min_improvement_percent,
    )


def mark_baseline_current(file_path: str) -> BaselineSnapshot:
    """Refresh the stored baseline's timestamp to now without changing data."""
    store = load_snapshots()
    record = store.get(file_path)
    if not record:
        raise ValueError(f"No baseline snapshot found for {file_path}.")
    record["snapshot_at"] = datetime.now(timezone.utc).isoformat()
    store[file_path] = record
    save_snapshots(store)
    return BaselineSnapshot(**record)


def delete_baseline(file_path: str) -> bool:
    """Remove a stored baseline. Returns True when one was removed."""
    store = load_snapshots()
    if file_path not in store:
        return False
    del store[file_path]
    save_snapshots(store)
    return True


def export_snapshot_file(out_path: Path | str, file_path: str) -> Path:
    """Write one baseline snapshot to a JSON file for inspection/CI artifacts."""
    baseline = get_baseline(file_path)
    if baseline is None:
        raise ValueError(f"No baseline snapshot found for {file_path}.")
    target = Path(out_path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(
        json.dumps(baseline.to_dict(), indent=2, default=str), encoding="utf-8"
    )
    return target
