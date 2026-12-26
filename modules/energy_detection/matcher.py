"""Declarative structural matching against the OKEB rule base.

Patterns live in ``rules.yaml`` and are evaluated by ast-grep. Tree-sitter
nodes are used only for guard evaluation and the existing location metadata.
Matches remain hypotheses; measured energy is reported by a separate stage.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable, Iterator, Mapping

from ast_grep_py import SgNode, SgRoot
import yaml

from modules.code_understanding.adapters import get_adapter
from modules.code_understanding.parser import parse_code
from modules.energy_detection.guards.analysis import (
    _end_line, _field, _line, _matched_texts, _nearest_loop, _node_at_span, _node_index, _singular, _text,
)
from modules.energy_detection.guards.base import (
    FAILED,
    PASSED,
    UNRESOLVED,
    Guard,
    GuardContext,
    evaluate_guard,
)
from modules.energy_detection.rulebase import (
    RULE_ALIASES,
    canonical_rule_id,
    load_kb,
    resolve_rule_id,
)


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




def _evaluate_guards(
    pattern: RulePattern,
    node: Any,
    captures: dict[str, str],
    capture_nodes: Mapping[str, SgNode],
    tree_nodes: Mapping[tuple[int, int], Any],
) -> tuple[list[Guard], dict[str, str], bool]:
    context: dict[str, str] = {}
    adapter = get_adapter(pattern.language)
    concepts = adapter.concepts
    if node.type in concepts.for_loops:
        iterable = _field(node, "right")
        if iterable is not None:
            context["loop_iterable"] = _text(iterable)
    guards: list[Guard] = []

    def build_context(definition: Mapping[str, Any]) -> GuardContext:
        return GuardContext(
            node=node,
            captures=captures,
            capture_nodes=capture_nodes,
            tree_nodes=tree_nodes,
            context=context,
            definition=definition,
            language=pattern.language,
            concepts=concepts,
            adapter=adapter,
        )

    for definition in pattern.requires:
        required, _ = evaluate_guard(
            build_context({**definition, "name": "required", "language": pattern.language}),
            {**definition, "name": "required", "language": pattern.language},
        )
        if required.status != PASSED:
            return [], context, False

    for definition in pattern.guards:
        full = {**definition, "language": pattern.language}
        guard, _ = evaluate_guard(build_context(full), full)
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
    rule_ids: Iterable[str] | None = None,
) -> dict[str, Any]:
    """Find configured ast-grep patterns and join them to OKEB.

    When ``rule_ids`` is given, aliases are resolved before pattern matching and
    only the canonical patterns are executed. A finding for an alias request
    keeps the alias id and adds canonical metadata; if both the alias and its
    canonical rule are requested, one finding is reported for the canonical id.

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

    kb = load_kb()
    alias_requests: dict[str, str] = {}
    if rule_ids is not None:
        alias_map = {**RULE_ALIASES, **kb.alias_map}
        requested_ids = [canonical_rule_id(str(rule_id).strip()) for rule_id in rule_ids]
        explicit_canonical: set[str] = set()
        alias_by_target: dict[str, str] = {}
        resolved_requested: set[str] = set()
        for requested_id in requested_ids:
            target = resolve_rule_id(requested_id, alias_map)
            resolved_requested.add(target)
            if requested_id == target:
                explicit_canonical.add(requested_id)
            else:
                alias_by_target.setdefault(target, requested_id)
        for target in explicit_canonical:
            alias_by_target.pop(target, None)
        alias_requests = alias_by_target
        language_patterns = tuple(
            pattern
            for pattern in language_patterns
            if pattern.rule_id in resolved_requested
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

        reported_rule_id = alias_requests.get(match.rule_id, match.rule_id)
        rule = kb.rule(reported_rule_id) or kb.rule(match.rule_id)
        derived = (rule or {}).get("derived") or {}
        line = _line(match.node)
        issue = {
                "rule_id": canonical_rule_id(reported_rule_id),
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
        if reported_rule_id != match.rule_id:
            issue["canonical_rule_id"] = canonical_rule_id(match.rule_id)
            issue["alias"] = True
            issue["detection_source"] = "canonical"
        issues.append(issue)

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


def audit_rule_coverage(kb: Any | None = None) -> dict[str, Any]:
    """Report executable, aliased, and not-yet-supported OKEB rule IDs.

    ``status`` keeps the existing public vocabulary (``implemented``, ``alias``,
    ...). ``audit_status`` separates actual pattern implementation from alias
    resolution: ``implemented_static``, ``implemented_context``,
    ``implemented_profiling``, ``alias_resolved``, ``alias_unresolved``, or
    ``not_implemented``.
    """
    kb = load_kb() if kb is None else kb
    configured = set(IMPLEMENTED_RULE_IDS)
    alias_map = {**RULE_ALIASES, **kb.alias_map}
    audit_rules: list[dict[str, Any]] = []
    counts: dict[str, int] = {}
    audit_counts: dict[str, int] = {}

    for rule in kb.rules:
        rule_id = str(rule["canonical_id"])
        mode = str((rule.get("derived") or {}).get("detection_mode", "static"))
        duplicate_of = rule.get("duplicate_of")
        alias = bool(duplicate_of)
        canonical_target: str | None = rule_id
        resolved = True

        if rule_id in configured:
            status = "implemented"
            audit_status = {
                "static": "implemented_static",
                "hybrid": "implemented_context",
                "profiling": "implemented_profiling",
            }.get(mode, "implemented_static")
            reason = "Validated ast-grep pattern is configured."
        elif duplicate_of:
            canonical_target = resolve_rule_id(rule_id, alias_map)
            resolved = canonical_target in kb.by_id and canonical_target != rule_id
            if resolved:
                status = "alias"
                audit_status = "alias_resolved"
                reason = (
                    f"Declared duplicate of {canonical_target}; reuses the canonical "
                    "rule's detector and is not a separate implementation."
                )
            else:
                status = "alias_unresolved"
                audit_status = "alias_unresolved"
                reason = (
                    f"Declared duplicate of {canonical_rule_id(str(duplicate_of))}, "
                    "which is not a resolvable canonical rule."
                )
        elif mode == "profiling":
            status = "requires_profiling"
            audit_status = "not_implemented"
            resolved = False
            reason = "Requires runtime profiling; static source patterns cannot establish this rule."
        elif mode == "hybrid":
            status = "requires_runtime_context"
            audit_status = "not_implemented"
            resolved = False
            reason = "Requires runtime or workload context in addition to source structure."
        else:
            status = "not_implemented"
            audit_status = "not_implemented"
            resolved = False
            reason = "No validated static pattern is configured; this rule is not claimed as detected."

        counts[status] = counts.get(status, 0) + 1
        audit_counts[audit_status] = audit_counts.get(audit_status, 0) + 1
        audit_rules.append(
            {
                "rule_id": rule_id,
                "status": status,
                "audit_status": audit_status,
                "reason": reason,
                "detection_mode": mode,
                "alias": alias,
                "resolved": resolved,
                "canonical_rule_id": canonical_target,
            }
        )

    return {
        "rule_count": len(audit_rules),
        "implemented_count": counts.get("implemented", 0),
        "alias_count": sum(1 for rule in audit_rules if rule["alias"]),
        "alias_resolved_count": audit_counts.get("alias_resolved", 0),
        "alias_unresolved_count": audit_counts.get("alias_unresolved", 0),
        "status_counts": dict(sorted(counts.items())),
        "audit_status_counts": dict(sorted(audit_counts.items())),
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