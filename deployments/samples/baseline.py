"""Baseline version of the demo file.

CI demo starts from this file, then compares a changed version that
introduces an index-based loop so the regression layer has something
to report.
"""

from __future__ import annotations


def has_target(values: list[int], target: int) -> bool:
    """Direct membership check."""
    return target in values
