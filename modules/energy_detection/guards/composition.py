"""Declarative AND, OR, and NOT composition for guards.

Each composed guard still produces one named ``Guard`` result, so existing
output shape and confidence rules stay unchanged. Child checks are evaluated
through the same registry as ordinary guards.
"""

from __future__ import annotations

from typing import Any, Mapping

from .base import FAILED, PASSED, UNRESOLVED, Guard, GuardContext, evaluate_guard, register


def _children(definition: Mapping[str, Any]) -> list[Mapping[str, Any]]:
    children = definition.get("checks") or definition.get("of") or ()
    if not isinstance(children, (list, tuple)) or not children:
        name = definition.get("name", "guard")
        raise ValueError(f"Composed guard {name!r} needs a non-empty 'checks' list")
    for child in children:
        if not isinstance(child, dict) or not child.get("check"):
            raise ValueError(
                f"Composed guard {definition.get('name', 'guard')!r} has an invalid child: {child!r}"
            )
    return list(children)


@register("all_of")
def all_of(ctx: GuardContext) -> Guard:
    """Pass only when every child passes. Failure wins over unresolved."""
    unresolved: Guard | None = None
    for child in _children(ctx.definition):
        result, _ = evaluate_guard(ctx, child)
        if result.status == FAILED:
            return Guard(ctx.guard_name(), FAILED, result.detail)
        if result.status == UNRESOLVED and unresolved is None:
            unresolved = result
    if unresolved is not None:
        return Guard(ctx.guard_name(), UNRESOLVED, unresolved.detail)
    return Guard(ctx.guard_name(), PASSED, str(ctx.param("detail", "")))


@register("any_of")
def any_of(ctx: GuardContext) -> Guard:
    """Pass when any child passes; unresolved when no child passes but one is unknown."""
    unresolved: Guard | None = None
    failure: Guard | None = None
    for child in _children(ctx.definition):
        result, _ = evaluate_guard(ctx, child)
        if result.status == PASSED:
            return Guard(ctx.guard_name(), PASSED, str(ctx.param("detail", "")))
        if result.status == UNRESOLVED and unresolved is None:
            unresolved = result
        elif result.status == FAILED and failure is None:
            failure = result
    if unresolved is not None:
        return Guard(ctx.guard_name(), UNRESOLVED, unresolved.detail)
    detail = failure.detail if failure is not None else ""
    return Guard(ctx.guard_name(), FAILED, detail or str(ctx.param("detail", "")))


@register("not")
def negate(ctx: GuardContext) -> Guard:
    """Invert passed and failed. Unresolved stays unresolved."""
    child = ctx.definition.get("of") or ctx.definition.get("child")
    if not isinstance(child, dict) or not child.get("check"):
        raise ValueError(
            f"Negated guard {ctx.guard_name()!r} needs an 'of' guard definition"
        )
    result, _ = evaluate_guard(ctx, child)
    if result.status == PASSED:
        return Guard(ctx.guard_name(), FAILED, result.detail or str(ctx.param("detail", "")))
    if result.status == FAILED:
        return Guard(ctx.guard_name(), PASSED, str(ctx.param("detail", "")))
    return Guard(ctx.guard_name(), UNRESOLVED, result.detail)
