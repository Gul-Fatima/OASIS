"""Guard implementations for predicates checks."""

from __future__ import annotations

from .base import FAILED, PASSED, UNRESOLVED, Guard, GuardContext, register
from .analysis import (
    _capture_syntax, _data_identifiers, _expensive_before_cheap, _predicate_cost,
)

@register("poor_predicate_ordering")
def _check_poor_predicate_ordering(ctx: GuardContext) -> Guard:
    name = ctx.guard_name()
    definition = ctx.definition
    node = ctx.node
    captures = ctx.captures
    capture_nodes = ctx.capture_nodes
    tree_nodes = ctx.tree_nodes
    context = ctx.context
    detail = str(definition.get("detail", ""))
    check = str(definition.get("check", "passed"))
    left = _capture_syntax(
        str(definition.get("left_meta", "ORDER_LEFT")), capture_nodes, tree_nodes
    )
    right = _capture_syntax(
        str(definition.get("right_meta", "ORDER_RIGHT")), capture_nodes, tree_nodes
    )
    left_identifiers = _data_identifiers(left)
    right_identifiers = _data_identifiers(right)
    left_cost = _predicate_cost(left)
    right_cost = _predicate_cost(right)
    independent = (
        bool(left_identifiers)
        and bool(right_identifiers)
        and not (left_identifiers & right_identifiers)
    )
    valid = (
        independent
        and not _expensive_before_cheap(left, right)
        and left_cost >= 3
        and right_cost >= 3
        and left_cost > right_cost
    )
    return Guard(
        name,
        PASSED if valid else FAILED,
        "" if valid else "conditions are not independent pure predicates in a higher-to-lower cost order",
    )
