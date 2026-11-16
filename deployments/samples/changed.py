"""Changed version of the demo file.

This regressor version keeps the same public API but replaces the direct
membership check with an index-based loop so the baseline comparison has a
clear detection delta for the MVP demo.
"""

from __future__ import annotations


def has_target(values: list[int], target: int) -> bool:
    """Manual scan over indices instead of a direct membership check."""
    for i in range(len(values)):
        if values[i] == target:
            return True
    return False
