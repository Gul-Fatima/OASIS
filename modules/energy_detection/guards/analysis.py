"""Shared AST analysis helpers for declarative guard evaluation.

These helpers operate on Tree-sitter nodes and small language-concept tables.
They contain no rule-specific policy: guards in the sibling modules combine
them to express OEB conditions declaratively.
"""

from __future__ import annotations

import ast
import re
from typing import Any, Iterable, Iterator, Mapping

from ast_grep_py import SgNode

MUTATORS = {
    "add", "append", "extend", "insert", "pop", "remove", "clear", "sort", "reverse",
    "update", "setdefault", "popitem", "push", "push_back", "emplace_back",
}


def _text(node: Any) -> str:
    return node.text.decode("utf-8", errors="replace")


def _walk(node: Any) -> Iterator[Any]:
    yield node
    for child in node.named_children:
        yield from _walk(child)


def _same(left: Any, right: Any) -> bool:
    return (
        left is not None
        and right is not None
        and left.start_byte == right.start_byte
        and left.end_byte == right.end_byte
        and left.type == right.type
    )


def _line(node: Any) -> int:
    return node.start_point[0] + 1


def _end_line(node: Any) -> int:
    return node.end_point[0] + 1


def _field(node: Any, name: str) -> Any:
    return None if node is None else node.child_by_field_name(name)


def _positional_args(call: Any) -> list[Any]:
    arguments = _field(call, "arguments")
    if arguments is None:
        return []
    return [
        child for child in arguments.named_children
        if child.type not in {"keyword_argument", "list_splat", "dictionary_splat"}
    ]


def _siblings(node: Any) -> list[Any]:
    parent = node.parent
    return [] if parent is None else list(parent.named_children)


def _previous_sibling(node: Any) -> Any:
    siblings = _siblings(node)
    for index, sibling in enumerate(siblings):
        if _same(sibling, node):
            return siblings[index - 1] if index else None
    return None


def _next_sibling(node: Any) -> Any:
    siblings = _siblings(node)
    for index, sibling in enumerate(siblings):
        if _same(sibling, node):
            return siblings[index + 1] if index + 1 < len(siblings) else None
    return None


def _nearest_loop(node: Any) -> Any:
    current = node.parent
    while current is not None:
        if current.type in {
            "for_statement", "for_range_loop", "while_statement", "for_in_statement",
            "enhanced_for_statement",
        }:
            return current
        current = current.parent
    return None


def _inside_async_function(node: Any) -> bool:
    function_types = {
        "arrow_function", "function_declaration", "function_definition",
        "function_expression", "method_definition",
    }
    current = node
    while current is not None:
        if current.type in function_types:
            return any(
                not child.is_named and _text(child) == "async"
                for child in current.children
            )
        current = current.parent
    return False


def _nearest_function(node: Any) -> Any:
    function_types = {
        "arrow_function", "function_declaration", "function_definition",
        "function_expression", "method_definition",
    }
    current = node.parent
    while current is not None:
        if current.type in function_types:
            return current
        current = current.parent
    return None


def _single_assignment_name(statement: Any) -> tuple[str, Any] | None:
    if statement is None:
        return None
    if statement.type == "expression_statement":
        assignment = statement.named_children[0] if statement.named_children else None
        if assignment is None or assignment.type not in {"assignment", "assignment_expression"}:
            return None
        left = _field(assignment, "left")
        right = _field(assignment, "right")
    elif statement.type == "declaration":
        declarators = [
            child for child in statement.named_children
            if child.type == "init_declarator"
        ]
        if len(declarators) != 1:
            return None
        assignment = declarators[0]
        left = _field(assignment, "declarator")
        right = _field(assignment, "value")
    elif statement.type in {"lexical_declaration", "variable_declaration"}:
        declarators = [
            child for child in statement.named_children
            if child.type == "variable_declarator"
        ]
        if len(declarators) != 1:
            return None
        assignment = declarators[0]
        left = _field(assignment, "name")
        right = _field(assignment, "value")
    else:
        return None
    if left is None or right is None or left.type != "identifier":
        return None
    return _text(left), right


def _comparison_parts(node: Any) -> tuple[list[Any], list[str]]:
    operands = list(node.named_children)
    operators = [child.type for child in node.children if not child.is_named]
    return operands, operators


