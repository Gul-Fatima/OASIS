"""Guard implementations for control checks."""

from __future__ import annotations

import ast

import re
from typing import Any

from .base import FAILED, PASSED, UNRESOLVED, Guard, GuardContext, register
from .analysis import (
    _alternative, _chain_returns, _collection_mutated, _comparison_parts, _field, _identifiers, _inside_async_function, _nearest_loop, _next_sibling, _previous_sibling, _same, _single_assignment_name, _text, _walk,
)

@register("index_only_subscript")
def _check_index_only_subscript(ctx: GuardContext) -> Guard:
    name = ctx.guard_name()
    definition = ctx.definition
    node = ctx.node
    captures = ctx.captures
    capture_nodes = ctx.capture_nodes
    tree_nodes = ctx.tree_nodes
    context = ctx.context
    detail = str(definition.get("detail", ""))
    check = str(definition.get("check", "passed"))
    return _index_usage_guard(
        node, captures.get("index", ""), captures.get("collection", "")
    )

@register("adjacent_loop_same_collection")
def _check_adjacent_loop_same_collection(ctx: GuardContext) -> Guard:
    name = ctx.guard_name()
    definition = ctx.definition
    node = ctx.node
    captures = ctx.captures
    capture_nodes = ctx.capture_nodes
    tree_nodes = ctx.tree_nodes
    context = ctx.context
    detail = str(definition.get("detail", ""))
    check = str(definition.get("check", "passed"))
    loop_types = {
        "for_statement", "for_range_loop", "for_in_statement",
        "enhanced_for_statement",
    }
    iterable = _field(node, "right")
    previous = _previous_sibling(node)
    previous_iterable = _field(previous, "right")
    adjacent_same_iterable = (
        node.type in loop_types
        and previous is not None
        and previous.type in loop_types
        and iterable is not None
        and previous_iterable is not None
        and iterable.type == "identifier"
        and previous_iterable.type == "identifier"
        and _text(iterable) == _text(previous_iterable)
        and _text(iterable) == captures.get(str(definition.get("variable", "iterable")), "")
    )
    if not adjacent_same_iterable:
        return Guard(
            name,
            FAILED,
            "the immediately preceding loop does not iterate the same identifier",
        )
    collection = _text(iterable)
    directly_mutated = any(
        _collection_mutated(_field(loop, "body"), collection)
        for loop in (previous, node)
    )
    return Guard(
        name,
        FAILED if directly_mutated else UNRESOLVED,
        "one of the adjacent loops directly mutates the shared collection"
        if directly_mutated
        else "no direct collection mutation was found; loop dependencies and aliases still require review",
    )

@register("nested_join_without_early_exit")
def _check_nested_join_without_early_exit(ctx: GuardContext) -> Guard:
    name = ctx.guard_name()
    definition = ctx.definition
    node = ctx.node
    captures = ctx.captures
    capture_nodes = ctx.capture_nodes
    tree_nodes = ctx.tree_nodes
    context = ctx.context
    detail = str(definition.get("detail", ""))
    check = str(definition.get("check", "passed"))
    loop_types = {
        "for_statement", "for_range_loop", "for_in_statement",
        "enhanced_for_statement",
    }
    body = _field(node, "body")
    inner_loops = [] if body is None else [
        candidate
        for candidate in _walk(body)
        if candidate is not body and candidate.type in loop_types
    ]
    has_early_exit = any(
        candidate.type in {"break_statement", "continue_statement"}
        for loop in inner_loops
        for candidate in _walk(_field(loop, "body"))
    )
    return Guard(
        name,
        PASSED if inner_loops and not has_early_exit else FAILED,
        "" if inner_loops and not has_early_exit else "nested matching loop is absent or exits before processing all matches",
    )

