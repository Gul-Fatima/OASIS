"""Guard implementations for dataflow checks."""

from __future__ import annotations

import re
import ast

from .base import FAILED, PASSED, UNRESOLVED, Guard, GuardContext, register
from .analysis import (
    MUTATORS, _as_statement, _assigned_names, _call_function_name, _capture_syntax, _collection_contents_mutated, _collection_mutated, _comparison_parts, _concept_types, _data_identifiers, _enclosing_loop_count, _field, _identifier_uses, _identifiers, _literal_list_before, _literal_node, _loop_target_names, _maximal_chain_node, _module_root, _nearest_function, _nearest_loop, _next_sibling, _object_escapes, _object_mutated_in_loop, _positional_args, _preceding_list_binding, _previous_sibling, _same, _siblings, _simple_expression, _single_assignment_name, _text, _walk,
)

@register("collection_mutated")
def _check_collection_mutated(ctx: GuardContext) -> Guard:
    name = ctx.guard_name()
    definition = ctx.definition
    node = ctx.node
    captures = ctx.captures
    capture_nodes = ctx.capture_nodes
    tree_nodes = ctx.tree_nodes
    context = ctx.context
    detail = str(definition.get("detail", ""))
    check = str(definition.get("check", "passed"))
    variable = str(definition.get("variable", "collection"))
    collection = captures.get(variable, "")
    mutated = _collection_mutated(_field(node, "body"), collection)
    mutation_detail = (
        "mapping is mutated inside the loop"
        if name == "mapping_not_mutated"
        else "collection is mutated inside the loop"
    )
    return Guard(
        name,
        UNRESOLVED if mutated else PASSED,
        mutation_detail if mutated else detail,
    )

@register("loop_bound_invariant")
def _check_loop_bound_invariant(ctx: GuardContext) -> Guard:
    name = ctx.guard_name()
    definition = ctx.definition
    node = ctx.node
    captures = ctx.captures
    capture_nodes = ctx.capture_nodes
    tree_nodes = ctx.tree_nodes
    context = ctx.context
    detail = str(definition.get("detail", ""))
    check = str(definition.get("check", "passed"))
    variable = str(definition.get("variable", "collection"))
    collection = captures.get(variable, "")
    mutated = _collection_mutated(_field(node, "body"), collection)
    return Guard(
        name,
        FAILED if mutated else UNRESOLVED,
        "collection is directly mutated in the loop body"
        if mutated
        else "no direct mutation was found; aliases and calls may still change the collection",
    )


@register("inside_loop_unchanged_collection")
def _check_inside_loop_unchanged_collection(ctx: GuardContext) -> Guard:
    name = ctx.guard_name()
    definition = ctx.definition
    node = ctx.node
    captures = ctx.captures
    capture_nodes = ctx.capture_nodes
    tree_nodes = ctx.tree_nodes
    context = ctx.context
    detail = str(definition.get("detail", ""))
    check = str(definition.get("check", "passed"))
    variable = str(definition.get("variable", "collection"))
    collection = captures.get(variable, "")
    loop = _nearest_loop(node)
    if loop is None:
        return Guard(name, FAILED, "the expression is not inside a loop")
    mutated = _collection_mutated(_field(loop, "body"), collection)
    return Guard(
        name,
        FAILED if mutated else UNRESOLVED,
        "collection is directly mutated in the loop body"
        if mutated
        else "no direct mutation was found; aliases and calls may still change the collection",
    )

@register("literal_list_membership_collection")
def _check_literal_list_membership_collection(ctx: GuardContext) -> Guard:
    name = ctx.guard_name()
    definition = ctx.definition
    node = ctx.node
    captures = ctx.captures
    capture_nodes = ctx.capture_nodes
    tree_nodes = ctx.tree_nodes
    context = ctx.context
    detail = str(definition.get("detail", ""))
    check = str(definition.get("check", "passed"))
    variable = str(definition.get("variable", "collection"))
    collection = captures.get(variable, "")
    valid = bool(collection) and _literal_list_before(
        node,
        collection,
        minimum_size=int(definition.get("minimum_size", 0)),
    )
    return Guard(
        name,
        PASSED if valid else FAILED,
        "" if valid else "membership target is not a sufficiently large, unchanged literal list",
    )

