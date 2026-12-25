"""Declarative structural matching against the OKEB rule base.

Patterns live in ``rules.yaml`` and are evaluated by ast-grep. Tree-sitter
nodes are used only for guard evaluation and the existing location metadata.
Matches remain hypotheses; measured energy is reported by a separate stage.
"""

from __future__ import annotations

import ast
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable, Iterator, Mapping

from ast_grep_py import SgNode, SgRoot
import yaml

from modules.code_understanding.adapters import get_adapter
from modules.code_understanding.parser import parse_code
from modules.energy_detection.rulebase import canonical_rule_id, load_kb

PASSED = "passed"
FAILED = "failed"
UNRESOLVED = "unresolved"

MUTATORS = {
    "add", "append", "extend", "insert", "pop", "remove", "clear", "sort", "reverse",
    "update", "setdefault", "popitem", "push", "push_back", "emplace_back",
}

RULES_PATH = Path(__file__).with_name("rules.yaml")


@dataclass(frozen=True)
class RulePattern:
    rule_id: str
    language: str
    pattern: str
    captures: Mapping[str, Any]
    guards: tuple[Mapping[str, Any], ...]
    requires: tuple[Mapping[str, Any], ...]
    rewrite_hint: Any
    location: str = "match"


def _load_rule_config() -> tuple[tuple[RulePattern, ...], dict[str, set[str]]]:
    with RULES_PATH.open("r", encoding="utf-8") as handle:
        config = yaml.safe_load(handle)
    if not isinstance(config, dict) or config.get("version") != 1:
        raise ValueError(f"Unsupported energy detection rules config: {RULES_PATH}")

    entries = config.get("rules")
    if not isinstance(entries, list):
        raise ValueError(f"'rules' must be a list in {RULES_PATH}")

    patterns: list[RulePattern] = []
    seen_patterns: dict[tuple[str, str], str] = {}
    for index, entry in enumerate(entries):
        if not isinstance(entry, dict):
            raise ValueError(f"Rule entry {index} in {RULES_PATH} must be an object")
        rule_id = str(entry.get("id", "")).strip()
        language = str(entry.get("language", "")).strip().lower()
        pattern = str(entry.get("pattern", "")).strip()
        if not rule_id or not language or not pattern:
            raise ValueError(f"Rule entry {index} in {RULES_PATH} needs id, language, and pattern")
        known_rule = load_kb().rule(rule_id)
        if known_rule is None:
            raise ValueError(f"Rule entry {index} references unknown OKEB id {rule_id!r}")
        if known_rule.get("duplicate_of"):
            raise ValueError(
                f"Rule entry {index} configures declared alias {rule_id!r}; "
                "configure only its canonical OKEB rule"
            )
        key = (language, pattern)
        previous_rule = seen_patterns.get(key)
        if previous_rule is not None:
            raise ValueError(
                f"Duplicate ast-grep pattern for {language}: {pattern!r} "
                f"is configured for both {previous_rule} and {rule_id}"
            )
        seen_patterns[key] = rule_id
        patterns.append(
            RulePattern(
                rule_id=canonical_rule_id(rule_id),
                language=language,
                pattern=pattern,
                captures=entry.get("captures") or {},
                guards=tuple(entry.get("guards") or ()),
                requires=tuple(entry.get("requires") or ()),
                rewrite_hint=entry.get("rewrite_hint", ""),
                location=str(entry.get("location", "match")),
            )
        )

    overrides = {
        canonical_rule_id(str(winner)): {
            canonical_rule_id(str(loser)) for loser in losers
        }
        for winner, losers in (config.get("specificity_overrides") or {}).items()
    }
    return tuple(patterns), overrides


MATCHERS, SPECIFICITY_OVERRIDES = _load_rule_config()
MATCHER_LANGUAGES: tuple[str, ...] = tuple(
    sorted({pattern.language for pattern in MATCHERS})
)
IMPLEMENTED_RULE_IDS: tuple[str, ...] = tuple(
    dict.fromkeys(pattern.rule_id for pattern in MATCHERS)
)


@dataclass
class Guard:
    name: str
    status: str
    detail: str = ""

    def to_dict(self) -> dict[str, str]:
        return {"name": self.name, "status": self.status, "detail": self.detail}