@register("repeated_type_check_in_loop")
def _check_repeated_type_check_in_loop(ctx: GuardContext) -> Guard:
    name = ctx.guard_name()
    definition = ctx.definition
    node = ctx.node
    captures = ctx.captures
    capture_nodes = ctx.capture_nodes
    tree_nodes = ctx.tree_nodes
    context = ctx.context
    detail = str(definition.get("detail", ""))
    check = str(definition.get("check", "passed"))
    object_name = captures.get(str(definition.get("object", "object")), "")
    previous = _previous_sibling(node)
    current_condition = _field(node, "condition")
    previous_condition = _field(previous, "condition")
    previous_body = _field(previous, "body") or _field(previous, "consequence")
    if previous_body is None and previous is not None and len(previous.named_children) > 1:
        previous_body = previous.named_children[1]
    same_adjacent_check = (
        _nearest_loop(node) is not None
        and previous is not None
        and previous.type == "if_statement"
        and current_condition is not None
        and previous_condition is not None
        and _text(current_condition) == _text(previous_condition)
        and _field(node, "alternative") is None
        and _field(previous, "alternative") is None
        and bool(object_name)
        and previous_body is not None
        and not _collection_mutated(previous_body, object_name)
    )
    return Guard(
        name,
        PASSED if same_adjacent_check else FAILED,
        "" if same_adjacent_check else "the immediately preceding loop-body branch does not repeat this type check",
    )

@register("inside_async_function")
def _check_inside_async_function(ctx: GuardContext) -> Guard:
    name = ctx.guard_name()
    definition = ctx.definition
    node = ctx.node
    captures = ctx.captures
    capture_nodes = ctx.capture_nodes
    tree_nodes = ctx.tree_nodes
    context = ctx.context
    detail = str(definition.get("detail", ""))
    check = str(definition.get("check", "passed"))
    asynchronous = _inside_async_function(node)
    return Guard(
        name,
        PASSED if asynchronous else FAILED,
        "" if asynchronous else "the blocking operation is not inside an async function",
    )

@register("after_terminator")
def _check_after_terminator(ctx: GuardContext) -> Guard:
    name = ctx.guard_name()
    definition = ctx.definition
    node = ctx.node
    captures = ctx.captures
    capture_nodes = ctx.capture_nodes
    tree_nodes = ctx.tree_nodes
    context = ctx.context
    detail = str(definition.get("detail", ""))
    check = str(definition.get("check", "passed"))
    statement_types = {
        "python": {"expression_statement", "if_statement", "for_statement", "while_statement", "return_statement", "raise_statement"},
        "cpp": {"declaration", "expression_statement", "if_statement", "for_statement", "while_statement", "return_statement", "throw_statement"},
        "javascript": {"lexical_declaration", "variable_declaration", "expression_statement", "if_statement", "for_statement", "while_statement", "return_statement", "throw_statement"},
    }.get(str(definition.get("language", "")), set())
    terminators = {
        "return_statement", "raise_statement", "throw_statement",
        "break_statement", "continue_statement",
    }
    parent = node.parent
    previous = _previous_sibling(node)
    sibling_nodes = [] if parent is None else list(parent.named_children)
    index = next(
        (i for i, sibling in enumerate(sibling_nodes) if _same(sibling, node)),
        None,
    )
    unreachable = (
        node.type in statement_types
        and parent is not None
        and parent.type in {"block", "compound_statement", "statement_block"}
        and index is not None
        and any(sibling.type in terminators for sibling in sibling_nodes[:index])
        and previous is not None
    )
    return Guard(
        name,
        PASSED if unreachable else FAILED,
        "" if unreachable else "no unconditional return, throw, break, or continue precedes this statement in the same block",
    )

@register("following_false")
def _check_following_false(ctx: GuardContext) -> Guard:
    name = ctx.guard_name()
    definition = ctx.definition
    node = ctx.node
    captures = ctx.captures
    capture_nodes = ctx.capture_nodes
    tree_nodes = ctx.tree_nodes
    context = ctx.context
    detail = str(definition.get("detail", ""))
    check = str(definition.get("check", "passed"))
    following = _next_sibling(node)
    is_false = (
        following is not None
        and following.type == "return_statement"
        and bool(following.named_children)
        and following.named_children[0].type == "false"
    )
    return Guard(
        name,
        PASSED if is_false else FAILED,
        "" if is_false else "loop is not followed by `return False`",
    )

