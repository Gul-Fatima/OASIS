"""Guard registry and evaluation context.

A guard is a named predicate over a matched syntax node. Guards are registered
by a declarative ``check`` name and evaluated with a small context object.
Composition (``all_of``, ``any_of``, ``not``) lives in ``composition.py``.
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from typing import Any, Callable, Mapping

from ast_grep_py import SgNode

PASSED = "passed"
FAILED = "failed"
UNRESOLVED = "unresolved"


@dataclass
class Guard:
    name: str
    status: str
    detail: str = ""

    def to_dict(self) -> dict[str, str]:
        return {"name": self.name, "status": self.status, "detail": self.detail}


@dataclass
class GuardContext:
    """Everything a guard needs: the node, captures, concepts, and parameters."""

    node: Any
    captures: Mapping[str, str]
    capture_nodes: Mapping[str, SgNode]
    tree_nodes: Mapping[tuple[int, int], Any]
    context: dict[str, str]
    definition: Mapping[str, Any]
    language: str
    concepts: Any
    adapter: Any = None

    def param(self, key: str, default: Any = None) -> Any:
        return self.definition.get(key, default)

    def guard_name(self) -> str:
        return str(self.definition.get("name", "guard"))

    def with_definition(self, definition: Mapping[str, Any]) -> "GuardContext":
        return replace(self, definition=definition)


GuardCheck = Callable[[GuardContext], Guard]

_REGISTRY: dict[str, GuardCheck] = {}


def register(*names: str) -> Callable[[GuardCheck], GuardCheck]:
    """Register a guard implementation under one or more declarative names."""

    def decorator(function: GuardCheck) -> GuardCheck:
        for name in names:
            if name in _REGISTRY:
                raise ValueError(f"Duplicate guard check registration: {name!r}")
            _REGISTRY[name] = function
        return function

    return decorator


def registered_checks() -> tuple[str, ...]:
    return tuple(sorted(_REGISTRY))


def lookup_check(name: str) -> GuardCheck:
    if name not in _REGISTRY:
        raise ValueError(f"Unknown guard check {name!r}")
    return _REGISTRY[name]


def evaluate_guard(ctx: GuardContext, definition: Mapping[str, Any]) -> tuple[Guard, dict[str, str]]:
    """Evaluate one guard definition and return its named result and context."""
    local = ctx.with_definition(definition)
    name = str(definition.get("name", "guard"))
    check = str(definition.get("check", "passed"))
    try:
        function = lookup_check(check)
    except ValueError:
        raise ValueError(f"Unknown guard check {check!r} for {name!r}") from None
    result = function(local)
    if not isinstance(result, Guard):
        raise ValueError(f"Guard check {check!r} must return a Guard")
    result.name = name
    return result, local.context


def status_from_bool(value: bool, detail: str = "", otherwise: str = "") -> Guard:
    """Convenience result for plain boolean predicates (name is set by caller)."""
    return Guard("", PASSED if value else FAILED, "" if value else (detail or otherwise))