@dataclass
class Match:
    rule_id: str
    node: Any
    capture: dict[str, str] = field(default_factory=dict)
    guards: list[Guard] = field(default_factory=list)
    rewrite_hint: str = ""

    @property
    def guard_status(self) -> str:
        statuses = {guard.status for guard in self.guards}
        if FAILED in statuses:
            return FAILED
        if UNRESOLVED in statuses:
            return UNRESOLVED
        return "resolved"

    @property
    def confidence(self) -> str:
        return "high" if self.guard_status == "resolved" else "medium"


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
    if statement is None or statement.type != "expression_statement":
        return None
    assignment = statement.named_children[0] if statement.named_children else None
    if assignment is None or assignment.type != "assignment":
        return None
    left = _field(assignment, "left")
    right = _field(assignment, "right")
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
        if node.type in {"assignment", "augmented_assignment", "update_expression"}:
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
        if node.type in {"assignment", "augmented_assignment", "update_expression"}:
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


def _guard_result(
    definition: Mapping[str, Any],
    node: Any,
    captures: Mapping[str, str],
    capture_nodes: Mapping[str, SgNode],
    tree_nodes: Mapping[tuple[int, int], Any],
    context: dict[str, str],
) -> tuple[Guard, dict[str, str]]:
    name = str(definition.get("name", "guard"))
    check = str(definition.get("check", "passed"))
    detail = str(definition.get("detail", ""))

    if check == "passed":
        return Guard(name, PASSED, detail), context
    if check == "unresolved":
        return Guard(name, UNRESOLVED, detail), context
    if check == "index_only_subscript":
        return _index_usage_guard(
            node, captures.get("index", ""), captures.get("collection", "")
        ), context
    if check == "collection_mutated":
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
        ), context
    if check == "loop_bound_invariant":
        variable = str(definition.get("variable", "collection"))
        collection = captures.get(variable, "")
        mutated = _collection_mutated(_field(node, "body"), collection)
        return Guard(
            name,
            FAILED if mutated else UNRESOLVED,
            "collection is directly mutated in the loop body"
            if mutated
            else "no direct mutation was found; aliases and calls may still change the collection",
        ), context
    if check == "inside_loop_unchanged_collection":
        variable = str(definition.get("variable", "collection"))
        collection = captures.get(variable, "")
        loop = _nearest_loop(node)
        if loop is None:
            return Guard(name, FAILED, "the expression is not inside a loop"), context
        mutated = _collection_mutated(_field(loop, "body"), collection)
        return Guard(
            name,
            FAILED if mutated else UNRESOLVED,
            "collection is directly mutated in the loop body"
            if mutated
            else "no direct mutation was found; aliases and calls may still change the collection",
        ), context
    if check == "adjacent_loop_same_collection":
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
            ), context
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
        ), context
    if check == "nested_join_without_early_exit":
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
        ), context
    if check == "inside_loop":
        loop_types = {
            "for_statement", "for_range_loop", "while_statement",
            "for_in_statement", "enhanced_for_statement",
        }
        inside = node.type in loop_types or _nearest_loop(node) is not None
        return Guard(
            name,
            PASSED if inside else FAILED,
            "" if inside else "collection insertion or removal is not inside a loop",
        ), context
    if check == "repeated_type_check_in_loop":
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
        ), context
    if check == "literal_list_membership_collection":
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
        ), context
    if check == "no_loop_exit":
        body = _field(node, "body")
        exits = {"break_statement", "continue_statement", "return_statement", "throw_statement"}
        found_exit = body is None or any(candidate.type in exits for candidate in _walk(body))
        return Guard(
            name,
            FAILED if found_exit else PASSED,
            "loop body contains an early exit" if found_exit else "",
        ), context
    if check == "global_collection_mutated":
        global_name = captures.get(str(definition.get("variable", "global")), "")
        function = _nearest_function(node)
        mutated = bool(global_name) and function is not None and _collection_contents_mutated(
            _field(function, "body"), global_name
        )
        return Guard(
            name,
            PASSED if mutated else FAILED,
            "" if mutated else "the declared global is not directly mutated in its function",
        ), context
    if check == "resource_not_explicitly_closed":
        handle = captures.get(str(definition.get("variable", "handle")), "")
        body = _field(node, "body")
        closed = bool(handle) and body is not None and any(
            candidate.type in {"call", "call_expression", "method_invocation"}
            and re.search(rf"\b{re.escape(handle)}\s*(?:\.|->)\s*close\s*\(", _text(candidate))
            for candidate in _walk(body)
        )
        return Guard(
            name,
            FAILED if closed else UNRESOLVED,
            "an explicit close call is present in the loop"
            if closed
            else "no explicit close call is present; ownership and cleanup outside the loop are unknown",
        ), context
    if check == "assigned_file_not_closed":
        statement = node.parent.parent if node.parent is not None else None
        assignment = _single_assignment_name(statement)
        handle = None if assignment is None else assignment[0]
        function = _nearest_function(node)
        body = None if function is None else _field(function, "body")
        ancestor = node.parent
        in_context_manager = False
        while ancestor is not None and ancestor is not function:
            in_context_manager = in_context_manager or ancestor.type == "with_statement"
            ancestor = ancestor.parent
        closed = (
            handle is not None
            and body is not None
            and any(
                candidate.type in {"call", "call_expression", "method_invocation"}
                and re.search(rf"\b{re.escape(handle)}\s*\.\s*close\s*\(", _text(candidate))
                for candidate in _walk(body)
            )
        )
        used = (
            handle is not None
            and body is not None
            and any(
                candidate.type in {"call", "call_expression", "method_invocation"}
                and re.search(
                    rf"\b{re.escape(handle)}\s*\.\s*(?:read|readline|readlines|write|writelines|seek)\s*\(",
                    _text(candidate),
                )
                for candidate in _walk(body)
            )
        )
        transferred = (
            handle is not None
            and body is not None
            and any(
                candidate.type == "return_statement"
                and _text(candidate).strip() == f"return {handle}"
                for candidate in _walk(body)
            )
        )
        valid = (
            node.type == "call"
            and handle is not None
            and function is not None
            and not in_context_manager
            and not closed
            and used
            and not transferred
        )
        return Guard(
            name,
            PASSED if valid else FAILED,
            "" if valid else "only a locally assigned, used file handle with no explicit close or direct ownership transfer is matched",
        ), context
    if check == "empty_input_check_follows_json_parse":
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
        ), context
    if check == "sql_keyword":
        variable = str(definition.get("variable", "sql"))
        keyword = str(definition.get("value", ""))
        sql = _string_literal_contents(captures.get(variable, ""))
        found = bool(re.match(rf"\s*{re.escape(keyword)}\b", sql, re.IGNORECASE))
        return Guard(
            name,
            PASSED if found else FAILED,
            "" if found else f"SQL literal does not begin with {keyword}",
        ), context
    if check == "sql_cartesian_source":
        variable = str(definition.get("variable", "sql"))
        sql = _string_literal_contents(captures.get(variable, ""))
        found = bool(
            re.search(
                r"\bfrom\s+[\w\"`.\[\]]+\s*,\s*[\w\"`.\[\]]+\b",
                sql,
                re.IGNORECASE,
            )
        )
        return Guard(
            name,
            PASSED if found else FAILED,
            "" if found else "SQL literal has no comma-separated table list in FROM",
        ), context
    if check == "previous_if_disjoint_case":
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
        ), context
    if check == "sum_loop_reduction":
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
        ), context
    if check == "body_only_appends":
        body = _field(node, "body")
        if body is None or not body.named_children:
            return Guard(name, FAILED, "loop body is not an append-only body"), context
        accumulators: set[str] = set()
        expressions: list[str] = []
        for statement in body.named_children:
            if statement.type != "expression_statement" or not statement.named_children:
                return Guard(name, FAILED, "loop body is not an append-only body"), context
            call = statement.named_children[0]
            function = _field(call, "function") if call.type == "call" else None
            if (
                function is None
                or function.type != "attribute"
                or _text(_field(function, "attribute")) != "append"
            ):
                return Guard(name, FAILED, "loop body is not an append-only body"), context
            arguments = _positional_args(call)
            if len(arguments) != 1:
                return Guard(name, FAILED, "append must have one positional argument"), context
            accumulators.add(_text(_field(function, "object")))
            expressions.append(_text(arguments[0]))
        if len(accumulators) != 1:
            return Guard(name, FAILED, "append calls use different accumulators"), context
        context["append_accumulator"] = next(iter(accumulators))
        context["append_expression"] = expressions[0]
        return Guard(name, PASSED), context
    if check in {"previous_list_assignment", "previous_assignment", "previous_string_assignment"}:
        variable_key = str(definition.get("variable", "accumulator"))
        expected = captures.get(variable_key, "")
        assignment = _single_assignment_name(_previous_sibling(node))
        found = assignment is not None and assignment[0] == expected
        if found and assignment is not None:
            value = assignment[1]
            context["previous_assignment_value"] = _text(value)
        if check == "previous_list_assignment":
            initialized = found and assignment is not None and assignment[1].type in {
                "list", "list_comprehension", "array",
            }
            return Guard(
                name,
                PASSED if initialized else UNRESOLVED,
                "" if initialized else "no local `x = []` initialisation found before the loop",
            ), context
        if check == "previous_string_assignment":
            initialized = found and assignment is not None and assignment[1].type in {
                "string", "string_literal", "template_string",
            }
            return Guard(
                name,
                PASSED if initialized else UNRESOLVED,
                "" if initialized else "string type inferred from the fragment only",
            ), context
        return Guard(
            name,
            PASSED if found else FAILED,
            "" if found else "accumulator is not initialized before the loop",
        ), context
    if check == "following_false":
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
        ), context
    if check == "single_branch_reduction":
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
            return Guard(name, FAILED, "loop must contain one if branch and no else"), context
        conditional = conditionals[0]
        condition = _field(conditional, "condition")
        if condition is None:
            return Guard(name, FAILED, "conditional has no comparison"), context
        operands, operators = _comparison_parts(condition)
        accumulator = captures.get("accumulator", "")
        item = captures.get("item", "")
        if (
            len(operands) != 2
            or len(operators) != 1
            or accumulator not in {_text(operand) for operand in operands}
            or item not in {_text(operand) for operand in operands}
        ):
            return Guard(name, FAILED, "comparison does not match the captured accumulator and item"), context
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
            return Guard(name, FAILED, "branch is not a single max/min accumulator update"), context
        return Guard(name, PASSED), context
    if check == "string_fragment":
        meta = str(definition.get("meta", "FRAGMENT"))
        captured = capture_nodes.get(meta)
        if captured is None:
            raise ValueError(f"Guard {name!r} requires missing metavariable {meta!r}")
        syntax_node = _node_at_span(tree_nodes, captured) if captured is not None else None
        if syntax_node is None:
            span = captured.range()
            raise ValueError(
                f"No Tree-sitter node matches metavariable {meta!r} at "
                f"bytes {span.start.index}:{span.end.index}"
            )
        string_types = {
            "python": {"string", "concatenated_string", "interpolation"},
            "cpp": {"string_literal"},
            "javascript": {"string", "template_string"},
        }
        ok = syntax_node is not None and syntax_node.type in string_types.get(
            str(definition.get("language", "")), set()
        )
        return Guard(name, PASSED if ok else FAILED, "" if ok else "right side is not a string literal"), context
    if check == "required_capture":
        variable = str(definition.get("variable", ""))
        found = bool(captures.get(variable))
        return Guard(name, PASSED if found else FAILED, "" if found else f"{variable} capture is missing"), context
    if check == "capture_equals":
        variable = str(definition.get("variable", ""))
        expected = str(definition.get("value", ""))
        found = captures.get(variable) == expected
        return Guard(
            name,
            PASSED if found else FAILED,
            "" if found else f"{variable} does not equal the required value",
        ), context
    if check == "capture_values_differ":
        first = captures.get(str(definition.get("first", "")))
        second = captures.get(str(definition.get("second", "")))
        different = first is not None and second is not None and first != second
        return Guard(
            name,
            PASSED if different else FAILED,
            "" if different else "captured values are identical or missing",
        ), context
    if check == "capture_is_identifier":
        meta = str(definition.get("meta", ""))
        captured = capture_nodes.get(meta)
        syntax_node = _node_at_span(tree_nodes, captured) if captured is not None else None
        valid = syntax_node is not None and syntax_node.type == "identifier"
        return Guard(
            name,
            PASSED if valid else FAILED,
            "" if valid else "capture is not a simple identifier",
        ), context
    if check == "instance_state_not_accessed":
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
        ), context
    if check == "simple_data_container_class":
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
        ), context
    if check == "linear_sequence_recursion":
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
        ), context
    if check == "recursive_overlapping_subproblems":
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
        ), context
    if check == "literal_captures_differ":
        literal_types = {
            "integer", "float", "number", "number_literal", "string",
            "string_literal", "character_literal", "true", "false", "none",
        }
        metas = (str(definition.get("first", "")), str(definition.get("second", "")))
        nodes = [
            _node_at_span(tree_nodes, capture_nodes[meta])
            for meta in metas
            if meta in capture_nodes
        ]
        different_literals = (
            len(nodes) == 2
            and all(node.type in literal_types for node in nodes)
            and _text(nodes[0]) != _text(nodes[1])
        )
        return Guard(
            name,
            PASSED if different_literals else FAILED,
            "" if different_literals else "cases must be distinct literal values",
        ), context
    if check == "pure_literal_arithmetic":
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
        ), context
    if check == "mutable_default_is_mutated":
        parameter = captures.get(str(definition.get("variable", "parameter")), "")
        mutated = bool(parameter) and _collection_contents_mutated(
            _field(node, "body"), parameter
        )
        return Guard(
            name,
            PASSED if mutated else FAILED,
            "" if mutated else "the mutable default is not directly mutated in this function",
        ), context
    if check == "inside_async_function":
        asynchronous = _inside_async_function(node)
        return Guard(
            name,
            PASSED if asynchronous else FAILED,
            "" if asynchronous else "the blocking operation is not inside an async function",
        ), context
    if check == "simple_conditions":
        simple_types = {"identifier", "true", "false", "integer"}
        metas = definition.get("metas") or ()
        simple = all(
            (captured := capture_nodes.get(str(meta))) is not None
            and (syntax_node := _node_at_span(tree_nodes, captured)) is not None
            and syntax_node.type in simple_types
            for meta in metas
        )
        return Guard(
            name,
            PASSED if simple else FAILED,
            "" if simple else "branch conditions must be side-effect-free names or literals",
        ), context
    if check == "after_terminator":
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
        ), context
    if check == "discarded_literal_transform":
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
        ), context
    if check == "float_literal_comparison":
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
        ), context
    if check == "immediately_overwritten_literal":
        current = _single_assignment_name(node)
        previous = _single_assignment_name(_previous_sibling(node))
        variable = captures.get(str(definition.get("variable", "name")), "")
        literal_types = {"integer", "float", "string", "true", "false", "none"}
        if current is None or previous is None or previous[0] != variable:
            return Guard(name, FAILED, "the immediately preceding statement does not assign the same local"), context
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
        ), context
    if check == "initial_value_overwritten_after_gap":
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
        literal_types = {"integer", "float", "string", "true", "false", "none"}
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
        ), context
    if check == "single_use_transformed_temporary":
        variable = str(definition.get("variable", "name"))
        name_value = captures.get(variable, "")
        previous = _single_assignment_name(_previous_sibling(node))
        transformed_types = {"binary_operator", "call", "subscript", "attribute"}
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
        ), context
    if check == "discarded_literal_collection":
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
        ), context
    if check == "unused_local_assignment":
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
        ), context
    if check == "copy_chain_single_use":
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
        ), context
    if check == "pass_through_return":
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
        ), context
    if check == "initialization_before_early_exit":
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
        ), context
    if check == "clear_immediately_overwritten":
        buffer = captures.get(str(definition.get("variable", "buffer")), "")
        following = _single_assignment_name(_next_sibling(_as_statement(node)))
        valid = following is not None and following[0] == buffer and bool(buffer)
        return Guard(
            name,
            PASSED if valid else FAILED,
            "" if valid else "the next statement does not overwrite the cleared buffer",
        ), context
    if check == "loop_condition_variables_updated":
        condition = _field(node, "condition")
        body = _field(node, "body")
        names = _identifiers(condition)
        if not names:
            return Guard(name, FAILED, "the loop condition has no variable to advance"), context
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
        ), context
    if check == "captures_are_distinct_literals":
        literal_types = {
            "integer", "float", "string", "true", "false", "none",
            "number", "string_literal",
        }
        metas = [str(meta) for meta in (definition.get("metas") or ())]
        texts = {
            _text(syntax_node)
            for meta in metas
            if (syntax_node := _literal_node(meta, capture_nodes, tree_nodes, literal_types))
            is not None
        }
        valid = len(metas) > 1 and len(texts) == len(metas)
        return Guard(
            name,
            PASSED if valid else FAILED,
            "" if valid else "every branch case must be a distinct literal value",
        ), context
    if check == "if_chain_returns_without_else":
        alternative = _alternative(node)
        no_else = alternative is None or alternative.type == "elif_clause"
        valid = no_else and _chain_returns(node)
        return Guard(
            name,
            PASSED if valid else FAILED,
            "" if valid else "the chain needs a fallback branch, or some branch does not return",
        ), context
    if check == "duplicate_string_assignment":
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
        ), context
    if check == "cache_never_evicted":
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
        ), context
    if check == "pruning_guard_absent":
        body = _field(node, "body")
        pruned = any(
            candidate.type in {"continue_statement", "break_statement"}
            for candidate in _walk(body)
        )
        return Guard(
            name,
            FAILED if pruned else PASSED,
            "the outer loop already prunes work with continue or break" if pruned else "",
        ), context
    if check == "global_reference_in_loop":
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
        ), context
    if check == "regex_literal_prefix":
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
        ), context
    if check == "class_has_no_instance_state":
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
        ), context
    if check == "sql_regex":
        variable = str(definition.get("variable", "sql"))
        sql = _string_literal_contents(captures.get(variable, ""))
        found = bool(re.search(str(definition.get("pattern", "")), sql, re.IGNORECASE))
        return Guard(
            name,
            PASSED if found else FAILED,
            "" if found else "the SQL literal does not contain the required construct",
        ), context
    if check == "duplicate_call_results":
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
        ), context
    if check == "expensive_work_before_none_check":
        previous = _single_assignment_name(_previous_sibling(node))
        condition = _field(node, "condition")
        checked = None
        if condition is not None and condition.type == "comparison_operator":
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
        ), context
    if check == "lookup_raises_in_try_body":
        body = _field(node, "body")
        found = body is not None and any(
            candidate.type in {"subscript", "subscript_expression"}
            for candidate in _walk(body)
        )
        return Guard(
            name,
            PASSED if found else FAILED,
            "" if found else "the try body does not perform an indexed lookup",
        ), context
    if check == "literal_allocation_size":
        meta = str(definition.get("meta", "COUNT"))
        minimum = int(definition.get("minimum_size", 100000))
        captured = capture_nodes.get(meta)
        syntax_node = _node_at_span(tree_nodes, captured) if captured is not None else None
        size: int | None = None
        if syntax_node is not None and syntax_node.type == "integer":
            try:
                size = int(_text(syntax_node).replace("_", ""), 0)
            except ValueError:
                size = None
        valid = size is not None and size >= minimum
        return Guard(
            name,
            PASSED if valid else FAILED,
            "" if valid else f"allocation size is not an integer literal of at least {minimum}",
        ), context
    if check == "recursive_calls_in_same_function":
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
        ), context
    if check == "empty_container_condition":
        condition = _field(node, "condition")
        found = _is_empty_container_check(condition)
        if found is None:
            return Guard(name, FAILED, "condition is not a supported len() emptiness check"), context
        collection, operator = found
        context["collection"] = collection
        context["operator"] = operator
        context["rewrite_hint"] = (
            f"{'not' if operator in {'==', '<'} else ''} {collection}".strip()
        )
        return Guard(name, PASSED), context
    raise ValueError(f"Unknown guard check {check!r} for {name!r}")