@register("previous_if_disjoint_case")
def _check_previous_if_disjoint_case(ctx: GuardContext) -> Guard:
    name = ctx.guard_name()
    definition = ctx.definition
    node = ctx.node
    captures = ctx.captures
    capture_nodes = ctx.capture_nodes
    tree_nodes = ctx.tree_nodes
    context = ctx.context
    detail = str(definition.get("detail", ""))
    check = str(definition.get("check", "passed"))
    previous = _previous_sibling(node)
    current_condition = _field(node, "condition")
    previous_condition = _field(previous, "condition")
    current_parts = _comparison_parts(current_condition) if current_condition is not None else ([], [])
    previous_parts = _comparison_parts(previous_condition) if previous_condition is not None else ([], [])
    case_types = {"integer", "float", "string", "true", "false", "none"}
    distinct_cases = False
    if (
        previous is not None
        and previous.type == "if_statement"
        and _field(previous, "alternative") is None
        and current_parts[1] == ["=="]
        and previous_parts[1] == ["=="]
        and len(current_parts[0]) == 2
        and len(previous_parts[0]) == 2
    ):
        current_object, current_case = current_parts[0]
        previous_object, previous_case = previous_parts[0]
        if (
            _text(current_object) == captures.get("object")
            and _text(previous_object) == captures.get("object")
            and current_case.type in case_types
            and previous_case.type == current_case.type
        ):
            try:
                current_value = ast.literal_eval(_text(current_case))
                previous_value = ast.literal_eval(_text(previous_case))
            except (SyntaxError, ValueError):
                distinct_cases = False
            else:
                distinct_cases = type(current_value) is type(previous_value) and current_value != previous_value
    return Guard(
        name,
        PASSED if distinct_cases else FAILED,
        "" if distinct_cases else "the preceding sibling is not a disjoint equality case on the same identifier",
    )

@register("loop_condition_variables_updated")
def _check_loop_condition_variables_updated(ctx: GuardContext) -> Guard:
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
    body = _field(node, "body")
    names = _identifiers(condition)
    if not names:
        return Guard(name, FAILED, "the loop condition has no variable to advance")
    exits = any(
        candidate.type in {
            "break_statement", "return_statement", "raise_statement",
            "throw_statement",
        }
        for candidate in _walk(body)
    )
    updated = any(
        candidate.type in {"assignment", "augmented_assignment", "update_expression"}
        and (left := _field(candidate, "left") or _field(candidate, "argument")) is not None
        and _text(left) in names
        for candidate in _walk(body)
    )
    progressing = exits or updated
    return Guard(
        name,
        FAILED if progressing else PASSED,
        "the loop body advances a condition variable or exits"
        if progressing
        else "no condition variable is updated and the body has no exit",
    )

@register("pruning_guard_absent")
def _check_pruning_guard_absent(ctx: GuardContext) -> Guard:
    name = ctx.guard_name()
    definition = ctx.definition
    node = ctx.node
    captures = ctx.captures
    capture_nodes = ctx.capture_nodes
    tree_nodes = ctx.tree_nodes
    context = ctx.context
    detail = str(definition.get("detail", ""))
    check = str(definition.get("check", "passed"))
    body = _field(node, "body")
    pruned = any(
        candidate.type in {"continue_statement", "break_statement"}
        for candidate in _walk(body)
    )
    return Guard(
        name,
        FAILED if pruned else PASSED,
        "the outer loop already prunes work with continue or break" if pruned else "",
    )

@register("initialization_before_early_exit")
def _check_initialization_before_early_exit(ctx: GuardContext) -> Guard:
    name = ctx.guard_name()
    definition = ctx.definition
    node = ctx.node
    captures = ctx.captures
    capture_nodes = ctx.capture_nodes
    tree_nodes = ctx.tree_nodes
    context = ctx.context
    detail = str(definition.get("detail", ""))
    check = str(definition.get("check", "passed"))
    name = captures.get(str(definition.get("variable", "name")), "")
    body = _field(node, "body")
    statements = [] if body is None else list(body.named_children)
    assignment = _single_assignment_name(statements[0]) if statements else None
    conditional = statements[1] if len(statements) > 1 else None
    branch_body = _field(conditional, "consequence")
    exits = (
        branch_body is not None
        and any(
            candidate.type in {"return_statement", "raise_statement"}
            for candidate in _walk(branch_body)
        )
    )
    valid = (
        assignment is not None
        and assignment[0] == name
        and assignment[1].type in {"call", "call_expression"}
        and conditional is not None
        and conditional.type == "if_statement"
        and exits
        and name not in _identifiers(conditional)
    )
    return Guard(
        name,
        PASSED if valid else FAILED,
        "" if valid else "the value must be computed first and then skipped by an exit branch that never reads it",
    )