@register("global_collection_mutated")
def _check_global_collection_mutated(ctx: GuardContext) -> Guard:
    name = ctx.guard_name()
    definition = ctx.definition
    node = ctx.node
    captures = ctx.captures
    capture_nodes = ctx.capture_nodes
    tree_nodes = ctx.tree_nodes
    context = ctx.context
    detail = str(definition.get("detail", ""))
    check = str(definition.get("check", "passed"))
    global_name = captures.get(str(definition.get("variable", "global")), "")
    function = _nearest_function(node)
    mutated = bool(global_name) and function is not None and _collection_contents_mutated(
        _field(function, "body"), global_name
    )
    return Guard(
        name,
        PASSED if mutated else FAILED,
        "" if mutated else "the declared global is not directly mutated in its function",
    )

@register("mutable_default_is_mutated")
def _check_mutable_default_is_mutated(ctx: GuardContext) -> Guard:
    name = ctx.guard_name()
    definition = ctx.definition
    node = ctx.node
    captures = ctx.captures
    capture_nodes = ctx.capture_nodes
    tree_nodes = ctx.tree_nodes
    context = ctx.context
    detail = str(definition.get("detail", ""))
    check = str(definition.get("check", "passed"))
    parameter = captures.get(str(definition.get("variable", "parameter")), "")
    mutated = bool(parameter) and _collection_contents_mutated(
        _field(node, "body"), parameter
    )
    return Guard(
        name,
        PASSED if mutated else FAILED,
        "" if mutated else "the mutable default is not directly mutated in this function",
    )

@register("sum_loop_reduction")
def _check_sum_loop_reduction(ctx: GuardContext) -> Guard:
    name = ctx.guard_name()
    definition = ctx.definition
    node = ctx.node
    captures = ctx.captures
    capture_nodes = ctx.capture_nodes
    tree_nodes = ctx.tree_nodes
    context = ctx.context
    detail = str(definition.get("detail", ""))
    check = str(definition.get("check", "passed"))
    accumulator = captures.get(str(definition.get("accumulator", "accumulator")), "")
    item = captures.get(str(definition.get("item", "item")), "")
    body = _field(node, "body")
    statements = [] if body is None else list(body.named_children)
    expression = (
        statements[0].named_children[0]
        if len(statements) == 1
        and statements[0].type == "expression_statement"
        and statements[0].named_children
        else None
    )
    previous = _single_assignment_name(_previous_sibling(node))
    initial_value = None if previous is None else previous[1]
    initialized_to_zero = False
    if initial_value is not None and initial_value.type in {"integer", "float"}:
        try:
            initialized_to_zero = ast.literal_eval(_text(initial_value)) == 0
        except (SyntaxError, ValueError):
            initialized_to_zero = False
    valid = (
        node.type == "for_statement"
        and len(statements) == 1
        and expression is not None
        and expression.type == "augmented_assignment"
        and _text(_field(expression, "left")) == accumulator
        and _text(_field(expression, "right")) == item
        and previous is not None
        and previous[0] == accumulator
        and initialized_to_zero
    )
    return Guard(
        name,
        PASSED if valid else FAILED,
        "" if valid else "loop must add each item once into a zero-initialized accumulator and do no other work",
    )