def _evaluate_guards(
    pattern: RulePattern,
    node: Any,
    captures: dict[str, str],
    capture_nodes: Mapping[str, SgNode],
    tree_nodes: Mapping[tuple[int, int], Any],
) -> tuple[list[Guard], dict[str, str], bool]:
    context: dict[str, str] = {}
    if node.type in {"for_statement", "for_range_loop", "for_in_statement"}:
        iterable = _field(node, "right")
        if iterable is not None:
            context["loop_iterable"] = _text(iterable)
    guards: list[Guard] = []

    for definition in pattern.requires:
        required, context = _guard_result(
            {**definition, "name": "required", "language": pattern.language},
            node,
            captures,
            capture_nodes,
            tree_nodes,
            context,
        )
        if required.status != PASSED:
            return [], context, False

    for definition in pattern.guards:
        guard, context = _guard_result(
            {**definition, "language": pattern.language},
            node,
            captures,
            capture_nodes,
            tree_nodes,
            context,
        )
        if guard.status == FAILED and definition.get("reject", False):
            return [], context, False
        guards.append(guard)
        for key, value in pattern.captures.items():
            if isinstance(value, dict) and value.get("context") in context:
                captures[key] = context[str(value["context"])]
    return guards, context, True


def _extract_capture(
    definition: Any,
    meta: Mapping[str, str],
    context: Mapping[str, str],
    captures: Mapping[str, str],
) -> str:
    if isinstance(definition, str):
        return meta.get(definition, "")
    if not isinstance(definition, dict):
        raise ValueError(f"Invalid capture declaration: {definition!r}")
    if "meta" in definition:
        name = str(definition["meta"])
        if name not in meta:
            raise ValueError(f"Pattern did not capture required metavariable {name!r}")
        return meta[name]
    if "value" in definition:
        return str(definition["value"])
    if "context" in definition:
        name = str(definition["context"])
        if name not in context:
            raise ValueError(f"Rule did not provide required capture context {name!r}")
        return context[name]
    if definition.get("transform") == "singular":
        return _singular(captures.get(str(definition.get("from", "")), ""))
    raise ValueError(f"Unsupported capture declaration: {definition!r}")