@register("if_chain_returns_without_else")
def _check_if_chain_returns_without_else(ctx: GuardContext) -> Guard:
    name = ctx.guard_name()
    definition = ctx.definition
    node = ctx.node
    captures = ctx.captures
    capture_nodes = ctx.capture_nodes
    tree_nodes = ctx.tree_nodes
    context = ctx.context
    detail = str(definition.get("detail", ""))
    check = str(definition.get("check", "passed"))
    alternative = _alternative(node)
    no_else = alternative is None or alternative.type == "elif_clause"
    valid = no_else and _chain_returns(node)
    return Guard(
        name,
        PASSED if valid else FAILED,
        "" if valid else "the chain needs a fallback branch, or some branch does not return",
    )

@register("lookup_raises_in_try_body")
def _check_lookup_raises_in_try_body(ctx: GuardContext) -> Guard:
    name = ctx.guard_name()
    definition = ctx.definition
    node = ctx.node
    captures = ctx.captures
    capture_nodes = ctx.capture_nodes
    tree_nodes = ctx.tree_nodes
    context = ctx.context
    detail = str(definition.get("detail", ""))
    check = str(definition.get("check", "passed"))
    body = _field(node, "body")
    found = body is not None and any(
        candidate.type in {"subscript", "subscript_expression"}
        for candidate in _walk(body)
    )
    return Guard(
        name,
        PASSED if found else FAILED,
        "" if found else "the try body does not perform an indexed lookup",
    )

@register("empty_input_check_follows_json_parse")
def _check_empty_input_check_follows_json_parse(ctx: GuardContext) -> Guard:
    name = ctx.guard_name()
    definition = ctx.definition
    node = ctx.node
    captures = ctx.captures
    capture_nodes = ctx.capture_nodes
    tree_nodes = ctx.tree_nodes
    context = ctx.context
    detail = str(definition.get("detail", ""))
    check = str(definition.get("check", "passed"))
    following = _next_sibling(node)
    input_value = captures.get(str(definition.get("variable", "input")), "")
    condition = _field(following, "condition")
    operand = (
        condition.named_children[0]
        if condition is not None
        and condition.type == "not_operator"
        and condition.named_children
        else None
    )
    found = (
        following is not None
        and following.type == "if_statement"
        and operand is not None
        and _text(operand) == input_value
    )
    return Guard(
        name,
        PASSED if found else FAILED,
        "" if found else "the immediately following statement is not an empty-input check for the parsed value",
    )

def _index_usage_guard(node: Any, index: str, collection: str) -> Guard:
    body = _field(node, "body")
    if body is None:
        return Guard("index_used_only_for_subscript", FAILED, "loop body is missing")
    for candidate in _walk(body):
        if candidate.type not in {"identifier", "field_identifier", "property_identifier"}:
            continue
        if _text(candidate) != index:
            continue
        parent = candidate.parent
        if parent is None:
            continue
        while parent is not None and parent != body:
            if parent.type == "subscript" and _same(_field(parent, "subscript"), candidate):
                if _text(_field(parent, "value")) == collection:
                    break
            if parent.type == "subscript_expression":
                normalized = re.sub(r"\s+", "", _text(parent))
                if normalized == f"{collection}[{index}]":
                    break
            parent = parent.parent
        else:
            detail = f"index also used in: {_text(candidate.parent)}"
            return Guard("index_used_only_for_subscript", FAILED, detail)
        if parent is not None:
            continue
    return Guard("index_used_only_for_subscript", PASSED)
