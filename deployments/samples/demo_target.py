"""Demo target for the OASIS CI regression MVP.

The demo captures a baseline from the clean version of this file,
then compares the regression version against that baseline.
"""

from __future__ import annotations


def has_target(items: list[int], target: int) -> bool:
    """Direct membership check."""
    return target in items