def _resolve_location(node: Any, location: str) -> Any:
    if location == "match":
        return node
    if location == "nearest_loop":
        return _nearest_loop(node)
    if location == "expression_statement":
        parent = node.parent
        return parent if parent is not None and parent.type == "expression_statement" else None
    if location == "statement":
        if node.parent is not None and node.parent.type == "expression_statement":
            return node.parent
        return node
    raise ValueError(f"Unsupported rule location {location!r}")


def _format_hint(
    template: Any,
    captures: Mapping[str, str],
    context: Mapping[str, str],
) -> str:
    if isinstance(template, dict) and "context" in template:
        return context.get(str(template["context"]), "")

    class MissingCapture(dict):
        def __missing__(self, key: str) -> str:
            raise ValueError(f"Rewrite hint references missing capture {key!r}")

    return template.format_map(MissingCapture(captures))


def _run_pattern(
    source_root: SgRoot,
    tree_nodes: Mapping[tuple[int, int], Any],
    pattern: RulePattern,
) -> list[Match]:
    output: list[Match] = []
    root = source_root.root()
    for matched in root.find_all(pattern=pattern.pattern):
        syntax_node = _node_at_span(tree_nodes, matched)
        if syntax_node is None:
            span = matched.range()
            raise ValueError(
                f"No Tree-sitter node matches ast-grep result at "
                f"bytes {span.start.index}:{span.end.index}"
            )
        location = _resolve_location(syntax_node, pattern.location)
        if location is None:
            continue

        meta_names = {
            str(value["meta"])
            for value in pattern.captures.values()
            if isinstance(value, dict) and "meta" in value
        }
        for guard in (*pattern.guards, *pattern.requires):
            if guard.get("meta"):
                meta_names.add(str(guard["meta"]))
        meta_text, meta_nodes = _matched_texts(matched, meta_names)

        captures = {
            key: _extract_capture(value, meta_text, {}, {})
            for key, value in pattern.captures.items()
            if isinstance(value, dict) and ("meta" in value or "value" in value)
        }
        guards, context, accepted = _evaluate_guards(
            pattern, location, captures, meta_nodes, tree_nodes
        )
        if not accepted:
            continue
        captures = {
            key: _extract_capture(value, meta_text, context, captures)
            for key, value in pattern.captures.items()
        }
        output.append(
            Match(
                rule_id=pattern.rule_id,
                node=location,
                capture=captures,
                guards=guards,
                rewrite_hint=_format_hint(pattern.rewrite_hint, captures, context),
            )
        )
    return output


