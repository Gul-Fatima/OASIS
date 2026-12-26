"""Guard implementations for objects checks."""

from __future__ import annotations

import re

from .base import FAILED, PASSED, UNRESOLVED, Guard, GuardContext, register
from .analysis import (
    _field, _nearest_function, _positional_args, _siblings, _text, _walk,
)

@register("instance_state_not_accessed")
def _check_instance_state_not_accessed(ctx: GuardContext) -> Guard:
    name = ctx.guard_name()
    definition = ctx.definition
    node = ctx.node
    captures = ctx.captures
    capture_nodes = ctx.capture_nodes
    tree_nodes = ctx.tree_nodes
    context = ctx.context
    detail = str(definition.get("detail", ""))
    check = str(definition.get("check", "passed"))
    function_name = _field(node, "name")
    parameters = _field(node, "parameters")
    body = _field(node, "body")
    parameter_nodes = [] if parameters is None else list(parameters.named_children)
    ancestors: list[Any] = []
    parent = node.parent
    while parent is not None:
        ancestors.append(parent)
        parent = parent.parent
    in_class = any(candidate.type == "class_definition" for candidate in ancestors)
    has_decorator = any(candidate.type == "decorated_definition" for candidate in ancestors)
    first_parameter_is_self = (
        bool(parameter_nodes)
        and parameter_nodes[0].type == "identifier"
        and _text(parameter_nodes[0]) == "self"
    )
    uses_self = body is None or any(
        candidate.type == "identifier" and _text(candidate) == "self"
        for candidate in _walk(body)
    )
    independent = (
        node.type == "function_definition"
        and function_name is not None
        and in_class
        and not has_decorator
        and first_parameter_is_self
        and not uses_self
    )
    return Guard(
        name,
        PASSED if independent else FAILED,
        "" if independent else "method must be undecorated, declared in a class, accept self first, and not reference self in its body",
    )

@register("simple_data_container_class")
def _check_simple_data_container_class(ctx: GuardContext) -> Guard:
    name = ctx.guard_name()
    definition = ctx.definition
    node = ctx.node
    captures = ctx.captures
    capture_nodes = ctx.capture_nodes
    tree_nodes = ctx.tree_nodes
    context = ctx.context
    detail = str(definition.get("detail", ""))
    check = str(definition.get("check", "passed"))
    class_body = _field(node, "body")
    statements = [] if class_body is None else list(class_body.named_children)
    if statements and statements[0].type == "expression_statement" and statements[0].named_children:
        if statements[0].named_children[0].type == "string":
            statements = statements[1:]
    initializers = [
        statement
        for statement in statements
        if statement.type == "function_definition"
        and _text(_field(statement, "name")) == "__init__"
    ]
    initializer_body = _field(initializers[0], "body") if len(initializers) == 1 else None
    parameters = _field(initializers[0], "parameters") if len(initializers) == 1 else None
    parameter_names = set() if parameters is None else {
        _text(candidate)
        for candidate in parameters.named_children
        if candidate.type == "identifier"
    }
    assignments = [] if initializer_body is None else list(initializer_body.named_children)
    simple_fields: set[str] = set()
    for statement in assignments:
        expression = (
            statement.named_children[0]
            if statement.type == "expression_statement" and statement.named_children
            else None
        )
        left = _field(expression, "left")
        right = _field(expression, "right")
        object_node = _field(left, "object")
        attribute_node = _field(left, "attribute")
        if (
            expression is None
            or expression.type != "assignment"
            or left is None
            or left.type != "attribute"
            or object_node is None
            or _text(object_node) != "self"
            or attribute_node is None
            or right is None
            or right.type != "identifier"
            or _text(right) not in parameter_names
        ):
            simple_fields.clear()
            break
        simple_fields.add(_text(attribute_node))
    decorated = False
    parent = node.parent
    while parent is not None:
        decorated = decorated or parent.type == "decorated_definition"
        parent = parent.parent
    valid = (
        node.type == "class_definition"
        and len(node.named_children) == 2
        and len(statements) == 1
        and len(initializers) == 1
        and len(assignments) in range(2, 5)
        and len(simple_fields) == len(assignments)
        and not decorated
    )
    return Guard(
        name,
        PASSED if valid else FAILED,
        "" if valid else "class must contain only an undecorated initializer that assigns two to four simple fields from parameters",
    )

