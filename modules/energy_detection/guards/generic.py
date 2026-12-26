"""Reusable, language-independent guard implementations.

These guards are parameterised through the YAML definition and resolve
language-specific node types via ``GuardContext.concepts`` instead of
hard-coding one language's Tree-sitter node names. They are intended to be
composed with ``all_of``, ``any_of``, and ``not`` in ``rules.yaml``.
"""

from __future__ import annotations

import re
from typing import Any

from .base import FAILED, PASSED, UNRESOLVED, Guard, GuardContext, register
from .analysis import (
    _concept_types,
    _field,
    _is_mutated,
    _nearest_function,
    _nearest_loop,
    _node_at_span,
    _object_escapes,
    _scope_body,
    _text,
    _walk,
)


def _capture_syntax(ctx: GuardContext, meta: str) -> Any:
    captured = ctx.capture_nodes.get(meta)
    if captured is None:
        return None
    return _node_at_span(ctx.tree_nodes, captured)


def _capture_name(ctx: GuardContext, key: str, default: str = "") -> str:
    value = ctx.param(key)
    if value is None:
        return default
    if isinstance(value, str):
        return value
    return str(value)


@register("capture_has_concept")
def capture_has_concept(ctx: GuardContext) -> Guard:
    """Pass when the named capture's syntax node has the named concept."""
    name = ctx.guard_name()
    meta = str(ctx.param("meta", ctx.param("capture", "")))
    concept = str(ctx.param("concept", ""))
    if not meta or not concept:
        raise ValueError(f"Guard {name!r} needs 'meta' and 'concept' parameters")
    syntax_node = _capture_syntax(ctx, meta)
    allowed = _concept_types(ctx.concepts, concept)
    ok = syntax_node is not None and syntax_node.type in allowed
    return Guard(
        name,
        PASSED if ok else FAILED,
        str(ctx.param("detail", "")) if ok else f"capture {meta!r} is not a {concept}",
    )


@register("captures_have_concept")
def captures_have_concept(ctx: GuardContext) -> Guard:
    """Pass when every listed capture has its (possibly shared) concept."""
    name = ctx.guard_name()
    metas = [str(m) for m in (ctx.param("metas") or ())]
    concept = str(ctx.param("concept", ""))
    if not metas or not concept:
        raise ValueError(f"Guard {name!r} needs 'metas' and 'concept' parameters")
    allowed = _concept_types(ctx.concepts, concept)
    ok = True
    for meta in metas:
        syntax_node = _capture_syntax(ctx, meta)
        if syntax_node is None or syntax_node.type not in allowed:
            ok = False
            break
    return Guard(
        name,
        PASSED if ok else FAILED,
        str(ctx.param("detail", "")) if ok else f"not all captures are {concept}",
    )


@register("distinct_literal_captures")
def distinct_literal_captures(ctx: GuardContext) -> Guard:
    """Pass when captures are distinct literals of the same concept."""
    name = ctx.guard_name()
    metas = [str(m) for m in (ctx.param("metas") or ())]
    concept = str(ctx.param("concept", "simple_literal"))
    if len(metas) < 2:
        raise ValueError(f"Guard {name!r} needs at least two 'metas'")
    allowed = _concept_types(ctx.concepts, concept)
    texts: list[str] = []
    ok = True
    for meta in metas:
        syntax_node = _capture_syntax(ctx, meta)
        if syntax_node is None or syntax_node.type not in allowed:
            ok = False
            break
        texts.append(_text(syntax_node))
    if ok:
        ok = len(set(texts)) == len(texts)
    return Guard(
        name,
        PASSED if ok else FAILED,
        str(ctx.param("detail", "")) if ok else "captures are not distinct literals",
    )


@register("capture_numeric_at_least")
def capture_numeric_at_least(ctx: GuardContext) -> Guard:
    """Pass when a numeric capture's value is at least ``minimum``."""
    name = ctx.guard_name()
    meta = str(ctx.param("meta", ctx.param("capture", "")))
    minimum = ctx.param("minimum", ctx.param("minimum_size", 0))
    if not meta:
        raise ValueError(f"Guard {name!r} needs a 'meta' parameter")
    syntax_node = _capture_syntax(ctx, meta)
    value: int | None = None
    if syntax_node is not None:
        try:
            value = int(_text(syntax_node).replace("_", ""), 0)
        except ValueError:
            value = None
    ok = value is not None and value >= int(minimum)
    return Guard(
        name,
        PASSED if ok else FAILED,
        str(ctx.param("detail", "")) if ok else f"numeric capture is not at least {minimum}",
    )