def _is_empty_container_check(node: Any) -> tuple[str, str] | None:
    if node is None:
        return None
    if node.type == "boolean_operator":
        for child in node.named_children:
            found = _is_empty_container_check(child)
            if found is not None:
                return found
        return None
    if node.type != "comparison_operator":
        return None
    operands, operators = _comparison_parts(node)
    if len(operands) != 2 or len(operators) != 1:
        return None
    operator = operators[0]
    if operator not in {"==", "!=", ">", ">=", "<"}:
        return None
    for index in (0, 1):
        candidate = operands[index]
        other = operands[1 - index]
        function = _field(candidate, "function") if candidate.type == "call" else None
        if (
            candidate.type == "call"
            and function is not None
            and _text(function) == "len"
            and len(_positional_args(candidate)) == 1
            and other.type in {"integer", "float"}
        ):
            collection = _positional_args(candidate)[0]
            if collection.type not in {"identifier", "attribute"}:
                return None
            if _text(other).strip() not in {"0", "0.0"}:
                return None
            return _text(collection), operator
    return None


def _as_statement(node: Any) -> Any:
    """The statement node that contains ``node`` when the match is an expression."""
    if node is None:
        return None
    if node.type == "expression_statement":
        return node
    parent = node.parent
    if parent is not None and parent.type == "expression_statement":
        return parent
    return node


def _identifiers(node: Any) -> set[str]:
    if node is None:
        return set()
    return {_text(candidate) for candidate in _walk(node) if candidate.type == "identifier"}


def _identifier_uses(body: Any, name: str) -> int:
    if body is None or not name:
        return 0
    return sum(
        1
        for candidate in _walk(body)
        if candidate.type == "identifier" and _text(candidate) == name
    )


def _simple_expression(node: Any) -> bool:
    return node is not None and node.type in {
        "identifier", "attribute", "field_expression", "member_expression",
    }


def _literal_node(
    meta: str,
    capture_nodes: Mapping[str, SgNode],
    tree_nodes: Mapping[tuple[int, int], Any],
    literal_types: set[str],
) -> Any:
    captured = capture_nodes.get(meta)
    if captured is None:
        return None
    syntax_node = _node_at_span(tree_nodes, captured)
    if syntax_node is None or syntax_node.type not in literal_types:
        return None
    return syntax_node


def _alternative(node: Any) -> Any:
    """The else or elif node, including where Tree-sitter omits the field."""
    if node is None:
        return None
    children = list(node.named_children)
    for child in children:
        if child.type == "else_clause":
            return child
    alternative = _field(node, "alternative")
    if alternative is not None:
        return alternative
    for child in children:
        if child.type == "elif_clause":
            return child
    return None


def _chain_returns(if_node: Any) -> bool:
    consequence = _field(if_node, "consequence")
    if consequence is None or not any(
        candidate.type == "return_statement" for candidate in _walk(consequence)
    ):
        return False
    alternative = _alternative(if_node)
    if alternative is None:
        return True
    if alternative.type != "elif_clause":
        return False
    return _chain_returns(alternative)


def _module_root(node: Any) -> Any:
    current = node
    while current is not None and current.parent is not None:
        current = current.parent
    return current


def _singular(name: str) -> str:
    base = name.split(".")[-1]
    if base.endswith("ies"):
        return base[:-3] + "y"
    if base.endswith("s") and len(base) > 1:
        return base[:-1]
    return "item"


def _node_index(root: Any) -> dict[tuple[int, int], Any]:
    return {
        (node.start_byte, node.end_byte): node
        for node in _walk(root)
    }


def _node_at_span(nodes: Mapping[tuple[int, int], Any], node: SgNode) -> Any:
    span = node.range()
    return nodes.get((span.start.index, span.end.index))


def _matched_texts(match: SgNode, meta_names: Iterable[str]) -> tuple[dict[str, str], dict[str, SgNode]]:
    texts: dict[str, str] = {}
    nodes: dict[str, SgNode] = {}
    for name in meta_names:
        captured = match.get_match(name)
        if captured is not None:
            texts[name] = captured.text()
            nodes[name] = captured
    return texts, nodes


