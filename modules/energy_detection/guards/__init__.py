"""Reusable declarative guard library for the OKEB structural matcher.

Importing this package registers every built-in guard check. Rule patterns in
``rules.yaml`` refer to checks by name and can compose them with ``all_of``,
``any_of``, and ``not``.
"""

from __future__ import annotations

from .base import (
    FAILED,
    PASSED,
    UNRESOLVED,
    Guard,
    GuardContext,
    evaluate_guard,
    registered_checks,
)
from . import captures, composition, control, dataflow, generic, objects, predicates, resources  # noqa: F401

__all__ = [
    "FAILED",
    "PASSED",
    "UNRESOLVED",
    "Guard",
    "GuardContext",
    "evaluate_guard",
    "registered_checks",
]