@register("body_only_appends")
def _check_body_only_appends(ctx: GuardContext) -> Guard:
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
    if body is None or not body.named_children:
        return Guard(name, FAILED, "loop body is not an append-only body")
    accumulators: set[str] = set()
    expressions: list[str] = []
    for statement in body.named_children:
        if statement.type != "expression_statement" or not statement.named_children:
            return Guard(name, FAILED, "loop body is not an append-only body")
        call = statement.named_children[0]
        function = _field(call, "function") if call.type == "call" else None
        if (
            function is None
            or function.type != "attribute"
            or _text(_field(function, "attribute")) != "append"
        ):
            return Guard(name, FAILED, "loop body is not an append-only body")
        arguments = _positional_args(call)
        if len(arguments) != 1:
            return Guard(name, FAILED, "append must have one positional argument")
        accumulators.add(_text(_field(function, "object")))
        expressions.append(_text(arguments[0]))
    if len(accumulators) != 1:
        return Guard(name, FAILED, "append calls use different accumulators")
    context["append_accumulator"] = next(iter(accumulators))
    context["append_expression"] = expressions[0]
    return Guard(name, PASSED)

@register("immediately_overwritten_literal")
def _check_immediately_overwritten_literal(ctx: GuardContext) -> Guard:
    name = ctx.guard_name()
    definition = ctx.definition
    node = ctx.node
    captures = ctx.captures
    capture_nodes = ctx.capture_nodes
    tree_nodes = ctx.tree_nodes
    context = ctx.context
    detail = str(definition.get("detail", ""))
    check = str(definition.get("check", "passed"))
    current = _single_assignment_name(node)
    previous = _single_assignment_name(_previous_sibling(node))
    variable = captures.get(str(definition.get("variable", "name")), "")
    literal_types = _concept_types(ctx.concepts, "simple_literals")
    if current is None or previous is None or previous[0] != variable:
        return Guard(name, FAILED, "the immediately preceding statement does not assign the same local")
    previous_value = previous[1]
    current_assignment = node.named_children[0] if node.named_children else None
    current_value = _field(current_assignment, "right")
    reads_previous_value = current_value is not None and any(
        candidate.type == "identifier" and _text(candidate) == variable
        for candidate in _walk(current_value)
    )
    overwritten = previous_value.type in literal_types and not reads_previous_value
    return Guard(
        name,
        PASSED if overwritten else FAILED,
        "" if overwritten else "only an adjacent, side-effect-free literal assignment with no intervening read is proven overwritten",
    )

@register("initial_value_overwritten_after_gap")
def _check_initial_value_overwritten_after_gap(ctx: GuardContext) -> Guard:
    name = ctx.guard_name()
    definition = ctx.definition
    node = ctx.node
    captures = ctx.captures
    capture_nodes = ctx.capture_nodes
    tree_nodes = ctx.tree_nodes
    context = ctx.context
    detail = str(definition.get("detail", ""))
    check = str(definition.get("check", "passed"))
    current = _single_assignment_name(node)
    variable = captures.get(str(definition.get("variable", "name")), "")
    siblings = _siblings(node)
    index = next(
        (position for position, sibling in enumerate(siblings) if _same(sibling, node)),
        None,
    )
    following_assignment = None
    gap_has_read = False
    if index is not None:
        for offset, sibling in enumerate(siblings[index + 1 :], start=1):
            assignment = _single_assignment_name(sibling)
            if assignment is not None and assignment[0] == variable:
                following_assignment = assignment
                gap_has_read = offset < 2
                break
            if any(
                candidate.type == "identifier" and _text(candidate) == variable
                for candidate in _walk(sibling)
            ):
                gap_has_read = True
                break
    literal_types = _concept_types(ctx.concepts, "simple_literals")
    overwritten = (
        current is not None
        and current[0] == variable
        and following_assignment is not None
        and current[1].type in literal_types
        and index is not None
        and not gap_has_read
        and not any(
            candidate.type == "identifier" and _text(candidate) == variable
            for candidate in _walk(following_assignment[1])
        )
    )
    return Guard(
        name,
        PASSED if overwritten else FAILED,
        "" if overwritten else "only an unused literal initialization separated from its next overwrite by statements is matched",
    )