def identify_issues(
    source: str,
    path: str = "<string>",
    language: str = "python",
) -> dict[str, Any]:
    """Find configured ast-grep patterns and join them to OKEB.

    Returns the stable ``{"file", "language", "issues", "summary"}`` shape.
    """
    aliases = {"c++": "cpp", "js": "javascript"}
    resolved_language = aliases.get(language.lower(), language.lower())
    language_patterns = tuple(
        pattern for pattern in MATCHERS if pattern.language == resolved_language
    )
    if not language_patterns:
        raise ValueError(
            f"Unsupported matcher language {language!r}; configured languages: "
            f"{', '.join(MATCHER_LANGUAGES)}"
        )

    adapter = get_adapter(resolved_language)
    if adapter.grammar is None:
        raise ValueError(f"No Tree-sitter grammar available for {resolved_language!r}")
    from tree_sitter import Parser

    tree = Parser(adapter.grammar).parse(source.encode("utf-8"))
    state = parse_code(source, path, resolved_language)
    functions = sorted(state.functions, key=lambda item: item.start_line)
    root = SgRoot(source, resolved_language)
    nodes = _node_index(tree.root_node)

    raw: list[Match] = []
    failures: list[dict[str, str]] = []
    for index, pattern in enumerate(language_patterns):
        try:
            raw.extend(_run_pattern(root, nodes, pattern))
        except Exception as error:
            failures.append(
                {
                    "matcher": f"{pattern.rule_id}[{index}]",
                    "error": str(error),
                }
            )

    rules_by_node: dict[int, set[str]] = {}
    for match in raw:
        rules_by_node.setdefault(match.node.start_byte, set()).add(match.rule_id)

    kb = load_kb()
    seen: set[tuple[str, int]] = set()
    issues: list[dict[str, Any]] = []
    for match in sorted(raw, key=lambda item: (_line(item.node), item.rule_id)):
        key = (match.rule_id, match.node.start_byte)
        if key in seen:
            continue
        seen.add(key)

        winners = rules_by_node.get(match.node.start_byte, set())
        superseded = {
            loser
            for winner, losers in SPECIFICITY_OVERRIDES.items()
            if winner in winners
            for loser in losers
        }
        if match.rule_id in superseded:
            continue

        rule = kb.rule(match.rule_id)
        derived = (rule or {}).get("derived") or {}
        line = _line(match.node)
        issues.append(
            {
                "rule_id": canonical_rule_id(match.rule_id),
                "category_id": (rule or {}).get("category_id"),
                "category_name": (rule or {}).get("category_name"),
                "subcategory_id": (rule or {}).get("subcategory_id"),
                "subcategory_name": (rule or {}).get("subcategory_name"),
                "pattern": (rule or {}).get("pattern", ""),
                "location": {
                    "file": path,
                    "line": line,
                    "end_line": _end_line(match.node),
                    "function": _enclosing_function(line, functions),
                },
                "capture": dict(match.capture),
                "rewrite_hint": match.rewrite_hint,
                "guards": [guard.to_dict() for guard in match.guards],
                "guard_status": match.guard_status,
                "confidence": match.confidence,
                "evidence_strength": derived.get("detection_mode", "static"),
                "evidence": "static structural match",
                "strategy": (rule or {}).get("strategy", ""),
                "preconditions": (rule or {}).get("preconditions", ""),
                "expected_benefit": (rule or {}).get("expected_benefit", ""),
                "fix_mode": derived.get("fix_mode", ""),
                "kb_rule_found": rule is not None,
            }
        )

    summary = {
        "issue_count": len(issues),
        "rule_count": len({issue["rule_id"] for issue in issues}),
        "by_rule": _count(issue["rule_id"] for issue in issues),
        "by_category": _count(str(issue["category_id"]) for issue in issues),
        "requires_measurement": True,
        "matcher_failures": failures,
    }
    return {
        "file": path,
        "language": resolved_language,
        "issues": issues,
        "summary": summary,
    }