@register("string_capture_matches")
def string_capture_matches(ctx: GuardContext) -> Guard:
    """Pass when a string capture's contents match ``pattern``."""
    name = ctx.guard_name()
    variable = _capture_name(ctx, "variable", "sql")
    pattern = str(ctx.param("pattern", ctx.param("value", "")))
    if not pattern:
        raise ValueError(f"Guard {name!r} needs a 'pattern' parameter")
    raw = ctx.captures.get(variable, "")
    # Strip quotes via the analysis helper when available.
    try:
        from .analysis import _string_literal_contents

        contents = _string_literal_contents(raw)
    except Exception:
        contents = raw
    flags = re.IGNORECASE if ctx.param("ignore_case", False) else 0
    ok = bool(re.search(pattern, contents, flags))
    return Guard(
        name,
        PASSED if ok else FAILED,
        str(ctx.param("detail", "")) if ok else "string capture does not match the required pattern",
    )


@register("discarded_expression")
def discarded_expression(ctx: GuardContext) -> Guard:
    """Pass when the node is an expression statement wrapping a safe expression."""
    name = ctx.guard_name()
    node = ctx.node
    concepts = ctx.concepts
    expr_stmt_types = _concept_types(concepts, "expression_statement")
    ok = node is not None and node.type in expr_stmt_types and len(node.named_children) == 1
    if ok:
        # Optionally require the inner expression to have a concept.
        inner_concept = ctx.param("inner_concept")
        if inner_concept:
            inner = node.named_children[0]
            allowed = _concept_types(concepts, str(inner_concept))
            ok = inner.type in allowed
    return Guard(
        name,
        PASSED if ok else FAILED,
        str(ctx.param("detail", "")) if ok else "node is not a discarded expression",
    )


@register("variable_mutated")
def variable_mutated(ctx: GuardContext) -> Guard:
    """Pass when ``variable`` is mutated in ``scope``."""
    name = ctx.guard_name()
    variable = _capture_name(ctx, "variable", "")
    if not variable:
        # Fall back to a capture value.
        var_key = str(ctx.param("capture", ""))
        variable = ctx.captures.get(var_key, "") if var_key else ""
    if not variable:
        raise ValueError(f"Guard {name!r} needs a 'variable' or 'capture' parameter")
    scope = str(ctx.param("scope", "node_body"))
    body = _scope_body(ctx.node, scope)
    mutation = str(ctx.param("mutation", "collection"))
    mutated = _is_mutated(body, variable, mutation=mutation)
    # variable_mutated passes when mutation IS found.
    return Guard(
        name,
        PASSED if mutated else FAILED,
        str(ctx.param("detail", "")) if mutated else f"{variable} is not mutated in {scope}",
    )


@register("variable_unchanged")
def variable_unchanged(ctx: GuardContext) -> Guard:
    """Pass when ``variable`` is NOT mutated in ``scope`` (unresolved when unknown)."""
    name = ctx.guard_name()
    variable = _capture_name(ctx, "variable", "")
    if not variable:
        var_key = str(ctx.param("capture", ""))
        variable = ctx.captures.get(var_key, "") if var_key else ""
    if not variable:
        raise ValueError(f"Guard {name!r} needs a 'variable' or 'capture' parameter")
    scope = str(ctx.param("scope", "node_body"))
    body = _scope_body(ctx.node, scope)
    mutation = str(ctx.param("mutation", "collection"))
    mutated = _is_mutated(body, variable, mutation=mutation)
    if mutated:
        return Guard(name, FAILED, f"{variable} is mutated in {scope}")
    # No direct mutation found: unresolved (conservative) unless strict.
    if ctx.param("strict", False):
        return Guard(name, PASSED, "")
    return Guard(name, UNRESOLVED, f"no direct mutation of {variable} found; aliases may still change it")


@register("value_escapes")
def value_escapes(ctx: GuardContext) -> Guard:
    """Pass when ``variable`` escapes ``scope``."""
    name = ctx.guard_name()
    variable = _capture_name(ctx, "variable", "")
    if not variable:
        var_key = str(ctx.param("capture", ""))
        variable = ctx.captures.get(var_key, "") if var_key else ""
    if not variable:
        raise ValueError(f"Guard {name!r} needs a 'variable' or 'capture' parameter")
    scope = str(ctx.param("scope", "node_body"))
    body = _scope_body(ctx.node, scope)
    # exclude the node itself when checking escape
    escapes = _object_escapes(body, variable, ctx.node)
    return Guard(
        name,
        PASSED if escapes else FAILED,
        str(ctx.param("detail", "")) if escapes else f"{variable} does not escape {scope}",
    )