@register("single_use_transformed_temporary")
def _check_single_use_transformed_temporary(ctx: GuardContext) -> Guard:
    name = ctx.guard_name()
    definition = ctx.definition
    node = ctx.node
    captures = ctx.captures
    capture_nodes = ctx.capture_nodes
    tree_nodes = ctx.tree_nodes
    context = ctx.context
    detail = str(definition.get("detail", ""))
    check = str(definition.get("check", "passed"))
    variable = str(definition.get("variable", "name"))
    name_value = captures.get(variable, "")
    previous = _single_assignment_name(_previous_sibling(node))
    transformed_types = set()
    for concept_name in ("arithmetic_expressions", "calls", "subscripts", "members"):
        transformed_types |= _concept_types(ctx.concepts, concept_name)
    valid = (
        node.type == "return_statement"
        and previous is not None
        and previous[0] == name_value
        and previous[1].type in transformed_types
        and not any(
            candidate.type == "identifier" and _text(candidate) == name_value
            for candidate in _walk(previous[1])
        )
    )
    return Guard(
        name,
        PASSED if valid else FAILED,
        "" if valid else "return must immediately follow a non-pass-through assignment to the same local",
    )

@register("unused_local_assignment")
def _check_unused_local_assignment(ctx: GuardContext) -> Guard:
    name = ctx.guard_name()
    definition = ctx.definition
    node = ctx.node
    captures = ctx.captures
    capture_nodes = ctx.capture_nodes
    tree_nodes = ctx.tree_nodes
    context = ctx.context
    detail = str(definition.get("detail", ""))
    check = str(definition.get("check", "passed"))
    statement = _as_statement(node)
    assignment = _single_assignment_name(statement)
    name = captures.get(str(definition.get("variable", "name")), "")
    function = _nearest_function(node)
    body = _field(function, "body") if function is not None else None
    effectful = {"call", "call_expression", "await", "yield", "assignment_expression"}
    side_effect_free = assignment is not None and not any(
        candidate.type in effectful for candidate in _walk(assignment[1])
    )
    unused = side_effect_free and body is not None and _identifier_uses(body, name) == 1
    return Guard(
        name,
        PASSED if unused else FAILED,
        "" if unused else "the local is read again, has no enclosing function, or its value has side effects",
    )

@register("copy_chain_single_use")
def _check_copy_chain_single_use(ctx: GuardContext) -> Guard:
    name = ctx.guard_name()
    definition = ctx.definition
    node = ctx.node
    captures = ctx.captures
    capture_nodes = ctx.capture_nodes
    tree_nodes = ctx.tree_nodes
    context = ctx.context
    detail = str(definition.get("detail", ""))
    check = str(definition.get("check", "passed"))
    first = captures.get(str(definition.get("first", "first")), "")
    second = captures.get(str(definition.get("second", "second")), "")
    third = captures.get(str(definition.get("third", "third")), "")
    body = _field(node, "body")
    statements = [] if body is None else list(body.named_children)
    assignments = [_single_assignment_name(statement) for statement in statements[:2]]
    valid = (
        len(assignments) == 2
        and assignments[0] is not None
        and assignments[1] is not None
        and assignments[0][0] == first
        and assignments[1][0] == third
        and _text(assignments[0][1]) == second
        and _text(assignments[1][1]) == first
        and _simple_expression(assignments[0][1])
        and len({first, second, third}) == 3
        and _identifier_uses(body, first) == 2
    )
    return Guard(
        name,
        PASSED if valid else FAILED,
        "" if valid else "only an adjacent copy whose intermediate local is used once is proven redundant",
    )

