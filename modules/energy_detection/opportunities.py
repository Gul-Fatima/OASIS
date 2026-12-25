"""Detection results shaped for a developer, plus a copyable LLM prompt.

This is the product-facing layer over the two detectors:

* ``matcher.identify_issues`` supplies structural matches joined to ``okeb.json``
  (rule id, taxonomy labels, strategy, rewrite hint, guards and confidence).
* ``detector.detect_smells`` supplies the broader pattern detections for code
  the structural matchers cannot see yet.

Both are merged into one list so the same statement is not reported twice,
while distinct rules on the same line are kept. Nothing here measures energy;
the prompt is for a manual LLM round-trip until the generation pipeline is
wired in.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from modules.code_understanding.parser import parse_code
from modules.energy_detection.detector import detect_smells
from modules.energy_detection.matcher import MATCHER_LANGUAGES, identify_issues
from modules.energy_detection.prompts import PROMPT_MANUAL_OPTIMIZATION

_LANGUAGE_ALIASES = {"c++": "cpp", "js": "javascript"}


def normalize_language(language: str) -> str:
    """Map user-facing language names to the matcher language ids."""
    key = (language or "python").strip().lower()
    return _LANGUAGE_ALIASES.get(key, key)


def supported_languages() -> tuple[str, ...]:
    """Languages the declarative matcher can detect."""
    return tuple(MATCHER_LANGUAGES)


def _require_supported_language(language: str) -> str:
    normalized = normalize_language(language)
    if normalized not in MATCHER_LANGUAGES:
        raise ValueError(
            f"Detection is not supported for language {language!r}. "
            f"Supported languages: {', '.join(MATCHER_LANGUAGES)}"
        )
    return normalized


def _issue_from_structural(issue: dict[str, Any]) -> dict[str, Any]:
    location = issue.get("location") or {}
    line = location.get("line")
    identifier = issue.get("subcategory_id") or issue.get("category_id")
    return {
        "id": f"{identifier}:{line}",
        "rule_id": issue.get("rule_id"),
        "category_id": issue.get("category_id"),
        "category_name": issue.get("category_name"),
        "subcategory_id": issue.get("subcategory_id"),
        "subcategory_name": issue.get("subcategory_name"),
        "title": issue.get("pattern", ""),
        "line": line,
        "function": location.get("function"),
        "strategy": issue.get("strategy", ""),
        "example": issue.get("rewrite_hint", ""),
        "origin": "structural",
        "confidence": issue.get("confidence"),
        "guard_status": issue.get("guard_status"),
        "guards": issue.get("guards", []),
        "capture": issue.get("capture", {}),
        "evidence": issue.get("evidence", ""),
    }


def _issue_from_detection(detection: dict[str, Any]) -> dict[str, Any]:
    location = detection.get("location") or {}
    line = location.get("line")
    identifier = detection.get("subcategory_id") or detection.get("category_id")
    return {
        "id": f"{identifier}:{line}",
        "rule_id": None,
        "category_id": detection.get("category_id"),
        "category_name": detection.get("category_name"),
        "subcategory_id": detection.get("subcategory_id"),
        "subcategory_name": detection.get("subcategory_name"),
        "title": detection.get("description", ""),
        "line": line,
        "function": location.get("function"),
        "strategy": detection.get("suggestion", ""),
        "example": "",
        "origin": "pattern",
    }


def _detection_from_structural(issue: dict[str, Any]) -> dict[str, Any]:
    """Convert one matcher issue into the detector's detection shape.

    All matcher evidence is kept: canonical rule id, location, strategy,
    confidence, guard results, captures, rewrite hint and evidence strength.
    """
    location = {
        key: value
        for key, value in (issue.get("location") or {}).items()
        if value is not None
    }
    return {
        "rule_id": issue.get("rule_id"),
        "category_id": issue.get("category_id"),
        "category_name": issue.get("category_name"),
        "subcategory_id": issue.get("subcategory_id"),
        "subcategory_name": issue.get("subcategory_name"),
        "pattern": issue.get("pattern", ""),
        "location": location,
        "description": issue.get("pattern") or issue.get("strategy") or "",
        # OKEB has no severity field; keep a neutral display value and expose
        # the real evidence fields (confidence and guard status) separately.
        "severity": "medium",
        "suggestion": issue.get("strategy", ""),
        "strategy": issue.get("strategy", ""),
        "confidence": issue.get("confidence"),
        "guard_status": issue.get("guard_status"),
        "guards": issue.get("guards", []),
        "capture": issue.get("capture", {}),
        "rewrite_hint": issue.get("rewrite_hint", ""),
        "evidence": issue.get("evidence", ""),
        "evidence_strength": issue.get("evidence_strength", "static"),
        "preconditions": issue.get("preconditions", ""),
        "expected_benefit": issue.get("expected_benefit", ""),
        "fix_mode": issue.get("fix_mode", ""),
        "origin": "structural",
        "kb_rule_found": issue.get("kb_rule_found"),
    }


def structural_detections(
    source: str,
    filename: str = "<source>",
    language: str = "python",
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Run the declarative matcher and return detections plus failures."""
    normalized = _require_supported_language(language)
    report = identify_issues(source, filename, normalized)
    failures = list((report.get("summary") or {}).get("matcher_failures") or [])
    detections = [_detection_from_structural(raw) for raw in report["issues"]]
    return detections, failures