@register("identifier_use_count")
def identifier_use_count(ctx: GuardContext) -> Guard:
    """Pass when identifier usage count satisfies min/max bounds."""
    name = ctx.guard_name()
    variable = _capture_name(ctx, "variable", "")
    if not variable:
        var_key = str(ctx.param("capture", ""))
        variable = ctx.captures.get(var_key, "") if var_key else ""
    if not variable:
        raise ValueError(f"Guard {name!r} needs a 'variable' or 'capture' parameter")
    scope = str(ctx.param("scope", "node_body"))
    body = _scope_body(ctx.node, scope)
    if body is None:
        body = ctx.node
    from .analysis import _identifier_uses

    count = _identifier_uses(body, variable)
    minimum = ctx.param("min", ctx.param("minimum", None))
    maximum = ctx.param("max", ctx.param("maximum", None))
    ok = True
    if minimum is not None and count < int(minimum):
        ok = False
    if maximum is not None and count > int(maximum):
        ok = False
    return Guard(
        name,
        PASSED if ok else FAILED,
        str(ctx.param("detail", "")) if ok else f"identifier {variable} used {count} times",
    )


@register("call_is_constructor")
def call_is_constructor(ctx: GuardContext) -> Guard:
    """Pass when the node/capture call is a constructor call."""
    name = ctx.guard_name()
    meta = str(ctx.param("meta", ctx.param("capture", "")))
    syntax_node = _capture_syntax(ctx, meta) if meta else ctx.node
    # Resolve the call node: if node itself is a call, use it.
    call_node = syntax_node if syntax_node is not None else ctx.node
    if call_node is None or call_node.type not in ctx.concepts.calls:
        # maybe the node is an expression statement wrapping a call
        if ctx.node is not None and ctx.node.type in _concept_types(ctx.concepts, "expression_statement"):
            if ctx.node.named_children:
                call_node = ctx.node.named_children[0]
    function_name = ""
    if call_node is not None:
        func = _field(call_node, "function") or _field(call_node, "name")
        if func is not None:
            function_name = _text(func)
    constructors = ctx.param("constructors", []) or []
    allow_capitalized = bool(ctx.param("allow_capitalized", True))
    excluded = ctx.param("excluded", []) or []
    from .analysis import _is_constructor_name

    ok = _is_constructor_name(function_name, constructors, allow_capitalized, excluded)
    return Guard(
        name,
        PASSED if ok else FAILED,
        str(ctx.param("detail", "")) if ok else f"{function_name} is not a constructor",
    )


@register("call_arguments_invariant")
def call_arguments_invariant(ctx: GuardContext) -> Guard:
    """Pass when a call's arguments are invariant w.r.t. an enclosing loop."""
    name = ctx.guard_name()
    meta = str(ctx.param("meta", ctx.param("capture", "")))
    syntax_node = _capture_syntax(ctx, meta) if meta else ctx.node
    call_node = syntax_node if syntax_node is not None else ctx.node
    loop = None
    scope = str(ctx.param("loop", "nearest"))
    if scope == "nearest":
        loop = _nearest_loop(call_node) if call_node is not None else _nearest_loop(ctx.node)
    elif scope == "node":
        loop = ctx.node if (ctx.node is not None and ctx.node.type in ctx.concepts.loops) else _nearest_loop(ctx.node)
    from .analysis import _call_arguments_invariant

    ok = _call_arguments_invariant(call_node, loop) if call_node is not None else False
    return Guard(
        name,
        PASSED if ok else FAILED,
        str(ctx.param("detail", "")) if ok else "call arguments depend on loop-variant values",
    )


@register("loop_exit")
def loop_exit(ctx: GuardContext) -> Guard:
    """Pass when the loop body contains (or lacks) an early exit."""
    name = ctx.guard_name()
    node = ctx.node
    body = _field(node, "body")
    if body is None:
        body = _scope_body(node, "node_body")
    exits = set(ctx.param("exits", ["break_statement", "continue_statement", "return_statement", "throw_statement"]))
    if isinstance(exits, (list, tuple)):
        exits = set(exits)
    has_exit = body is not None and any(
        cand.type in exits for cand in _walk(body)
    )
    # Default: pass when there IS an exit. Invert with require_absent.
    if ctx.param("require_absent", False):
        ok = not has_exit
    else:
        ok = has_exit
    return Guard(
        name,
        PASSED if ok else FAILED,
        str(ctx.param("detail", "")) if ok else ("loop exit present" if ctx.param("require_absent", False) else "loop has no early exit"),
    )