@register("pass_through_return")
def _check_pass_through_return(ctx: GuardContext) -> Guard:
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
    if node.type == "function_definition":
        body = _field(node, "body")
        statements = [] if body is None else list(body.named_children)
        previous = _single_assignment_name(statements[-2]) if len(statements) > 1 else None
        returns_name = (
            len(statements) > 1
            and statements[-1].type == "return_statement"
            and bool(statements[-1].named_children)
            and _text(statements[-1].named_children[0]).split()[-1] == name
        )
        function = node
    else:
        previous = _single_assignment_name(_previous_sibling(_as_statement(node)))
        returns_name = node.type == "return_statement"
        function = _nearest_function(node)
        body = _field(function, "body") if function is not None else None
    valid = (
        returns_name
        and previous is not None
        and previous[0] == name
        and _simple_expression(previous[1])
        and body is not None
        and _identifier_uses(body, name) == 2
    )
    return Guard(
        name,
        PASSED if valid else FAILED,
        "" if valid else "the value must be assigned to a local that is returned once without transformation",
    )

@register("clear_immediately_overwritten")
def _check_clear_immediately_overwritten(ctx: GuardContext) -> Guard:
    name = ctx.guard_name()
    definition = ctx.definition
    node = ctx.node
    captures = ctx.captures
    capture_nodes = ctx.capture_nodes
    tree_nodes = ctx.tree_nodes
    context = ctx.context
    detail = str(definition.get("detail", ""))
    check = str(definition.get("check", "passed"))
    buffer = captures.get(str(definition.get("variable", "buffer")), "")
    following = _single_assignment_name(_next_sibling(_as_statement(node)))
    valid = following is not None and following[0] == buffer and bool(buffer)
    return Guard(
        name,
        PASSED if valid else FAILED,
        "" if valid else "the next statement does not overwrite the cleared buffer",
    )

@register("loop_invariant_allocation")
def _check_loop_invariant_allocation(ctx: GuardContext) -> Guard:
    name = ctx.guard_name()
    definition = ctx.definition
    node = ctx.node
    captures = ctx.captures
    capture_nodes = ctx.capture_nodes
    tree_nodes = ctx.tree_nodes
    context = ctx.context
    detail = str(definition.get("detail", ""))
    check = str(definition.get("check", "passed"))
    loop = _nearest_loop(node)
    target_node = _capture_syntax(
        str(definition.get("target_meta", "TARGET")), capture_nodes, tree_nodes
    )
    function_node = _capture_syntax(
        str(definition.get("function_meta", "FUNC")), capture_nodes, tree_nodes
    )
    right = _field(node, "right") if node is not None else None
    valid = False
    detail = "allocation is not a loop-invariant constructor call for a local object"
    if (
        loop is not None
        and target_node is not None
        and target_node.type == "identifier"
        and function_node is not None
        and right is not None
        and right.type == "call"
    ):
        function_name = _text(function_node)
        final_name = function_name.split(".")[-1]
        allocator = (
            final_name not in {"bytearray"}
            and (
                final_name in {"list", "dict", "set", "tuple", "object"}
                or (bool(final_name) and final_name[0].isupper())
            )
        )
        body = _field(loop, "body")
        target_name = _text(target_node)
        variant_names = _loop_target_names(loop) | _assigned_names(body)
        arguments = _field(right, "arguments")
        invariant_arguments = True
        if arguments is not None:
            if any(
                candidate.type in {"call", "await", "yield"}
                for candidate in _walk(arguments)
            ):
                invariant_arguments = False
            elif _data_identifiers(arguments) & variant_names:
                invariant_arguments = False
        valid = (
            allocator
            and invariant_arguments
            and body is not None
            and not _object_mutated_in_loop(body, target_name, node)
            and not _object_escapes(body, target_name, node)
            and _identifier_uses(body, target_name) >= 2
        )
        if not allocator:
            detail = "callee is not a recognized constructor or collection allocator"
        elif not invariant_arguments:
            detail = "allocation arguments depend on loop-variant values or calls"
        elif _object_mutated_in_loop(body, target_name, node):
            detail = "allocated object is mutated inside the loop"
        elif _object_escapes(body, target_name, node):
            detail = "allocated object may escape the current iteration"
        elif _identifier_uses(body, target_name) < 2:
            detail = "allocated object is not used after creation"
        else:
            detail = ""
    return Guard(name, PASSED if valid else FAILED, detail)