def audit_rule_coverage() -> dict[str, Any]:
    """Report executable, aliased, and not-yet-supported OKEB rule IDs."""
    kb = load_kb()
    configured = set(IMPLEMENTED_RULE_IDS)
    audit_rules: list[dict[str, str]] = []
    counts: dict[str, int] = {}

    for rule in kb.rules:
        rule_id = str(rule["canonical_id"])
        mode = str((rule.get("derived") or {}).get("detection_mode", "static"))
        duplicate_of = rule.get("duplicate_of")
        if rule_id in configured:
            status = "implemented"
            reason = "Validated ast-grep pattern is configured."
        elif duplicate_of:
            status = "alias"
            reason = f"Declared duplicate of {canonical_rule_id(str(duplicate_of))}; no duplicate pattern is configured."
        elif mode == "profiling":
            status = "requires_profiling"
            reason = "Requires runtime profiling; static source patterns cannot establish this rule."
        elif mode == "hybrid":
            status = "requires_runtime_context"
            reason = "Requires runtime or workload context in addition to source structure."
        else:
            status = "not_implemented"
            reason = "No validated static pattern is configured; this rule is not claimed as detected."

        counts[status] = counts.get(status, 0) + 1
        audit_rules.append(
            {
                "rule_id": rule_id,
                "status": status,
                "reason": reason,
                "detection_mode": mode,
            }
        )

    return {
        "rule_count": len(audit_rules),
        "implemented_count": counts.get("implemented", 0),
        "status_counts": dict(sorted(counts.items())),
        "rules": audit_rules,
    }