@register("preceding_assignment")
def preceding_assignment(ctx: GuardContext) -> Guard:
    """Pass when a preceding sibling assigns ``variable`` (optionally as a list)."""
    name = ctx.guard_name()
    variable = _capture_name(ctx, "variable", "")
    if not variable:
        var_key = str(ctx.param("capture", ""))
        variable = ctx.captures.get(var_key, "") if var_key else ""
    if not variable:
        raise ValueError(f"Guard {name!r} needs a 'variable' or 'capture' parameter")
    from .analysis import _single_assignment_name, _previous_sibling

    assignment = _single_assignment_name(_previous_sibling(ctx.node))
    # Preserve context propagation from the specialized guard: record the
    # assigned value whenever the variable matches, even when a value-concept
    # check later fails.
    if assignment is not None and assignment[0] == variable:
        ctx.context["previous_assignment_value"] = _text(assignment[1])
    found = assignment is not None and assignment[0] == variable
    # Optional: require the assigned value to be a list/container.
    value_concepts = ctx.param("value_concept")
    if found and value_concepts:
        allowed = _concept_types(ctx.concepts, str(value_concepts))
        if assignment[1].type not in allowed:
            found = False
    miss_detail = ctx.param("miss_detail", ctx.param("failure_detail"))
    if miss_detail is None:
        miss_detail = f"no preceding assignment to {variable}"
    return Guard(
        name,
        PASSED if found else (UNRESOLVED if ctx.param("unresolved_on_miss", False) else FAILED),
        str(ctx.param("detail", "")) if found else str(miss_detail),
    )


@register("node_type_in_concept")
def node_type_in_concept(ctx: GuardContext) -> Guard:
    """Pass when ctx.node's type belongs to the named concept."""
    name = ctx.guard_name()
    concept = str(ctx.param("concept", ""))
    if not concept:
        raise ValueError(f"Guard {name!r} needs a 'concept' parameter")
    allowed = _concept_types(ctx.concepts, concept)
    ok = ctx.node is not None and ctx.node.type in allowed
    return Guard(
        name,
        PASSED if ok else FAILED,
        str(ctx.param("detail", "")) if ok else f"node is not a {concept}",
    )


@register("predicate_cost_at_most")
def predicate_cost_at_most(ctx: GuardContext) -> Guard:
    """Pass when a node's predicate cost is <= threshold."""
    name = ctx.guard_name()
    from .analysis import _predicate_cost

    threshold = int(ctx.param("threshold", ctx.param("max", 10)))
    cost = _predicate_cost(ctx.node)
    ok = cost <= threshold
    return Guard(
        name,
        PASSED if ok else FAILED,
        str(ctx.param("detail", "")) if ok else f"predicate cost {cost} exceeds {threshold}",
    )


@register("cheap_guard")
def cheap_guard(ctx: GuardContext) -> Guard:
    """Pass when the node is a cheap guard expression."""
    name = ctx.guard_name()
    from .analysis import _is_cheap_guard

    ok = _is_cheap_guard(ctx.node)
    return Guard(name, PASSED if ok else FAILED, str(ctx.param("detail", "")) if ok else "guard is not cheap")


@register("expensive_before_cheap")
def expensive_before_cheap(ctx: GuardContext) -> Guard:
    """Pass when left is expensive and right is cheap (poor ordering)."""
    name = ctx.guard_name()
    from .analysis import _expensive_before_cheap

    left_meta = str(ctx.param("left", "LEFT"))
    right_meta = str(ctx.param("right", "RIGHT"))
    left_node = _capture_syntax(ctx, left_meta)
    right_node = _capture_syntax(ctx, right_meta)
    ok = _expensive_before_cheap(left_node, right_node)
    return Guard(name, PASSED if ok else FAILED, str(ctx.param("detail", "")) if ok else "not an expensive-before-cheap ordering")


@register("inside_loop")
def inside_loop(ctx: GuardContext) -> Guard:
    """Pass when the node occurs inside a loop."""
    name = ctx.guard_name()
    node = ctx.node
    inside = node is not None and (
        node.type in ctx.concepts.loops or _nearest_loop(node) is not None
    )
    return Guard(
        name,
        PASSED if inside else FAILED,
        str(ctx.param("detail", "")) if inside else "collection insertion or removal is not inside a loop",
    )


@register("capture_equals")
def capture_equals(ctx: GuardContext) -> Guard:
    """Pass when a capture equals the required value."""
    name = ctx.guard_name()
    variable = str(ctx.param("variable", ""))
    expected = str(ctx.param("value", ""))
    actual = ctx.captures.get(variable)
    found = actual == expected
    return Guard(
        name,
        PASSED if found else FAILED,
        "" if found else f"{variable} does not equal the required value",
    )


@register("capture_values_differ")
def capture_values_differ(ctx: GuardContext) -> Guard:
    """Pass when two captures have different values."""
    name = ctx.guard_name()
    first = ctx.captures.get(str(ctx.param("first", "")))
    second = ctx.captures.get(str(ctx.param("second", "")))
    different = first is not None and second is not None and first != second
    return Guard(
        name,
        PASSED if different else FAILED,
        "" if different else "captured values are identical or missing",
    )