@register("linear_membership_in_loop")
def _check_linear_membership_in_loop(ctx: GuardContext) -> Guard:
    name = ctx.guard_name()
    definition = ctx.definition
    node = ctx.node
    captures = ctx.captures
    capture_nodes = ctx.capture_nodes
    tree_nodes = ctx.tree_nodes
    context = ctx.context
    detail = str(definition.get("detail", ""))
    check = str(definition.get("check", "passed"))
    item_node = _capture_syntax(
        str(definition.get("item_meta", "ITEM")), capture_nodes, tree_nodes
    )
    collection_node = _capture_syntax(
        str(definition.get("collection_meta", "COLLECTION")), capture_nodes, tree_nodes
    )
    loop = _nearest_loop(node)
    valid = False
    detail = "membership target is not an inferred, unchanged literal list inside one loop"
    if (
        item_node is not None
        and collection_node is not None
        and collection_node.type == "identifier"
        and loop is not None
        and _enclosing_loop_count(node) == 1
    ):
        collection = _text(collection_node)
        if not (item_node.type == "identifier" and _text(item_node) == collection):
            minimum = int(definition.get("minimum_size", 4))
            if _preceding_list_binding(node, collection, minimum):
                if not _collection_mutated(_field(loop, "body"), collection):
                    valid = True
                    detail = ""
                else:
                    detail = "collection is directly mutated in the loop body"
            else:
                detail = "no sufficiently large, unchanged literal-list binding was found before the loop"
    elif loop is not None and _enclosing_loop_count(node) > 1:
        detail = "nested loops are handled by the more specific nested membership rule"
    return Guard(name, PASSED if valid else FAILED, detail)

@register("repeated_stable_attribute_chain")
def _check_repeated_stable_attribute_chain(ctx: GuardContext) -> Guard:
    name = ctx.guard_name()
    definition = ctx.definition
    node = ctx.node
    captures = ctx.captures
    capture_nodes = ctx.capture_nodes
    tree_nodes = ctx.tree_nodes
    context = ctx.context
    detail = str(definition.get("detail", ""))
    check = str(definition.get("check", "passed"))
    chain_text = _text(node) if node is not None else ""
    valid = False
    detail = "chain is not a repeated, maximal, stable attribute chain in a loop or function"
    if (
        node is not None
        and _maximal_chain_node(node)
        and re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*(?:\.[A-Za-z_][A-Za-z0-9_]*)+", chain_text)
    ):
        parent = node.parent
        assignment_target = (
            parent is not None
            and parent.type in {"assignment", "augmented_assignment"}
            and _same(_field(parent, "left"), node)
        )
        loop = _nearest_loop(node)
        function = _nearest_function(node)
        if loop is not None:
            scope = _field(loop, "body")
        elif function is not None:
            scope = _field(function, "body")
        else:
            scope = _module_root(node)
        if scope is not None and not assignment_target:
            occurrences = [
                candidate
                for candidate in _walk(scope)
                if candidate.type == "attribute"
                and _maximal_chain_node(candidate)
                and _text(candidate) == chain_text
            ]
            earliest = min((candidate.start_byte for candidate in occurrences), default=None)
            if len(occurrences) >= 2 and earliest == node.start_byte:
                parts = chain_text.split(".")
                root = parts[0]
                prefixes = {
                    ".".join(parts[:index]) for index in range(1, len(parts) + 1)
                }
                mutated = False
                for candidate in _walk(scope):
                    if candidate.type in {"assignment", "augmented_assignment"}:
                        left = _field(candidate, "left")
                        if left is not None:
                            left_text = _text(left)
                            if (
                                left_text == root
                                or left_text in prefixes
                                or left_text.startswith(f"{root}.")
                                or left_text.startswith(f"{root}[")
                            ):
                                mutated = True
                                break
                    if candidate.type == "delete_statement" and root in _identifiers(candidate):
                        mutated = True
                        break
                    if candidate.type in {"call", "call_expression"}:
                        function_name = _call_function_name(candidate)
                        method_name = function_name.split(".")[-1]
                        if (
                            function_name.startswith(f"{root}.")
                            and (method_name in MUTATORS or method_name in {"setattr"})
                        ):
                            mutated = True
                            break
                        if function_name == "setattr":
                            arguments = _field(candidate, "arguments")
                            if arguments is not None and arguments.named_children:
                                if _text(arguments.named_children[0]).strip() == root:
                                    mutated = True
                                    break
                if not mutated:
                    valid = True
                    detail = ""
                else:
                    detail = "the chain or one of its prefixes is mutated in the enclosing scope"
            elif len(occurrences) < 2:
                detail = "the chain is not accessed at least twice in the same loop or function"
            else:
                detail = "another occurrence of the same chain is reported first"
    return Guard(name, PASSED if valid else FAILED, detail)