def _count(values: Iterable[str]) -> dict[str, int]:
    counts: dict[str, int] = {}
    for value in values:
        counts[value] = counts.get(value, 0) + 1
    return dict(sorted(counts.items()))


def _enclosing_function(line: int, functions: list[Any]) -> str | None:
    best: Any = None
    for function in functions:
        if function.start_line <= line <= function.end_line:
            if best is None or (
                function.end_line - function.start_line < best.end_line - best.start_line
            ):
                best = function
    return None if best is None else best.name


def get_adapter_from_path(path: Path) -> str:
    """Infer a configured matcher language from a source filename."""
    from modules.code_understanding.language_config import get_language_config_manager

    return get_language_config_manager().detect_language_from_filename(str(path)) or "python"


if __name__ == "__main__":  # pragma: no cover - manual demo entry point
    import json
    import sys

    if len(sys.argv) < 2:
        raise SystemExit("usage: python -m modules.energy_detection.matcher <file>")
    target = Path(sys.argv[1])
    print(
        json.dumps(
            identify_issues(
                target.read_text(encoding="utf-8"),
                str(target),
                language=get_adapter_from_path(target),
            ),
            indent=2,
        )
    )


__all__ = [
    "IMPLEMENTED_RULE_IDS",
    "MATCHER_LANGUAGES",
    "MATCHERS",
    "audit_rule_coverage",
    "identify_issues",
]