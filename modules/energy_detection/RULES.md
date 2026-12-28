# Declarative detection rules

`rules.yaml` defines the source patterns consumed by the energy matcher. Each
entry binds a canonical OKEB rule id to an ast-grep language and pattern, then
declares its output captures, rewrite hint, and guard checks. The matcher uses
Tree-sitter for guard evaluation and source locations; rule descriptions and
strategies continue to come from the unchanged `okeb.json` knowledge base.

Configured languages are `python`, `cpp`, and `javascript`. Adding a pattern
uses the following shape:

```yaml
- id: C4.S8.R1
  language: python
  pattern: |-
    if $CONDITION:
        $$$BODY
  captures:
    collection: {context: collection}
    operator: {context: operator}
  rewrite_hint: {context: rewrite_hint}
  requires:
    - {check: empty_container_condition}
  guards:
    - {name: truthiness_means_emptiness, check: passed}
```

Capture sources may refer to ast-grep metavariables, fixed values, derived
values, or values populated by a guard. Guards use the reusable checks in
`matcher.py`; failed guards can reject a candidate with `reject: true`, while
unresolved guards keep the finding at medium confidence. New languages also
need a Tree-sitter grammar dependency and a matching adapter in
`modules/code_understanding/adapters.py`. Patterns must not require a capture
that is absent from the matched syntax. For example, `C10.S4.R1` does not
require a loop iterable because C-style `for` loops and `while` loops have no
iterable expression.

## Guard architecture

Guard checks live in `modules/energy_detection/guards/`. The package is split
by concern: `base.py` (registry, `GuardContext`, `evaluate_guard`),
`composition.py` (`all_of`, `any_of`, `not`), and focused modules for
`captures`, `control`, `dataflow`, `objects`, `predicates`, `resources`, and
`generic`. Each guard is registered under a declarative `check` name and
returns one named `Guard` result, so composition never changes the output
shape. Reusable, language-independent guards live in `generic.py` and resolve
node types through `LanguageConcepts` from the adapter instead of hard-coded
Tree-sitter node names; examples include `capture_has_concept`,
`variable_mutated`, `value_escapes`, `call_is_constructor`,
`call_arguments_invariant`, `loop_exit`, and `preceding_assignment`.
`LanguageConcepts` is defined in `modules/code_understanding/adapters.py` and
populated for Python, C++, JavaScript, Java, and C.

## Configured coverage

`rules.yaml` currently has 324 executable patterns covering 132 canonical OKEB
rule IDs: 175 Python patterns, 67 C++ patterns, and 82 JavaScript patterns.

The OKEB knowledge base has two scopes:

- Original OKEB knowledge base: 160 rules (preserved as `okeb_original.json`).
- Active OASIS knowledge base: 135 supported rule IDs (`okeb.json`), of which
  132 are directly implemented and 3 are supported aliases.

Excluded rules (20 runtime-dependent, 5 profiling-dependent) are documented
in `EXCLUDED_OKEB_RULES.md`.
`IMPLEMENTED_RULE_IDS` is derived only from configured executable patterns.
The `/api/rules` response reports a `matcher_status` and reason for every OKEB
rule: `implemented`, `alias`, `requires_runtime_context`,
`requires_profiling`, or `not_implemented`. Rules that need workload evidence
or runtime profiling are not inferred from syntax, and static rules without a
validated pattern are explicitly excluded from matcher coverage. Some
implemented patterns carry unresolved guards when source alone cannot establish
a precondition; those findings remain medium-confidence candidates.

## Before/after comparison

Baseline semantic comparison: 450 results, 132 implemented rule IDs, 231 patterns.
Guard-name differences: 9 of 450 results have guard-name-only differences caused by
previously shadowed guard names (e.g. `unused_local_assignment`, `initialization_before_early_exit`).
All other fields (captures, rewrite_hint, guard_status, confidence, etc.) are identical.

## Detection integration

The declarative matcher is integrated into every detection path:

* `POST /api/detect` returns canonical rule ids, locations, strategies,
  confidence, guard results, captures, and evidence for Python, C++, and
  JavaScript.
* `POST /api/optimize` includes structural findings for the same three
  languages.
* `POST /api/rules/test` accepts a `language` field for `python`, `cpp`, or
  `javascript` (and aliases `c++` and `js`). `auto` uses the path and source.
* `POST /api/pipeline/run/stream` and `POST /api/candidates/generate` use the
  same detection merge in `_read_target()`, so Run Pipeline detects matcher
  findings and passes them to candidate generation in the existing detection
  shape.

The merge keeps every structural finding. A legacy pattern detection is added
only when no structural finding covers the same subcategory on the same line.
Distinct rules on the same statement are not removed. Matcher failures are
returned in `matcher_failures`; the Run Pipeline result uses
`stopped_reason: "matcher_failure"` when no findings exist and a rule failed.
Detection is available for `python`, `cpp`, and `javascript`; languages without
configured patterns return an explicit error instead of zero findings.

## Self-tests

`GET /api/rules/selftest` and `python -m modules.energy_detection.selftest`
run positive, negative, guard, and edge cases for all 132 configured rule IDs
(438 cases), plus overlap checks that ensure distinct rules are not suppressed.
Test examples include C-style and `while` loops for `C10.S4.R1` and self-only
methods for `C2.S2.R1`. A passing self-test means the rule was reported (or not
reported) as expected; it does not measure energy.