@register("duplicate_string_assignment")
def _check_duplicate_string_assignment(ctx: GuardContext) -> Guard:
    name = ctx.guard_name()
    definition = ctx.definition
    node = ctx.node
    captures = ctx.captures
    capture_nodes = ctx.capture_nodes
    tree_nodes = ctx.tree_nodes
    context = ctx.context
    detail = str(definition.get("detail", ""))
    check = str(definition.get("check", "passed"))
    string_types = {"string", "concatenated_string", "string_literal", "template_string"}
    value = _literal_node(
        str(definition.get("value", "VALUE")), capture_nodes, tree_nodes, string_types
    )
    first = captures.get(str(definition.get("first", "first")), "")
    second = captures.get(str(definition.get("second", "second")), "")
    valid = value is not None and bool(first) and bool(second) and first != second
    return Guard(
        name,
        PASSED if valid else FAILED,
        "" if valid else "both locals must receive the same string literal under different names",
    )

@register("duplicate_call_results")
def _check_duplicate_call_results(ctx: GuardContext) -> Guard:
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
    statements = [] if body is None else list(body.named_children)
    assignments = [_single_assignment_name(statement) for statement in statements[:2]]
    valid = (
        len(assignments) == 2
        and assignments[0] is not None
        and assignments[1] is not None
        and assignments[0][0] != assignments[1][0]
        and assignments[0][1].type in {"call", "call_expression"}
        and assignments[1][1].type in {"call", "call_expression"}
        and _text(assignments[0][1]) == _text(assignments[1][1])
    )
    return Guard(
        name,
        PASSED if valid else FAILED,
        "" if valid else "both locals must receive the same call expression",
    )

@register("cache_never_evicted")
def _check_cache_never_evicted(ctx: GuardContext) -> Guard:
    name = ctx.guard_name()
    definition = ctx.definition
    node = ctx.node
    captures = ctx.captures
    capture_nodes = ctx.capture_nodes
    tree_nodes = ctx.tree_nodes
    context = ctx.context
    detail = str(definition.get("detail", ""))
    check = str(definition.get("check", "passed"))
    cache = captures.get(str(definition.get("variable", "cache")), "")
    body = _field(node, "body")
    evicted = body is None or any(
        (candidate.type == "delete_statement")
        or (
            candidate.type in {"call", "call_expression", "method_invocation"}
            and re.search(r"\.\s*(?:pop|popitem|clear)\s*\(", _text(candidate))
        )
        for candidate in _walk(body)
    )
    valid = bool(cache) and not evicted
    return Guard(
        name,
        PASSED if valid else FAILED,
        "" if valid else "the loop only grows the cache without evicting or clearing entries",
    )

