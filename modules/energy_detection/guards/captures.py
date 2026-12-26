"""Guard implementations for captures checks."""

from __future__ import annotations

import re

from .base import FAILED, PASSED, UNRESOLVED, Guard, GuardContext, register
from .analysis import (
    _field, _is_empty_container_check, _literal_node, _node_at_span, _string_literal_contents, _text,
)

@register("passed")
def _check_passed(ctx: GuardContext) -> Guard:
    name = ctx.guard_name()
    definition = ctx.definition
    node = ctx.node
    captures = ctx.captures
    capture_nodes = ctx.capture_nodes
    tree_nodes = ctx.tree_nodes
    context = ctx.context
    detail = str(definition.get("detail", ""))
    check = str(definition.get("check", "passed"))
    return Guard(name, PASSED, detail)

@register("unresolved")
def _check_unresolved(ctx: GuardContext) -> Guard:
    name = ctx.guard_name()
    definition = ctx.definition
    node = ctx.node
    captures = ctx.captures
    capture_nodes = ctx.capture_nodes
    tree_nodes = ctx.tree_nodes
    context = ctx.context
    detail = str(definition.get("detail", ""))
    check = str(definition.get("check", "passed"))
    return Guard(name, UNRESOLVED, detail)

@register("required_capture")
def _check_required_capture(ctx: GuardContext) -> Guard:
    name = ctx.guard_name()
    definition = ctx.definition
    node = ctx.node
    captures = ctx.captures
    capture_nodes = ctx.capture_nodes
    tree_nodes = ctx.tree_nodes
    context = ctx.context
    detail = str(definition.get("detail", ""))
    check = str(definition.get("check", "passed"))
    variable = str(definition.get("variable", ""))
    found = bool(captures.get(variable))
    return Guard(name, PASSED if found else FAILED, "" if found else f"{variable} capture is missing")

@register("regex_literal_prefix")
def _check_regex_literal_prefix(ctx: GuardContext) -> Guard:
    name = ctx.guard_name()
    definition = ctx.definition
    node = ctx.node
    captures = ctx.captures
    capture_nodes = ctx.capture_nodes
    tree_nodes = ctx.tree_nodes
    context = ctx.context
    detail = str(definition.get("detail", ""))
    check = str(definition.get("check", "passed"))
    meta = str(definition.get("meta", "PATTERN"))
    pattern_node = _literal_node(
        meta, capture_nodes, tree_nodes, {"string", "concatenated_string"}
    )
    contents = "" if pattern_node is None else _string_literal_contents(_text(pattern_node))
    remainder = contents[1:] if contents.startswith("^") else ""
    literal = bool(remainder) and not re.search(r"[\\.^$*+?{}\[\]|()]", remainder)
    return Guard(
        name,
        PASSED if literal else FAILED,
        "" if literal else "the regex must be an anchored plain-text prefix",
    )

@register("float_literal_comparison")
def _check_float_literal_comparison(ctx: GuardContext) -> Guard:
    name = ctx.guard_name()
    definition = ctx.definition
    node = ctx.node
    captures = ctx.captures
    capture_nodes = ctx.capture_nodes
    tree_nodes = ctx.tree_nodes
    context = ctx.context
    detail = str(definition.get("detail", ""))
    check = str(definition.get("check", "passed"))
    float_types = {
        "python": {"float"},
        "cpp": {"number_literal"},
        "javascript": {"number"},
    }.get(str(definition.get("language", "")), set())
    found = False
    for meta in ("LEFT", "RIGHT"):
        captured = capture_nodes.get(meta)
        syntax_node = _node_at_span(tree_nodes, captured) if captured is not None else None
        if syntax_node is not None and syntax_node.type in float_types:
            literal = _text(syntax_node)
            if "." in literal or "e" in literal.lower():
                found = True
                break
    return Guard(
        name,
        PASSED if found else FAILED,
        "" if found else "comparison has no floating-point literal operand",
    )