def _collection_mutated(body: Any, collection: str) -> bool:
    escaped = re.escape(collection)
    for node in _walk(body):
        if node.type in {
            "assignment", "augmented_assignment", "update_expression",
            "assignment_expression", "augmented_assignment_expression",
        }:
            left = _field(node, "left") or _field(node, "argument")
            if left is not None and (
                _text(left) == collection
                or _text(left).startswith(f"{collection}[")
            ):
                return True
        if node.type in {"call", "call_expression", "method_invocation"}:
            if re.search(
                rf"\b{escaped}\s*(?:\.|->)\s*(?:{'|'.join(MUTATORS)})\s*\(",
                _text(node),
            ):
                return True
    return False


def _collection_contents_mutated(body: Any, collection: str) -> bool:
    escaped = re.escape(collection)
    for node in _walk(body):
        if node.type in {
            "assignment", "augmented_assignment", "update_expression",
            "assignment_expression", "augmented_assignment_expression",
        }:
            left = _field(node, "left") or _field(node, "argument")
            if left is not None and _text(left).startswith(f"{collection}["):
                return True
        if node.type in {"call", "call_expression", "method_invocation"}:
            if re.search(
                rf"\b{escaped}\s*(?:\.|->)\s*(?:{'|'.join(MUTATORS)})\s*\(",
                _text(node),
            ):
                return True
    return False


def _literal_list_before(
    node: Any,
    collection: str,
    *,
    minimum_size: int = 0,
) -> bool:
    parent = node.parent
    if parent is None:
        return False
    siblings = list(parent.named_children)
    index = next(
        (i for i, sibling in enumerate(siblings) if _same(sibling, node)),
        None,
    )
    if index is None:
        return False

    allowed = {"integer", "float", "string", "true", "false", "none"}
    for assignment_index in range(index - 1, -1, -1):
        statement = siblings[assignment_index]
        assignment = _single_assignment_name(statement)
        if assignment is None or assignment[0] != collection:
            continue
        value = assignment[1]
        if (
            value.type != "list"
            or len(value.named_children) < minimum_size
            or any(item.type not in allowed for item in value.named_children)
        ):
            return False
        if any(
            _collection_mutated(previous, collection)
            for previous in siblings[assignment_index + 1:index]
        ):
            return False
        return not _collection_mutated(_field(node, "body"), collection)
    return False


def _string_literal_contents(value: str) -> str:
    text = value.strip()
    text = re.sub(r"^[rRuUbBfF]+", "", text)
    if text.startswith(("'''", '"""')) and len(text) >= 6:
        return text[3:-3]
    if text.startswith(("'", '"')) and len(text) >= 2:
        return text[1:-1]
    return text


CHEAP_BUILTINS = {
    "len", "bool", "isinstance", "issubclass", "type", "hasattr", "callable",
}


def _capture_syntax(
    meta: str,
    capture_nodes: Mapping[str, SgNode],
    tree_nodes: Mapping[tuple[int, int], Any],
) -> Any:
    captured = capture_nodes.get(meta)
    return _node_at_span(tree_nodes, captured) if captured is not None else None


def _call_function_name(node: Any) -> str:
    if node is None or node.type not in {"call", "call_expression"}:
        return ""
    function = _field(node, "function")
    if function is None:
        return ""
    if function.type in {"identifier", "member_expression", "attribute"}:
        return _text(function)
    return ""


def _data_identifiers(node: Any) -> set[str]:
    """Identifiers that carry data, excluding callee and attribute names."""
    names: set[str] = set()
    if node is None:
        return names
    for candidate in _walk(node):
        if candidate.type != "identifier":
            continue
        parent = candidate.parent
        if parent is not None and parent.type == "call" and _same(_field(parent, "function"), candidate):
            continue
        if parent is not None and parent.type == "attribute" and _same(_field(parent, "attribute"), candidate):
            continue
        names.add(_text(candidate))
    return names


def _constant_item(node: Any) -> bool:
    return node is not None and node.type in {
        "integer", "float", "string", "true", "false", "none",
    }


def _literal_list_value(value: Any, minimum_size: int) -> bool:
    if value is None or value.type != "list" or len(value.named_children) < minimum_size:
        return False
    return all(_constant_item(item) for item in value.named_children)


