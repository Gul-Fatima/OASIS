"""Optimization Decision Module

Combines correctness, benchmarking and measured energy results to determine
the outcome of an optimization candidate. Final adoption always remains a
human decision.

The CI MVP adds a small baseline/regression layer for comparing a file
against a stored baseline run: ``baseline`` and ``regression``.
"""

from .service import (
    ACCEPTED,
    DEFAULT_MIN_IMPROVEMENT_PERCENT,
    FAILED,
    IMPROVED,
    NEUTRAL,
    REGRESSED,
    REJECTED,
    DecisionResult,
    decide,
    load_decision_history,
    noise_floor_percent,
    record_decision,
)

from .baseline import (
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

__all__ = [
    "ACCEPTED",
    "BaselineSnapshot",
    "DEFAULT_MIN_IMPROVEMENT_PERCENT",
    "DecisionResult",
    "FAILED",
    "IMPROVED",
    "NEUTRAL",
    "REGRESSED",
    "REJECTED",
    "RegressionResult",
    "baseline",
    "compare_file_to_baseline",
    "decide",
    "delete_baseline",
    "detection_summary",
    "export_snapshot_file",
    "get_baseline",
    "list_snapshots",
    "mark_baseline_current",
    "noise_floor_percent",
    "record_decision",
    "store_baseline",
]