@register("class_has_no_instance_state")
def _check_class_has_no_instance_state(ctx: GuardContext) -> Guard:
    name = ctx.guard_name()
    definition = ctx.definition
    node = ctx.node
    captures = ctx.captures
    capture_nodes = ctx.capture_nodes
    tree_nodes = ctx.tree_nodes
    context = ctx.context
    detail = str(definition.get("detail", ""))
    check = str(definition.get("check", "passed"))
    class_body = _field(node, "body")
    statements = [] if class_body is None else list(class_body.named_children)
    stores_state = any(
        (candidate.type == "assignment")
        and (left := _field(candidate, "left")) is not None
        and left.type == "attribute"
        and _text(_field(left, "object")) == "self"
        for statement in statements
        for candidate in _walk(statement)
    )
    initializer = any(
        statement.type == "function_definition"
        and _text(_field(statement, "name")) == "__init__"
        for statement in statements
    )
    valid = node.type == "class_definition" and bool(statements) and not stores_state and not initializer
    return Guard(
        name,
        PASSED if valid else FAILED,
        "" if valid else "the class must hold no initializer and no instance attributes",
    )

@register("linear_sequence_recursion")
def _check_linear_sequence_recursion(ctx: GuardContext) -> Guard:
    name = ctx.guard_name()
    definition = ctx.definition
    node = ctx.node
    captures = ctx.captures
    capture_nodes = ctx.capture_nodes
    tree_nodes = ctx.tree_nodes
    context = ctx.context
    detail = str(definition.get("detail", ""))
    check = str(definition.get("check", "passed"))
    function = _nearest_function(node)
    function_name = _field(function, "name")
    parameters = _field(function, "parameters")
    body = _field(function, "body")
    collection = captures.get(str(definition.get("collection", "collection")), "")
    function_value = captures.get(str(definition.get("function", "function")), "")
    parameter_names = set() if parameters is None else {
        _text(candidate)
        for candidate in parameters.named_children
        if candidate.type == "identifier"
    }
    return_node = node.parent
    while return_node is not None and return_node is not function:
        if return_node.type == "return_statement":
            break
        return_node = return_node.parent
    preceding = (
        []
        if body is None or return_node is None or return_node is function
        else [
            sibling
            for sibling in _siblings(return_node)
            if sibling.start_byte < return_node.start_byte
        ]
    )
    has_empty_base_case = any(
        statement.type == "if_statement"
        and (condition := _field(statement, "condition")) is not None
        and condition.type == "not_operator"
        and condition.named_children
        and condition.named_children[0].type == "identifier"
        and _text(condition.named_children[0]) == collection
        and len(statement.named_children) > 1
        and any(
            candidate.type == "return_statement"
            for candidate in _walk(statement.named_children[1])
        )
        for statement in preceding
    )
    valid = (
        node.type == "call"
        and function is not None
        and function_name is not None
        and _text(function_name) == function_value
        and function_value == _text(_field(node, "function"))
        and collection in parameter_names
        and len(_positional_args(node)) == 1
        and has_empty_base_case
    )
    return Guard(
        name,
        PASSED if valid else FAILED,
        "" if valid else "recursive call must process a one-element sequence slice in its own function after an empty-input base case",
    )