def _preceding_list_binding(node: Any, name: str, minimum_size: int) -> bool:
    """Find a preceding literal-list binding for ``name`` in an enclosing block."""
    current = node
    parent = node.parent
    while parent is not None:
        siblings = list(parent.named_children)
        index = next(
            (i for i, sibling in enumerate(siblings) if _same(sibling, current)),
            None,
        )
        if index is not None:
            for position in range(index - 1, -1, -1):
                statement = siblings[position]
                assignment = _single_assignment_name(statement)
                if assignment is None or assignment[0] != name:
                    continue
                if not _literal_list_value(assignment[1], minimum_size):
                    return False
                if any(
                    _collection_mutated(siblings[k], name)
                    for k in range(position + 1, index)
                ):
                    return False
                return True
        current = parent
        parent = parent.parent
    return False


def _enclosing_loop_count(node: Any) -> int:
    loop_types = {
        "for_statement", "for_range_loop", "while_statement",
        "for_in_statement", "enhanced_for_statement",
    }
    count = 0
    current = node.parent
    while current is not None:
        if current.type in loop_types:
            count += 1
        current = current.parent
    return count


def _assigned_names(node: Any) -> set[str]:
    names: set[str] = set()
    if node is None:
        return names
    for candidate in _walk(node):
        if candidate.type in {
            "assignment", "augmented_assignment", "update_expression",
            "assignment_expression", "augmented_assignment_expression",
        }:
            left = _field(candidate, "left") or _field(candidate, "argument")
            if left is None:
                continue
            if left.type == "identifier":
                names.add(_text(left))
            elif left.type in {"pattern_list", "tuple_pattern", "list_pattern"}:
                names.update(
                    _text(item) for item in _walk(left) if item.type == "identifier"
                )
        if candidate.type in {"for_statement", "for_in_statement", "for_range_loop"}:
            left = _field(candidate, "left")
            if left is not None:
                names.update(
                    _text(item) for item in _walk(left) if item.type == "identifier"
                )
    return names


def _loop_target_names(loop: Any) -> set[str]:
    left = _field(loop, "left")
    if left is None:
        return set()
    return {_text(item) for item in _walk(left) if item.type == "identifier"}


def _predicate_cost(node: Any) -> int:
    """A small static operation-cost heuristic used only to rank predicates."""
    if node is None:
        return 0
    kind = node.type
    if kind in {
        "identifier", "integer", "float", "true", "false", "none", "string",
    }:
        return 1
    if kind == "attribute":
        return 1 + _predicate_cost(_field(node, "object"))
    if kind in {"subscript", "subscript_expression"}:
        return 2 + _predicate_cost(_field(node, "value")) + _predicate_cost(_field(node, "subscript"))
    if kind in {"unary_operator", "not_operator"}:
        child = next(iter(node.named_children), None)
        return _predicate_cost(child)
    if kind == "binary_operator":
        return 2 + _predicate_cost(_field(node, "left")) + _predicate_cost(_field(node, "right"))
    if kind == "comparison_operator":
        operands = list(node.named_children)
        operators = [child.type for child in node.children if not child.is_named]
        membership = sum(2 for operator in operators if operator in {"in", "not in"})
        return 1 + membership + sum(_predicate_cost(operand) for operand in operands)
    if kind == "call":
        name = _call_function_name(node)
        final = name.split(".")[-1]
        base = 1 if final in CHEAP_BUILTINS else 4
        arguments = _field(node, "arguments")
        argument_cost = 0
        if arguments is not None:
            argument_cost = sum(
                _predicate_cost(child)
                for child in arguments.named_children
                if child.type != "keyword_argument"
            )
        return base + argument_cost
    if kind in {"list_comprehension", "set_comprehension", "dictionary", "list", "set", "lambda"}:
        return 5 + sum(_predicate_cost(child) for child in node.named_children[:2])
    if kind == "conditional_expression":
        return 3 + sum(_predicate_cost(child) for child in node.named_children)
    return 2 + sum(_predicate_cost(child) for child in node.named_children[:2])


