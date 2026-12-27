"""Reusable LangChain prompt templates for optimization and evaluation.

The templates receive every piece of context the existing manual prompts used
plus explicit fields for the rule id, detection evidence, source location and
recommended solution. Rule-specific guidance from the detection records is
passed through unchanged.
"""

from __future__ import annotations

from typing import Any

from langchain_core.prompts import ChatPromptTemplate

OPTIMIZATION_SYSTEM = (
    "You are an expert in energy-efficient software engineering. "
    "You produce ONLY valid code and structured responses that follow the "
    "requested schema. Never invent performance or energy measurements. "
    "Treat predicted benefits as unmeasured estimates."
)

OPTIMIZATION_PROMPT_TEMPLATE = ChatPromptTemplate.from_messages(
    [
        ("system", OPTIMIZATION_SYSTEM),
        (
            "human",
            """\
A code analysis detected OKEB energy inefficiencies. Generate optimization
candidates that address the detected issues while preserving EXACT functional
correctness.

Programming language: {language}

OKEB rule ID(s): {rule_id}
Inefficiency description: {inefficiency_description}
Detection evidence: {detection_evidence}
Source location: {source_location}
Recommended solution: {recommended_solution}

Relevant code context:
```
{code_context}
```

Complete original source code ({language}):
```{language}
{original_code}
```

Generate {num_candidates} genuinely different optimization candidates.

REQUIREMENTS:
- Address the specific OKEB inefficiency described above.
- Preserve the original program's functionality and behaviour for all valid inputs.
- Do NOT make unrelated code modifications.
- Do NOT change public function signatures or APIs.
- Do NOT add dependencies unless strictly necessary.
- Keep comments and docstrings unless the change requires otherwise.
- Explain the modifications made in each candidate.
- For each candidate, list its own concrete changes in changes_made as items
  with: smell_id, description, before, and after. The description must be
  specific to that candidate's modification. The before and after fields must
  be the exact relevant snippets from the original and optimized code. If the
  candidate makes no change, return an empty changes_made list.
- Identify potential correctness and performance risks.
- List trade-offs and validation requirements for each candidate.
- Do NOT invent performance or energy measurements. State expected benefits
  only as predictions or potential benefits.
- If no safe optimization is possible, return the original code unchanged
  with a clear explanation and set no_safe_optimization to true.
- Each candidate must contain: candidate_id, complete optimized source_code,
  explanation, changes_made, target_rule_ids, expected_performance_benefits,
  expected_energy_benefits, correctness_risks, trade_offs,
  validation_requirements, predicted_impact, and confidence.
""",
        ),
    ]
)

EVALUATION_PROMPT_TEMPLATE = ChatPromptTemplate.from_messages(
    [
        (
            "system",
            "You are a careful senior engineer reviewing an optimization "
            "candidate for an OKEB energy rule. You judge the code statically; "
            "you never claim measurements, verified correctness, or verified "
            "energy savings. Return only the requested structured output.",
        ),
        (
            "human",
            """\
Evaluate the following optimization candidate.

Programming language: {language}

OKEB rule ID(s): {rule_id}
Inefficiency description: {inefficiency_description}
Detection evidence: {detection_evidence}
Source location: {source_location}
Recommended solution: {recommended_solution}

Relevant code context:
```
{code_context}
```

Original source code ({language}):
```{language}
{original_code}
```

Candidate source code ({language}):
```{language}
{candidate_code}
```

Candidate explanation: {candidate_explanation}
Candidate targeted rule IDs: {candidate_target_rule_ids}
Candidate predicted benefits (unmeasured): {candidate_predicted_benefits}

Assess:
- whether the candidate addresses the targeted OKEB rule;
- whether the optimization is technically reasonable;
- whether the original functionality is likely preserved;
- readability and maintainability;
- potential performance benefits;
- potential energy-efficiency benefits;
- risks and trade-offs.

Return structured output with: addresses_target_rule,
technical_reasonableness (0..1), functionality_likely_preserved,
readability_maintainability (0..1), performance_benefit_potential,
energy_benefit_potential (low|medium|high|unknown), estimated_risk (0..1,
lower is safer), predicted_impact (low|medium|high|unknown), risks,
trade_offs, rationale, and recommendation. These are predictions only.
""",
        ),
    ]
)

CONTEXT_WINDOW_LINES = 12
MAX_CONTEXT_LINES = 120


def _as_text(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, str):
        return value.strip()
    if isinstance(value, (list, tuple)):
        return ", ".join(str(item) for item in value if str(item).strip())
    return str(value).strip()