@register("pure_literal_arithmetic")
def _check_pure_literal_arithmetic(ctx: GuardContext) -> Guard:
    name = ctx.guard_name()
    definition = ctx.definition
    node = ctx.node
    captures = ctx.captures
    capture_nodes = ctx.capture_nodes
    tree_nodes = ctx.tree_nodes
    context = ctx.context
    detail = str(definition.get("detail", ""))
    check = str(definition.get("check", "passed"))
    literal_types = {
        "python": {"integer", "float"},
        "cpp": {"number_literal"},
        "javascript": {"number"},
    }.get(str(definition.get("language", "")), set())
    left = capture_nodes.get(str(definition.get("left", "LEFT")))
    right = capture_nodes.get(str(definition.get("right", "RIGHT")))
    left_node = _node_at_span(tree_nodes, left) if left is not None else None
    right_node = _node_at_span(tree_nodes, right) if right is not None else None
    expression_types = {
        "python": {"binary_operator"},
        "cpp": {"binary_expression"},
        "javascript": {"binary_expression"},
    }.get(str(definition.get("language", "")), set())
    safe = (
        node.type == "expression_statement"
        and len(node.named_children) == 1
        and node.named_children[0].type in expression_types
        and left_node is not None
        and right_node is not None
        and left_node.type in literal_types
        and right_node.type in literal_types
    )
    return Guard(
        name,
        PASSED if safe else FAILED,
        "" if safe else "only discarded arithmetic over numeric literals is proven side-effect-free",
    )

@register("discarded_literal_transform")
def _check_discarded_literal_transform(ctx: GuardContext) -> Guard:
    name = ctx.guard_name()
    definition = ctx.definition
    node = ctx.node
    captures = ctx.captures
    capture_nodes = ctx.capture_nodes
    tree_nodes = ctx.tree_nodes
    context = ctx.context
    detail = str(definition.get("detail", ""))
    check = str(definition.get("check", "passed"))
    meta = str(definition.get("meta", "STRING"))
    captured = capture_nodes.get(meta)
    syntax_node = _node_at_span(tree_nodes, captured) if captured is not None else None
    literal_types = {
        "python": {"string"},
        "javascript": {"string"},
    }.get(str(definition.get("language", "")), set())
    discarded = (
        node.type == "expression_statement"
        and len(node.named_children) == 1
        and syntax_node is not None
        and syntax_node.type in literal_types
    )
    return Guard(
        name,
        PASSED if discarded else FAILED,
        "" if discarded else "only a discarded transformation of a string literal is proven side-effect-free",
    )

@register("discarded_literal_collection")
def _check_discarded_literal_collection(ctx: GuardContext) -> Guard:
    name = ctx.guard_name()
    definition = ctx.definition
    node = ctx.node
    captures = ctx.captures
    capture_nodes = ctx.capture_nodes
    tree_nodes = ctx.tree_nodes
    context = ctx.context
    detail = str(definition.get("detail", ""))
    check = str(definition.get("check", "passed"))
    allowed_types = {"integer", "float", "number", "string", "true", "false", "none"}
    collection_types = {
        "python": {"list"},
        "javascript": {"array"},
    }.get(str(definition.get("language", "")), set())
    collection = (
        node.named_children[0]
        if node.type == "expression_statement"
        and len(node.named_children) == 1
        and node.named_children[0].type in collection_types
        else None
    )
    discarded = (
        collection is not None
        and collection.type in collection_types
        and all(child.type in allowed_types for child in collection.named_children)
    )
    return Guard(
        name,
        PASSED if discarded else FAILED,
        "" if discarded else "only a discarded collection of side-effect-free literals is matched",
    )

@register("empty_container_condition")
def _check_empty_container_condition(ctx: GuardContext) -> Guard:
    name = ctx.guard_name()
    definition = ctx.definition
    node = ctx.node
    captures = ctx.captures
    capture_nodes = ctx.capture_nodes
    tree_nodes = ctx.tree_nodes
    context = ctx.context
    detail = str(definition.get("detail", ""))
    check = str(definition.get("check", "passed"))
    condition = _field(node, "condition")
    found = _is_empty_container_check(condition)
    if found is None:
        return Guard(name, FAILED, "condition is not a supported len() emptiness check")
    collection, operator = found
    context["collection"] = collection
    context["operator"] = operator
    context["rewrite_hint"] = (
        f"{'not' if operator in {'==', '<'} else ''} {collection}".strip()
    )
    return Guard(name, PASSED)