def _contains_expensive_operation(node: Any) -> bool:
    if node is None:
        return False
    for candidate in _walk(node):
        if candidate.type == "call":
            final = _call_function_name(candidate).split(".")[-1]
            if final not in CHEAP_BUILTINS:
                return True
        if candidate.type in {
            "subscript", "subscript_expression", "list_comprehension",
            "set_comprehension", "dictionary_comprehension", "lambda",
        }:
            return True
        if candidate.type == "attribute":
            obj = _field(candidate, "object")
            if obj is not None and obj.type == "attribute":
                return True
        if candidate.type == "comparison_operator":
            operators = [child.type for child in candidate.children if not child.is_named]
            if any(operator in {"in", "not in"} for operator in operators):
                return True
    return False


def _is_cheap_guard(node: Any) -> bool:
    if node is None:
        return False
    kind = node.type
    if kind in {"identifier", "integer", "float", "string", "true", "false", "none"}:
        return True
    if kind == "attribute":
        obj = _field(node, "object")
        return obj is not None and obj.type == "identifier"
    if kind in {"unary_operator", "not_operator"}:
        child = next(iter(node.named_children), None)
        return _is_cheap_guard(child)
    if kind == "boolean_operator":
        return all(_is_cheap_guard(child) for child in node.named_children)
    if kind == "call":
        final = _call_function_name(node).split(".")[-1]
        if final not in CHEAP_BUILTINS:
            return False
        arguments = _field(node, "arguments")
        if arguments is None:
            return True
        return not any(_contains_expensive_operation(child) for child in arguments.named_children)
    if kind == "comparison_operator":
        operands = list(node.named_children)
        operators = [child.type for child in node.children if not child.is_named]
        if len(operands) != 2 or len(operators) != 1:
            return False
        if operators[0] not in {"==", "!=", "is", "is not", "<", "<=", ">", ">="}:
            return False

        def simple_operand(candidate: Any) -> bool:
            if candidate.type in {
                "identifier", "integer", "float", "string", "true", "false", "none",
            }:
                return True
            if candidate.type == "attribute":
                obj = _field(candidate, "object")
                return obj is not None and obj.type == "identifier"
            if candidate.type in {"call", "unary_operator", "not_operator"}:
                return _is_cheap_guard(candidate)
            return False

        return simple_operand(operands[0]) and simple_operand(operands[1])
    return False


def _expensive_before_cheap(left: Any, right: Any) -> bool:
    return _contains_expensive_operation(left) and _is_cheap_guard(right)


def _object_mutated_in_loop(body: Any, name: str, exclude: Any) -> bool:
    if body is None or not name:
        return False
    escaped = re.escape(name)
    mutator_pattern = "|".join(sorted(MUTATORS))
    for candidate in _walk(body):
        if _same(candidate, exclude):
            continue
        if candidate.type in {"assignment", "augmented_assignment", "update_expression"}:
            left = _field(candidate, "left") or _field(candidate, "argument")
            if left is not None:
                left_text = _text(left)
                if (
                    left_text == name
                    or left_text.startswith(f"{name}.")
                    or left_text.startswith(f"{name}[")
                ):
                    return True
        if candidate.type == "delete_statement" and re.search(rf"\b{escaped}\b", _text(candidate)):
            return True
        if candidate.type in {"call", "call_expression", "method_invocation"}:
            if re.search(
                rf"\b{escaped}\s*(?:\.|->)\s*(?:{mutator_pattern})\s*\(",
                _text(candidate),
            ):
                return True
    return False


def _object_escapes(body: Any, name: str, exclude: Any) -> bool:
    if body is None or not name:
        return False
    for candidate in _walk(body):
        if _same(candidate, exclude):
            continue
        if candidate.type in {"return_statement", "yield"}:
            if any(
                node.type == "identifier" and _text(node) == name
                for node in _walk(candidate)
            ):
                return True
        if candidate.type in {"call", "call_expression"}:
            arguments = _field(candidate, "arguments")
            if arguments is not None:
                if any(_text(argument).strip() == name for argument in arguments.named_children):
                    return True
            function = _field(candidate, "function")
            if function is not None and function.type == "attribute" and arguments is not None:
                attribute_name = _text(_field(function, "attribute"))
                if attribute_name in {"append", "extend", "insert", "add", "update", "setdefault"}:
                    if any(name in _data_identifiers(argument) for argument in arguments.named_children):
                        return True
        if candidate.type in {"assignment", "augmented_assignment"}:
            right = _field(candidate, "right")
            if right is not None and _text(right).strip() == name:
                return True
    return False