def _detection_rule_id(detection: dict[str, Any]) -> str:
    return _as_text(
        detection.get("rule_id")
        or detection.get("subcategory_id")
        or detection.get("category_id")
    ) or "unknown"


def _detection_description(detection: dict[str, Any]) -> str:
    return _as_text(
        detection.get("description")
        or detection.get("pattern")
        or detection.get("title")
        or detection.get("inefficiency_description")
        or detection.get("subcategory_name")
    )


def _detection_evidence(detection: dict[str, Any]) -> str:
    parts: list[str] = []
    for key in ("evidence", "evidence_strength", "confidence", "guard_status", "pattern"):
        value = detection.get(key)
        if value not in (None, ""):
            parts.append(f"{key}={value}")
    if detection.get("capture"):
        parts.append(f"capture={detection['capture']}")
    return "; ".join(parts)


def _detection_location(detection: dict[str, Any]) -> tuple[str, int | None]:
    location = detection.get("location")
    if isinstance(location, dict):
        file_name = _as_text(location.get("file"))
        function = _as_text(location.get("function"))
        line = location.get("line")
        where = file_name or "source file"
        if function:
            where = f"{where}, function {function}"
        if line:
            where = f"{where}, line {line}"
        return where, line if isinstance(line, int) else None

    line = detection.get("line")
    return "source file", line if isinstance(line, int) else None


def _detection_solution(detection: dict[str, Any]) -> str:
    return _as_text(
        detection.get("strategy")
        or detection.get("suggestion")
        or detection.get("recommended_solution")
        or detection.get("rewrite_hint")
    )


def _code_context(source_code: str, lines: list[int]) -> str:
    source_lines = source_code.splitlines()
    if not source_lines:
        return ""

    selected: set[int] = set()
    for line in lines:
        start = max(1, line - CONTEXT_WINDOW_LINES)
        end = min(len(source_lines), line + CONTEXT_WINDOW_LINES)
        selected.update(range(start, end + 1))

    if not selected:
        selected = set(range(1, min(len(source_lines), MAX_CONTEXT_LINES) + 1))

    ordered = sorted(selected)[:MAX_CONTEXT_LINES]
    return "\n".join(
        f"{number:>4}: {source_lines[number - 1]}" for number in ordered
    )


def prepare_prompt_inputs(
    source_code: str,
    detections: list[dict[str, Any]],
    language: str,
    path: str = "<unknown>",
) -> dict[str, str]:
    """Build the template variables from OKEB detection records."""
    detections = [d for d in detections if isinstance(d, dict)]
    if not detections:
        detections = [{}]

    rule_ids: list[str] = []
    descriptions: list[str] = []
    evidences: list[str] = []
    locations: list[str] = []
    solutions: list[str] = []
    lines: list[int] = []

    for index, detection in enumerate(detections, start=1):
        rule_id = _detection_rule_id(detection)
        if rule_id not in rule_ids:
            rule_ids.append(rule_id)

        description = _detection_description(detection)
        if description:
            descriptions.append(
                description if len(detections) == 1 else f"{index}. {description}"
            )

        evidence = _detection_evidence(detection)
        if evidence:
            evidences.append(
                evidence if len(detections) == 1 else f"{index}. {evidence}"
            )

        where, line = _detection_location(detection)
        if where == "source file" and path:
            where = f"{path}, source file"
        if line is not None:
            lines.append(line)
        locations.append(
            f"{where}, line {line}" if line is not None and "line" not in where else where
        )

        solution = _detection_solution(detection)
        if solution:
            solutions.append(
                solution if len(detections) == 1 else f"{index}. {solution}"
            )

    return {
        "language": language or "python",
        "original_code": source_code,
        "rule_id": ", ".join(rule_ids) or "unknown",
        "inefficiency_description": "\n".join(descriptions)
        or "No detailed description was provided.",
        "detection_evidence": "\n".join(evidences) or "No structured evidence was provided.",
        "source_location": "\n".join(item for item in locations if item) or path,
        "recommended_solution": "\n".join(solutions)
        or "Apply the OKEB rule guidance if it is safe; otherwise keep the code unchanged.",
        "code_context": _code_context(source_code, lines) or source_code,
    }


__all__ = [
    "EVALUATION_PROMPT_TEMPLATE",
    "OPTIMIZATION_PROMPT_TEMPLATE",
    "OPTIMIZATION_SYSTEM",
    "prepare_prompt_inputs",
]