@register("recursive_overlapping_subproblems")
def _check_recursive_overlapping_subproblems(ctx: GuardContext) -> Guard:
    name = ctx.guard_name()
    definition = ctx.definition
    node = ctx.node
    captures = ctx.captures
    capture_nodes = ctx.capture_nodes
    tree_nodes = ctx.tree_nodes
    context = ctx.context
    detail = str(definition.get("detail", ""))
    check = str(definition.get("check", "passed"))
    function = _nearest_function(node)
    function_name = _field(function, "name")
    parameters = _field(function, "parameters")
    parameter = captures.get(str(definition.get("parameter", "parameter")), "")
    function_value = captures.get(str(definition.get("function", "function")), "")
    parameter_names = set() if parameters is None else {
        _text(candidate)
        for candidate in parameters.named_children
        if candidate.type == "identifier"
    }
    valid = (
        node.type == "return_statement"
        and function_name is not None
        and _text(function_name) == function_value
        and parameter in parameter_names
    )
    return Guard(
        name,
        PASSED if valid else FAILED,
        "" if valid else "overlapping recursive calls must occur in the same function and use its parameter",
    )

@register("recursive_calls_in_same_function")
def _check_recursive_calls_in_same_function(ctx: GuardContext) -> Guard:
    name = ctx.guard_name()
    definition = ctx.definition
    node = ctx.node
    captures = ctx.captures
    capture_nodes = ctx.capture_nodes
    tree_nodes = ctx.tree_nodes
    context = ctx.context
    detail = str(definition.get("detail", ""))
    check = str(definition.get("check", "passed"))
    function = node if node.type == "function_definition" else _nearest_function(node)
    function_name = _field(function, "name") if function is not None else None
    parameters = _field(function, "parameters") if function is not None else None
    parameter = captures.get(str(definition.get("parameter", "parameter")), "")
    function_value = captures.get(str(definition.get("function", "function")), "")
    parameter_names = set() if parameters is None else {
        _text(candidate)
        for candidate in parameters.named_children
        if candidate.type == "identifier"
    }
    valid = (
        function_name is not None
        and _text(function_name) == function_value
        and parameter in parameter_names
    )
    return Guard(
        name,
        PASSED if valid else FAILED,
        "" if valid else "the calls must recurse into the same function with one of its parameters",
    )

@register("routine_validation_exception")
def _check_routine_validation_exception(ctx: GuardContext) -> Guard:
    name = ctx.guard_name()
    definition = ctx.definition
    node = ctx.node
    captures = ctx.captures
    capture_nodes = ctx.capture_nodes
    tree_nodes = ctx.tree_nodes
    context = ctx.context
    detail = str(definition.get("detail", ""))
    check = str(definition.get("check", "passed"))
    valid = False
    detail = "try/except shape is not a routine validation fallback"
    if node is not None and node.type == "try_statement":
        body = _field(node, "body")
        exception_text = captures.get("exception", "")
        cleaned = re.sub(r"\s+as\s+[A-Za-z_]\w*", "", exception_text.strip())
        tokens = re.findall(r"[A-Za-z_][A-Za-z0-9_]*", cleaned)
        allowed_exceptions = {"ValueError", "TypeError"}
        except_clause = next(
            (child for child in node.named_children if child.type == "except_clause"),
            None,
        )
        handler = None
        if except_clause is not None:
            handler = next(
                (child for child in except_clause.named_children if child.type == "block"),
                None,
            )
        if body is None or not any(candidate.type == "call" for candidate in _walk(body)):
            detail = "try body does not contain a call that can raise a validation error"
        elif not tokens or any(token not in allowed_exceptions for token in tokens):
            detail = "caught exceptions are not routine validation exceptions such as ValueError or TypeError"
        elif handler is None or not handler.named_children:
            detail = "except handler has no local fallback or control-flow action"
        elif any(candidate.type == "raise_statement" for candidate in _walk(handler)):
            detail = "except handler re-raises and does not provide a routine fallback"
        else:
            handled = any(
                candidate.type in {
                    "return_statement", "assignment", "augmented_assignment",
                    "pass_statement", "continue_statement", "break_statement",
                }
                for candidate in _walk(handler)
            )
            if handled:
                valid = True
                detail = ""
            else:
                detail = "except handler has no local fallback or control-flow action"
    return Guard(name, PASSED if valid else FAILED, detail)