def _resource_loader_info(node: Any) -> tuple[str, Any, Any] | None:
    if node is None or node.type != "call":
        return None
    function = _field(node, "function")
    if function is None:
        return None
    function_name = _text(function)
    arguments = _field(node, "arguments")
    if arguments is None:
        return None
    positional = [
        child for child in arguments.named_children
        if child.type not in {"keyword_argument", "list_splat", "dictionary_splat"}
    ]
    mode_node = None
    if function_name == "open":
        if not positional:
            return None
        loader = "open"
        path_node = positional[0]
        if len(positional) > 1:
            mode_node = positional[1]
    elif function_name in {"requests.get", "urllib.request.urlopen"}:
        if not positional:
            return None
        loader = function_name
        path_node = positional[0]
    elif function.type == "attribute":
        attribute_name = _text(_field(function, "attribute"))
        obj = _field(function, "object")
        if (
            attribute_name in {"read_text", "read_bytes"}
            and obj is not None
            and obj.type == "call"
            and _text(_field(obj, "function")) == "Path"
        ):
            obj_args = _field(obj, "arguments")
            obj_positional = [] if obj_args is None else [
                child for child in obj_args.named_children
                if child.type != "keyword_argument"
            ]
            if not obj_positional:
                return None
            loader = f"Path.{attribute_name}"
            path_node = obj_positional[0]
        else:
            return None
    else:
        return None
    if path_node.type != "string":
        return None
    return loader, path_node, mode_node


def _mode_is_write_or_unknown(mode_node: Any) -> bool:
    if mode_node is None:
        return False
    if mode_node.type != "string":
        return True
    return bool(re.search(r"[wax+]", _string_literal_contents(_text(mode_node))))


def _maximal_chain_node(node: Any) -> bool:
    if node.type != "attribute":
        return False
    obj = _field(node, "object")
    if obj is None or obj.type != "attribute":
        return False
    parent = node.parent
    if parent is not None and parent.type == "attribute" and _same(_field(parent, "object"), node):
        return False
    if parent is not None and parent.type == "call" and _same(_field(parent, "function"), node):
        return False
    return True


# ------------------------------------------------------------
# Language-concept and reusable scope/mutation helpers
# ------------------------------------------------------------

_CONCEPT_FIELDS = {
    "loop": "loops",
    "loops": "loops",
    "for_loop": "for_loops",
    "for_loops": "for_loops",
    "function": "functions",
    "functions": "functions",
    "class": "classes",
    "classes": "classes",
    "call": "calls",
    "calls": "calls",
    "conditional": "conditionals",
    "conditionals": "conditionals",
    "block": "blocks",
    "blocks": "blocks",
    "statement": "statements",
    "statements": "statements",
    "terminator": "terminators",
    "terminators": "terminators",
    "break_continue": "break_continue",
    "identifier": "identifiers",
    "identifiers": "identifiers",
    "name_identifier": "name_identifiers",
    "name_identifiers": "name_identifiers",
    "assignment": "assignments",
    "assignments": "assignments",
    "update": "updates",
    "updates": "updates",
    "expression_statement": "expression_statements",
    "expression_statements": "expression_statements",
    "arithmetic_expression": "arithmetic_expressions",
    "arithmetic_expressions": "arithmetic_expressions",
    "string": "strings",
    "strings": "strings",
    "number": "numbers",
    "numbers": "numbers",
    "float": "floats",
    "floats": "floats",
    "integer": "integers",
    "integers": "integers",
    "boolean": "booleans",
    "booleans": "booleans",
    "null": "nulls",
    "nulls": "nulls",
    "character_literal": "character_literals",
    "character_literals": "character_literals",
    "simple_literal": "simple_literals",
    "simple_literals": "simple_literals",
    "literal": "literal_nodes",
    "literal_nodes": "literal_nodes",
    "list": "lists",
    "lists": "lists",
    "collection": "collections",
    "collections": "collections",
    "member": "members",
    "members": "members",
    "subscript": "subscripts",
    "subscripts": "subscripts",
    "simple_condition": "simple_conditions",
    "simple_conditions": "simple_conditions",
    "simple_expression": "simple_expressions",
    "simple_expressions": "simple_expressions",
}