def collect_detections(
    source: str,
    filename: str = "<source>",
    language: str = "python",
    state: Any | None = None,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Merge matcher results and legacy pattern detections for detection APIs.

    Every structural finding is kept, including distinct rules on the same
    line. A legacy pattern detection is added only when no structural finding
    already covers the same subcategory on the same line.
    """
    normalized = _require_supported_language(language)
    detections, failures = structural_detections(source, filename, normalized)
    if state is None:
        state = parse_code(source, filename, normalized)

    seen = {
        (
            item.get("subcategory_id") or item.get("category_id"),
            (item.get("location") or {}).get("line"),
        )
        for item in detections
    }
    for detection in detect_smells(state, source, normalized):
        if detection.get("category_id") == "C0":
            failures.append(
                {
                    "matcher": "detector.rule",
                    "error": detection.get("description", "Detector rule failed"),
                }
            )
            continue
        key = (
            detection.get("subcategory_id") or detection.get("category_id"),
            (detection.get("location") or {}).get("line"),
        )
        if key in seen:
            continue
        seen.add(key)
        detections.append(detection)

    detections.sort(
        key=lambda item: (
            int((item.get("location") or {}).get("line") or 0),
            str(item.get("rule_id") or item.get("subcategory_id") or ""),
        )
    )
    return detections, failures


def collect_issues(
    source: str,
    filename: str = "<source>",
    language: str = "python",
    failures: list[dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    """Merge structural and pattern detections into one developer-facing list."""
    normalized = _require_supported_language(language)
    issues: list[dict[str, Any]] = []
    seen: set[tuple[str | None, int | None]] = set()

    report = identify_issues(source, filename, normalized)
    if failures is not None:
        failures.extend((report.get("summary") or {}).get("matcher_failures") or [])
    for raw in report["issues"]:
        issue = _issue_from_structural(raw)
        seen.add((issue["subcategory_id"], issue["line"]))
        issues.append(issue)

    state = parse_code(source, filename, normalized)
    for detection in detect_smells(state, source, normalized):
        if detection.get("category_id") == "C0":  # detector failure, not a smell
            if failures is not None:
                failures.append(
                    {
                        "matcher": "detector.rule",
                        "error": detection.get("description", "Detector rule failed"),
                    }
                )
            continue
        issue = _issue_from_detection(detection)
        key = (issue["subcategory_id"], issue["line"])
        if key in seen:
            continue
        seen.add(key)
        issues.append(issue)

    issues.sort(key=lambda item: (item["line"] or 0, str(item["id"])))
    return issues


def _render_issue(index: int, issue: dict[str, Any]) -> str:
    subcategory = issue.get("subcategory_id") or issue.get("category_id") or "issue"
    rule_id = issue.get("rule_id")
    identifier = f"{rule_id} ({subcategory})" if rule_id else subcategory
    name = issue.get("subcategory_name") or issue.get("category_name") or ""
    where = f"line {issue['line']}" if issue.get("line") else "unknown line"
    if issue.get("function"):
        where = f"{where}, in {issue['function']}()"

    lines = [f"{index}. [{identifier}] {name} ({where})"]
    if issue.get("title"):
        lines.append(f"   Issue: {issue['title']}")
    if issue.get("strategy"):
        lines.append(f"   Strategy: {issue['strategy']}")
    if issue.get("example"):
        lines.append(f"   Suggested rewrite: {issue['example']}")
    return "\n".join(lines)


def build_prompt(
    source: str,
    filename: str,
    language: str,
    issues: list[dict[str, Any]],
) -> str:
    """The prompt a developer copies into their own LLM."""
    if not issues:
        return ""

    rendered = "\n\n".join(
        _render_issue(index, issue) for index, issue in enumerate(issues, start=1)
    )
    return PROMPT_MANUAL_OPTIMIZATION.format(
        issues=rendered,
        filename=Path(filename).name,
        language=language,
        code=source,
    )


def analyze(
    source: str,
    filename: str = "file.py",
    language: str = "python",
) -> dict[str, Any]:
    """Everything the Analyze screen needs for one file."""
    normalized = _require_supported_language(language)
    failures: list[dict[str, Any]] = []
    issues = collect_issues(source, filename, normalized, failures=failures)
    return {
        "filename": Path(filename).name,
        "language": normalized,
        "line_count": len(source.splitlines()),
        "issue_count": len(issues),
        "issues": issues,
        "prompt": build_prompt(source, filename, normalized, issues),
        "matcher_failures": failures,
    }


__all__ = [
    "analyze",
    "build_prompt",
    "collect_detections",
    "collect_issues",
    "normalize_language",
    "structural_detections",
    "supported_languages",
]
