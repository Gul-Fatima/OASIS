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
`modules/code_understanding/adapters.py`.

`IMPLEMENTED_RULE_IDS` is derived only from configured executable patterns.
The `/api/rules` response reports a `matcher_status` and reason for every OKEB
rule: `implemented`, `alias`, `requires_runtime_context`,
`requires_profiling`, or `not_implemented`. Rules that need workload evidence
or runtime profiling are not inferred from syntax, and static rules without a
validated pattern are explicitly excluded from matcher coverage. Some
implemented patterns also carry unresolved guards when source alone cannot
establish a precondition; those findings remain medium-confidence candidates.

`POST /api/rules/test` accepts a `language` field (defaulting to `python`),
and the Analyze opportunities flow includes structural findings for the
configured languages.