def _concept_types(concepts: Any, concept: str) -> frozenset[str]:
    """Resolve a declarative concept name to the language's node-type set."""
    if concepts is None:
        return frozenset()
    field_name = _CONCEPT_FIELDS.get(concept)
    if field_name is None:
        raise ValueError(f"Unknown language concept {concept!r}")
    return frozenset(getattr(concepts, field_name, ()))


def _is_float_literal(node: Any) -> bool:
    if node is None:
        return False
    text = _text(node)
    return "." in text or "e" in text.lower()


def _scope_body(node: Any, scope: str) -> Any:
    """Resolve a declarative scope name to the body node a guard inspects."""
    if node is None:
        return None
    if scope in {"node", "node_body"}:
        return _field(node, "body")
    if scope == "previous_sibling":
        return _field(_previous_sibling(node), "body")
    if scope in {"nearest_loop", "loop_body"}:
        loop = node if node.type in {
            "for_statement", "for_range_loop", "while_statement",
            "for_in_statement", "enhanced_for_statement",
        } else _nearest_loop(node)
        return None if loop is None else _field(loop, "body")
    if scope in {"nearest_function", "function_body"}:
        function = node if node.type in {
            "arrow_function", "function_declaration", "function_definition",
            "function_expression", "method_definition",
        } else _nearest_function(node)
        return None if function is None else _field(function, "body")
    raise ValueError(f"Unknown guard scope {scope!r}")


def _is_mutated(body: Any, name: str, mutation: str = "collection", exclude: Any = None) -> bool:
    """Unified mutation check for collections, contents, and object members.

    ``mutation`` selects the conservative mutation surface:
    ``collection`` matches assignment to the name or an element plus mutators,
    ``contents`` matches element assignment and mutators only, and ``object``
    matches attribute/element assignment, deletion, and mutator calls.
    """
    if body is None or not name:
        return False
    escaped = re.escape(name)
    mutator_pattern = "|".join(sorted(MUTATORS))
    assignment_types = {"assignment", "augmented_assignment", "update_expression",
                        "assignment_expression", "augmented_assignment_expression"}
    for candidate in _walk(body):
        if exclude is not None and _same(candidate, exclude):
            continue
        if candidate.type in assignment_types:
            left = _field(candidate, "left") or _field(candidate, "argument")
            if left is not None:
                left_text = _text(left)
                if mutation == "collection":
                    if left_text == name or left_text.startswith(f"{name}["):
                        return True
                elif mutation == "contents":
                    if left_text.startswith(f"{name}["):
                        return True
                elif mutation == "object":
                    if (
                        left_text == name
                        or left_text.startswith(f"{name}.")
                        or left_text.startswith(f"{name}[")
                    ):
                        return True
        if candidate.type == "delete_statement" and mutation == "object":
            if re.search(rf"\b{escaped}\b", _text(candidate)):
                return True
        if candidate.type in {"call", "call_expression", "method_invocation"}:
            if re.search(
                rf"\b{escaped}\s*(?:\.|->)\s*(?:{mutator_pattern})\s*\(",
                _text(candidate),
            ):
                return True
    return False


def _loop_variant_names(loop: Any) -> set[str]:
    if loop is None:
        return set()
    body = _field(loop, "body")
    return _loop_target_names(loop) | _assigned_names(body)


def _call_arguments_invariant(call_node: Any, loop: Any) -> bool:
    """True when a call's arguments do not depend on loop-variant values."""
    if call_node is None or call_node.type != "call":
        return False
    arguments = _field(call_node, "arguments")
    if arguments is None:
        return True
    if any(candidate.type in {"call", "await", "yield"} for candidate in _walk(arguments)):
        return False
    variant_names = _loop_variant_names(loop)
    return not (_data_identifiers(arguments) & variant_names)


def _is_constructor_name(
    function_name: str,
    constructors: Iterable[str],
    allow_capitalized: bool = True,
    excluded: Iterable[str] = (),
) -> bool:
    final_name = function_name.split(".")[-1]
    if final_name in set(excluded):
        return False
    if final_name in set(constructors):
        return True
    return bool(allow_capitalized and final_name and final_name[0].isupper())