@register("global_reference_in_loop")
def _check_global_reference_in_loop(ctx: GuardContext) -> Guard:
    name = ctx.guard_name()
    definition = ctx.definition
    node = ctx.node
    captures = ctx.captures
    capture_nodes = ctx.capture_nodes
    tree_nodes = ctx.tree_nodes
    context = ctx.context
    detail = str(definition.get("detail", ""))
    check = str(definition.get("check", "passed"))
    variable_key = str(definition.get("variable", "name"))
    name = captures.get(variable_key, "")
    module = _module_root(node)
    function = _nearest_function(node)
    module_assigned = module is not None and any(
        (assignment := _single_assignment_name(statement)) is not None
        and assignment[0] == name
        for statement in module.named_children
    )
    local = function is not None and any(
        candidate.type in {"assignment", "augmented_assignment", "update_expression"}
        and (left := _field(candidate, "left") or _field(candidate, "argument")) is not None
        and _text(left) == name
        for candidate in _walk(_field(function, "body"))
    )
    valid = bool(name) and module_assigned and not local
    return Guard(
        name,
        PASSED if valid else FAILED,
        "" if valid else "the name must be assigned at module level and not rebound in the function",
    )

@register("expensive_work_before_none_check")
def _check_expensive_work_before_none_check(ctx: GuardContext) -> Guard:
    name = ctx.guard_name()
    definition = ctx.definition
    node = ctx.node
    captures = ctx.captures
    capture_nodes = ctx.capture_nodes
    tree_nodes = ctx.tree_nodes
    context = ctx.context
    detail = str(definition.get("detail", ""))
    check = str(definition.get("check", "passed"))
    previous = _single_assignment_name(_previous_sibling(node))
    condition = _field(node, "condition")
    checked = None
    if condition is not None and condition.type in {"comparison_operator", "binary_expression"}:
        checked = _text(condition.named_children[0]) if condition.named_children else None
    valid = (
        previous is not None
        and previous[1].type in {"call", "call_expression"}
        and checked is not None
        and previous[0] == checked
    )
    return Guard(
        name,
        PASSED if valid else FAILED,
        "" if valid else "the check must inspect a value produced by the immediately preceding call",
    )

@register("single_branch_reduction")
def _check_single_branch_reduction(ctx: GuardContext) -> Guard:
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
    conditionals = (
        [child for child in body.named_children if child.type == "if_statement"]
        if body is not None
        else []
    )
    if (
        body is None
        or len(body.named_children) != 1
        or len(conditionals) != 1
        or _field(conditionals[0], "alternative") is not None
    ):
        return Guard(name, FAILED, "loop must contain one if branch and no else")
    conditional = conditionals[0]
    condition = _field(conditional, "condition")
    while condition is not None and condition.type in {"condition_clause", "parenthesized_expression"}:
        inner = _field(condition, "value")
        if inner is None and condition.named_children:
            inner = condition.named_children[0]
        condition = inner
    if condition is None:
        return Guard(name, FAILED, "conditional has no comparison")
    operands, operators = _comparison_parts(condition)
    if len(operators) != 1 or operators[0] not in {">", ">=", "<", "<="}:
        return Guard(name, FAILED, "conditional is not a min/max comparison")
    accumulator = captures.get("accumulator", "")
    item = captures.get("item", "")
    if (
        len(operands) != 2
        or len(operators) != 1
        or accumulator not in {_text(operand) for operand in operands}
        or item not in {_text(operand) for operand in operands}
    ):
        return Guard(name, FAILED, "comparison does not match the captured accumulator and item")
    operator = operators[0]
    expected_reducer = "max" if operator in {">", ">="} else "min"
    consequence = _field(conditional, "consequence")
    assignment = (
        _single_assignment_name(consequence.named_children[0])
        if consequence is not None and len(consequence.named_children) == 1
        else None
    )
    if (
        expected_reducer != definition.get("reducer")
        or assignment is None
        or assignment[0] != accumulator
        or _text(assignment[1]) != item
    ):
        return Guard(name, FAILED, "branch is not a single max/min accumulator update")
    return Guard(name, PASSED)
