# OKEB Cross-Language Coverage Report

## 1. Complete language coverage matrix (132 implemented OKEB rule IDs)

Note: Active OASIS knowledge base contains 135 supported rule IDs (132 directly implemented + 3 aliases). Original OKEB knowledge base: 160 rules.

Status values are per unique rule ID, not per detection pattern. Python has multiple patterns for several rules; the pattern counts are reported separately in Section 3.

| Rule ID | Rule description | Python | C++ | JavaScript | Justification for missing coverage |
|---|---|---|---|---|---|
| C1.S1.R1 | Unreachable statements | Implemented | Implemented | Implemented | Implemented for all three languages. |
| C1.S1.R2 | Unused computation | Implemented | Implemented | Implemented | Implemented for all three languages. |
| C1.S1.R3 | Redundant branch or feature path | Implemented | Implemented | Implemented | Implemented for all three languages. |
| C1.S2.R1 | Overwritten assignment | Implemented | Implemented | Implemented | Implemented for all three languages. |
| C1.S2.R2 | Redundant copy assignment | Implemented | Missing | Missing | cpp: Not implemented in this phase: rule uses a Python-specific API/semantics or Python-AST guard (Python assignment-chain guard).; javascript: Not implemented in this phase: rule uses a Python-specific API/semantics or Python-AST guard (Python assignment-chain guard). |
| C1.S2.R3 | Repeated assignment of an unchanged value | Implemented | Implemented | Implemented | Implemented for all three languages. |
| C1.S3.R1 | Constant conditional | Implemented | Implemented | Implemented | Implemented for all three languages. |
| C1.S3.R2 | Identical branch bodies | Implemented | Implemented | Implemented | Implemented for all three languages. |
| C1.S3.R3 | Redundant loop condition | Implemented | Implemented | Implemented | Implemented for all three languages. |
| C1.S4.R1 | Repeated identical expression | Implemented | Implemented | Implemented | Implemented for all three languages. |
| C1.S5.R1 | Discarded arithmetic result | Implemented | Implemented | Implemented | Implemented for all three languages. |
| C1.S5.R2 | Unused object or temporary result | Implemented | Missing | Implemented | cpp: Applicable but missing: existing guard is Python-AST-specific or pattern translation was not validated in this phase. |
| C1.S5.R3 | Unused transformation output | Implemented | Missing | Implemented | cpp: Applicable but missing: existing guard is Python-AST-specific or pattern translation was not validated in this phase. |
| C1.S6.R1 | Initial value is overwritten | Implemented | Implemented | Implemented | Implemented for all three languages. |
| C1.S6.R2 | Eager initialization of an expensive value | Implemented | Missing | Missing | cpp: Not implemented in this phase: rule uses a Python-specific API/semantics or Python-AST guard (Python function/early-return guard).; javascript: Not implemented in this phase: rule uses a Python-specific API/semantics or Python-AST guard (Python function/early-return guard). |
| C1.S6.R3 | Repeated reset before use | Implemented | Implemented | Implemented | Implemented for all three languages. |
| C1.S7.R1 | Single-use temporary | Implemented | Implemented | Implemented | Implemented for all three languages. |
| C1.S7.R2 | Pass-through variable | Implemented | Missing | Missing | cpp: Not implemented in this phase: rule uses a Python-specific API/semantics or Python-AST guard (Python pass-through return guard).; javascript: Not implemented in this phase: rule uses a Python-specific API/semantics or Python-AST guard (Python pass-through return guard). |
| C1.S8.R1 | Explicit garbage-collection requests | Implemented | Missing | Missing | cpp: Not implemented in this phase: rule uses a Python-specific API/semantics or Python-AST guard (Python gc.collect() API).; javascript: Not implemented in this phase: rule uses a Python-specific API/semantics or Python-AST guard (Python gc.collect() API). |
| C10.S1.R1 | Manual implementation of an operation available in an optimized library | Implemented | Missing | Missing | cpp: Not implemented in this phase: rule uses a Python-specific API/semantics or Python-AST guard (Python loop/append sum idiom).; javascript: Not implemented in this phase: rule uses a Python-specific API/semantics or Python-AST guard (Python loop/append sum idiom). |
| C10.S2.R1 | Inefficient choice of language primitive | Implemented | Missing | Missing | cpp: Not implemented in this phase: rule uses a Python-specific API/semantics or Python-AST guard (Python re.match() API).; javascript: Not implemented in this phase: rule uses a Python-specific API/semantics or Python-AST guard (Python re.match() API). |
| C10.S3.R1 | Element-by-element numerical processing instead of vectorization | Implemented | Missing | Missing | cpp: Not implemented in this phase: rule uses a Python-specific API/semantics or Python-AST guard (Python list append vectorization idiom).; javascript: Not implemented in this phase: rule uses a Python-specific API/semantics or Python-AST guard (Python list append vectorization idiom). |
| C10.S3.R2 | Repeated scalar operations instead of optimized bulk computation | Implemented | Missing | Missing | cpp: Not implemented in this phase: rule uses a Python-specific API/semantics or Python-AST guard (Python nested range()/subscript idiom).; javascript: Not implemented in this phase: rule uses a Python-specific API/semantics or Python-AST guard (Python nested range()/subscript idiom). |
| C10.S4.R1 | Repeated immutable-string concatenation inside loops | Implemented | Implemented | Implemented | Implemented for all three languages. |
| C10.S5.R1 | Repeated global or attribute lookup in performance-critical loops | Implemented | Missing | Missing | cpp: Not implemented in this phase: rule uses a Python-specific API/semantics or Python-AST guard (Python module-global lookup guard).; javascript: Not implemented in this phase: rule uses a Python-specific API/semantics or Python-AST guard (Python module-global lookup guard). |
| C10.S6.R1 | Expensive overloaded operators creating intermediate objects | Missing | Implemented | Missing | python: C++ overloaded-operator temporary-object rule; operator model differs in Python/JavaScript.; javascript: C++ overloaded-operator temporary-object rule; operator model differs in Python/JavaScript. |
| C11.S4.R1 | Synchronous I/O blocks the main thread or event loop | Implemented | Missing | Implemented | cpp: Synchronous main-thread event-loop blocking is a Python/JavaScript runtime concern; C++ uses threads/async separately. |
| C11.S4.R3 | Main thread waits synchronously for a background task | Implemented | Missing | Missing | cpp: Not implemented in this phase: rule uses a Python-specific API/semantics or Python-AST guard (Python thread/future blocking APIs).; javascript: Not implemented in this phase: rule uses a Python-specific API/semantics or Python-AST guard (Python thread/future blocking APIs). |
| C12.S1.R1 | Inefficient large-stride traversal | Implemented | Missing | Missing | cpp: Not implemented in this phase: rule uses a Python-specific API/semantics or Python-AST guard (Python nested range() matrix traversal idiom).; javascript: Not implemented in this phase: rule uses a Python-specific API/semantics or Python-AST guard (Python nested range() matrix traversal idiom). |
| C2.S1.R1 | Redundant function or method delegation | Implemented | Implemented | Implemented | Implemented for all three languages. |
| C2.S2.R1 | Instance method unnecessarily used for an instance-independent operation | Implemented | Missing | Missing | cpp: Not implemented in this phase: rule uses a Python-specific API/semantics or Python-AST guard (Python self/instance-method semantics and guard).; javascript: Not implemented in this phase: rule uses a Python-specific API/semantics or Python-AST guard (Python self/instance-method semantics and guard). |
| C2.S2.R2 | Stateless utility operation unnecessarily implemented as an instance method | Implemented | Missing | Missing | cpp: Not implemented in this phase: rule uses a Python-specific API/semantics or Python-AST guard (Python class/self semantics and guard).; javascript: Not implemented in this phase: rule uses a Python-specific API/semantics or Python-AST guard (Python class/self semantics and guard). |
| C3.S1.R1 | Index-based iteration | Implemented | Implemented | Implemented | Implemented for all three languages. |
| C3.S1.R2 | Repeated list appending | Implemented | Implemented | Implemented | Implemented for all three languages. |
| C3.S1.R3 | Redundant dictionary key access | Implemented | Missing | Implemented | cpp: Applicable but missing: existing guard is Python-AST-specific or pattern translation was not validated in this phase. |
| C3.S1.R4 | Inefficient reduction | Implemented | Implemented | Implemented | Implemented for all three languages. |
| C3.S2.R1 | Repeated loop-bound calculation | Implemented | Implemented | Implemented | Implemented for all three languages. |
| C3.S2.R2 | Loop-invariant expression | Implemented | Missing | Missing | cpp: Not implemented in this phase: rule uses a Python-specific API/semantics or Python-AST guard (Python sorted()/loop guard).; javascript: Not implemented in this phase: rule uses a Python-specific API/semantics or Python-AST guard (Python sorted()/loop guard). |
| C3.S2.R3 | Repeated configuration lookup | Implemented | Implemented | Implemented | Implemented for all three languages. |
| C3.S2.R4 | Multiple passes over the same collection | Implemented | Implemented | Implemented | Implemented for all three languages. |
| C3.S3.R1 | Repeated regular-expression compilation | Missing | Implemented | Implemented | python: Python re.compile coverage already exists under C8.S2.R1; duplicate pattern avoided. |
| C3.S3.R2 | Repeated container allocation | Implemented | Missing | Missing | cpp: Not implemented in this phase: rule uses a Python-specific API/semantics or Python-AST guard (Python list-literal allocation pattern).; javascript: Not implemented in this phase: rule uses a Python-specific API/semantics or Python-AST guard (Python list-literal allocation pattern). |
| C3.S3.R3 | Repeated helper creation | Implemented | Missing | Missing | cpp: Not implemented in this phase: rule uses a Python-specific API/semantics or Python-AST guard (Python nested function/closure semantics).; javascript: Not implemented in this phase: rule uses a Python-specific API/semantics or Python-AST guard (Python nested function/closure semantics). |
| C3.S3.R4 | Repeated resource acquisition | Implemented | Missing | Missing | cpp: Not implemented in this phase: rule uses a Python-specific API/semantics or Python-AST guard (Python with open() resource API).; javascript: Not implemented in this phase: rule uses a Python-specific API/semantics or Python-AST guard (Python with open() resource API). |
| C3.S4.R1 | Repeated membership scans | Implemented | Missing | Missing | cpp: Not implemented in this phase: rule uses a Python-specific API/semantics or Python-AST guard (Python membership-in-nested-loop pattern).; javascript: Not implemented in this phase: rule uses a Python-specific API/semantics or Python-AST guard (Python membership-in-nested-loop pattern). |
| C3.S4.R2 | Repeated linear search by key | Implemented | Implemented | Implemented | Implemented for all three languages. |
| C3.S4.R3 | Duplicate pair comparisons | Implemented | Missing | Missing | cpp: Not implemented in this phase: rule uses a Python-specific API/semantics or Python-AST guard (Python pairwise loop pattern).; javascript: Not implemented in this phase: rule uses a Python-specific API/semantics or Python-AST guard (Python pairwise loop pattern). |
| C3.S4.R4 | Repeated nested joins or filters | Implemented | Implemented | Implemented | Implemented for all three languages. |
| C3.S5.R1 | Search continues after a match | Implemented | Implemented | Implemented | Implemented for all three languages. |
| C3.S5.R2 | Full Boolean scan | Implemented | Missing | Missing | cpp: Applicable but missing: existing guard is Python-AST-specific or pattern translation was not validated in this phase.; javascript: Applicable but missing: existing guard is Python-AST-specific or JavaScript semantics need separate validation. |
| C3.S5.R3 | Validation continues after failure | Implemented | Implemented | Implemented | Implemented for all three languages. |
| C3.S5.R4 | Missing conclusive termination | Implemented | Implemented | Implemented | Implemented for all three languages. |
| C3.S6.R1 | Full processing for partial output | Implemented | Missing | Implemented | cpp: Applicable but missing: existing guard is Python-AST-specific or pattern translation was not validated in this phase. |
| C3.S6.R2 | Full sorting for an extreme value | Implemented | Missing | Missing | cpp: Not implemented in this phase: rule uses a Python-specific API/semantics or Python-AST guard (Python sorted() reduction idiom).; javascript: Not implemented in this phase: rule uses a Python-specific API/semantics or Python-AST guard (Python sorted() reduction idiom). |
| C3.S6.R3 | Filtering after bulk retrieval | Implemented | Missing | Missing | cpp: Not implemented in this phase: rule uses a Python-specific API/semantics or Python-AST guard (Python cursor.fetchall() filter idiom).; javascript: Not implemented in this phase: rule uses a Python-specific API/semantics or Python-AST guard (Python cursor.fetchall() filter idiom). |
| C3.S6.R4 | Full sorting for top-k results | Implemented | Missing | Missing | cpp: Not implemented in this phase: rule uses a Python-specific API/semantics or Python-AST guard (Python sorted()[:limit] slicing).; javascript: Not implemented in this phase: rule uses a Python-specific API/semantics or Python-AST guard (Python sorted()[:limit] slicing). |
| C3.S7.R1 | Removing items during list iteration | Implemented | Implemented | Implemented | Implemented for all three languages. |
| C3.S7.R2 | Unsafe collection mutation | Implemented | Missing | Missing | cpp: Not implemented in this phase: rule uses a Python-specific API/semantics or Python-AST guard (Python del mapping[key] syntax).; javascript: Not implemented in this phase: rule uses a Python-specific API/semantics or Python-AST guard (Python del mapping[key] syntax). |
| C3.S7.R3 | Repeated resizing during iteration | Implemented | Implemented | Implemented | Implemented for all three languages. |
| C3.S7.R4 | Missing loop progress or termination | Implemented | Missing | Missing | cpp: Not implemented in this phase: rule uses a Python-specific API/semantics or Python-AST guard (Python loop-condition update guard).; javascript: Not implemented in this phase: rule uses a Python-specific API/semantics or Python-AST guard (Python loop-condition update guard). |
| C4.S1.R1 | Expensive condition first | Implemented | Missing | Missing | cpp: Not implemented in this phase: rule uses a Python-specific API/semantics or Python-AST guard (Python boolean short-circuit guard).; javascript: Not implemented in this phase: rule uses a Python-specific API/semantics or Python-AST guard (Python boolean short-circuit guard). |
| C4.S1.R2 | Non-short-circuit Boolean operators | Implemented | Missing | Missing | cpp: Applicable but missing: existing guard is Python-AST-specific or pattern translation was not validated in this phase.; javascript: Applicable but missing: existing guard is Python-AST-specific or JavaScript semantics need separate validation. |
| C4.S1.R3 | Poor predicate ordering | Implemented | Missing | Missing | cpp: Not implemented in this phase: rule uses a Python-specific API/semantics or Python-AST guard (Python predicate-order guard).; javascript: Not implemented in this phase: rule uses a Python-specific API/semantics or Python-AST guard (Python predicate-order guard). |
| C4.S2.R2 | Repeated condition evaluation | Implemented | Implemented | Implemented | Implemented for all three languages. |
| C4.S2.R3 | Redundant conditional checks | Implemented | Implemented | Implemented | Implemented for all three languages. |
| C4.S3.R1 | Deep conditional nesting | Implemented | Implemented | Implemented | Implemented for all three languages. |
| C4.S3.R2 | Repeated conditional dispatch | Implemented | Implemented | Implemented | Implemented for all three languages. |
| C4.S3.R3 | Complex conditional expression | Implemented | Implemented | Implemented | Implemented for all three languages. |
| C4.S4.R1 | Missing else-if chain | Implemented | Missing | Missing | cpp: Applicable but missing: existing guard is Python-AST-specific or pattern translation was not validated in this phase.; javascript: Applicable but missing: existing guard is Python-AST-specific or JavaScript semantics need separate validation. |
| C4.S4.R2 | Repeated discriminator checks | Implemented | Implemented | Implemented | Implemented for all three languages. |
| C4.S4.R3 | Missing fallback handling | Implemented | Missing | Missing | cpp: Not implemented in this phase: rule uses a Python-specific API/semantics or Python-AST guard (Python if/return chain guard).; javascript: Not implemented in this phase: rule uses a Python-specific API/semantics or Python-AST guard (Python if/return chain guard). |
| C4.S5.R1 | Repeated type checks in loops | Implemented | Missing | Implemented | cpp: Applicable but missing: existing guard is Python-AST-specific or pattern translation was not validated in this phase. |
| C4.S5.R2 | Type-based conditional dispatch | Implemented | Missing | Implemented | cpp: Applicable but missing: existing guard is Python-AST-specific or pattern translation was not validated in this phase. |
| C4.S5.R3 | Expensive type introspection | Implemented | Missing | Missing | cpp: Not implemented in this phase: rule uses a Python-specific API/semantics or Python-AST guard (Python type().__name__/__class__ introspection).; javascript: Not implemented in this phase: rule uses a Python-specific API/semantics or Python-AST guard (Python type().__name__/__class__ introspection). |
| C4.S6.R1 | Exceptions for expected lookup outcomes | Implemented | Missing | Missing | cpp: Not implemented in this phase: rule uses a Python-specific API/semantics or Python-AST guard (Python KeyError/try-body guard).; javascript: Not implemented in this phase: rule uses a Python-specific API/semantics or Python-AST guard (Python KeyError/try-body guard). |
| C4.S6.R2 | Exceptions for routine validation | Implemented | Missing | Missing | cpp: Not implemented in this phase: rule uses a Python-specific API/semantics or Python-AST guard (Python exception routine-validation guard).; javascript: Not implemented in this phase: rule uses a Python-specific API/semantics or Python-AST guard (Python exception routine-validation guard). |
| C4.S6.R3 | Exceptions for loop control | Implemented | Missing | Missing | cpp: Not implemented in this phase: rule uses a Python-specific API/semantics or Python-AST guard (Python StopIteration/next() idiom).; javascript: Not implemented in this phase: rule uses a Python-specific API/semantics or Python-AST guard (Python StopIteration/next() idiom). |
| C4.S7.R1 | Missing empty-input fast path | Implemented | Missing | Missing | cpp: Not implemented in this phase: rule uses a Python-specific API/semantics or Python-AST guard (Python function/early-exit guard).; javascript: Not implemented in this phase: rule uses a Python-specific API/semantics or Python-AST guard (Python function/early-exit guard). |
| C4.S7.R2 | Missing trivial-case fast path | Implemented | Missing | Missing | cpp: Not implemented in this phase: rule uses a Python-specific API/semantics or Python-AST guard (Python function/loop fast-path guard).; javascript: Not implemented in this phase: rule uses a Python-specific API/semantics or Python-AST guard (Python function/loop fast-path guard). |
| C4.S7.R3 | Missing inexpensive pre-check | Implemented | Missing | Missing | cpp: Not implemented in this phase: rule uses a Python-specific API/semantics or Python-AST guard (Python None-check ordering guard).; javascript: Not implemented in this phase: rule uses a Python-specific API/semantics or Python-AST guard (Python None-check ordering guard). |
| C4.S8.R1 | Non-idiomatic emptiness check | Implemented | Implemented | Missing | javascript: Applicable but missing: existing guard is Python-AST-specific or JavaScript semantics need separate validation. |
| C4.S8.R2 | Unchained comparisons | Implemented | Missing | Missing | cpp: Not implemented in this phase: rule uses a Python-specific API/semantics or Python-AST guard (Python chained comparisons).; javascript: Not implemented in this phase: rule uses a Python-specific API/semantics or Python-AST guard (Python chained comparisons). |
| C4.S8.R3 | Incorrect floating-point comparison | Implemented | Implemented | Implemented | Implemented for all three languages. |
| C5.S1.R1 | Inefficient linear-search structure for frequent membership tests | Implemented | Missing | Missing | cpp: Not implemented in this phase: rule uses a Python-specific API/semantics or Python-AST guard (Python list membership guard).; javascript: Not implemented in this phase: rule uses a Python-specific API/semantics or Python-AST guard (Python list membership guard). |
| C5.S2.R1 | Missing auxiliary lookup index | Implemented | Missing | Missing | cpp: Not implemented in this phase: rule uses a Python-specific API/semantics or Python-AST guard (Python repeated-scan guard).; javascript: Not implemented in this phase: rule uses a Python-specific API/semantics or Python-AST guard (Python repeated-scan guard). |
| C5.S4.R1 | Unnecessary intermediate collection materialization | Implemented | Missing | Missing | cpp: Not implemented in this phase: rule uses a Python-specific API/semantics or Python-AST guard (Python list-comprehension syntax).; javascript: Not implemented in this phase: rule uses a Python-specific API/semantics or Python-AST guard (Python list-comprehension syntax). |
| C6.S1.R1 | Repeated allocation of short-lived objects | Implemented | Missing | Missing | cpp: Not implemented in this phase: rule uses a Python-specific API/semantics or Python-AST guard (Python loop-invariant allocation guard).; javascript: Not implemented in this phase: rule uses a Python-specific API/semantics or Python-AST guard (Python loop-invariant allocation guard). |
| C6.S1.R2 | Duplicate immutable objects | Implemented | Missing | Missing | cpp: Not implemented in this phase: rule uses a Python-specific API/semantics or Python-AST guard (Python duplicate-string guard).; javascript: Not implemented in this phase: rule uses a Python-specific API/semantics or Python-AST guard (Python duplicate-string guard). |
| C6.S1.R3 | Heavyweight objects used for simple data | Implemented | Missing | Missing | cpp: Not implemented in this phase: rule uses a Python-specific API/semantics or Python-AST guard (Python class data-container guard).; javascript: Not implemented in this phase: rule uses a Python-specific API/semantics or Python-AST guard (Python class data-container guard). |
| C6.S2.R1 | Collection copied despite being used only for reading | Implemented | Missing | Missing | cpp: Not implemented in this phase: rule uses a Python-specific API/semantics or Python-AST guard (Python list() snapshot idiom).; javascript: Not implemented in this phase: rule uses a Python-specific API/semantics or Python-AST guard (Python list() snapshot idiom). |
| C6.S2.R2 | Unnecessary intermediate copies | Implemented | Missing | Missing | cpp: Not implemented in this phase: rule uses a Python-specific API/semantics or Python-AST guard (Python nested list() idiom).; javascript: Not implemented in this phase: rule uses a Python-specific API/semantics or Python-AST guard (Python nested list() idiom). |
| C6.S2.R3 | Manual element-by-element copying | Implemented | Missing | Missing | cpp: Not implemented in this phase: rule uses a Python-specific API/semantics or Python-AST guard (Python append copy-loop idiom).; javascript: Not implemented in this phase: rule uses a Python-specific API/semantics or Python-AST guard (Python append copy-loop idiom). |
| C6.S3.R1 | Eager construction of an entire sequence | Implemented | Missing | Missing | cpp: Not implemented in this phase: rule uses a Python-specific API/semantics or Python-AST guard (Python list-comprehension syntax).; javascript: Not implemented in this phase: rule uses a Python-specific API/semantics or Python-AST guard (Python list-comprehension syntax). |
| C6.S3.R2 | Unnecessary conversion of an iterable to a list | Implemented | Missing | Missing | cpp: Not implemented in this phase: rule uses a Python-specific API/semantics or Python-AST guard (Python list() materialization idiom).; javascript: Not implemented in this phase: rule uses a Python-specific API/semantics or Python-AST guard (Python list() materialization idiom). |
| C6.S3.R3 | Entire file loaded into memory | Implemented | Missing | Implemented | cpp: Applicable but missing: existing guard is Python-AST-specific or pattern translation was not validated in this phase. |
| C6.S4.R1 | Full objects retained when only identifiers are needed | Implemented | Implemented | Implemented | Implemented for all three languages. |
| C6.S4.R2 | Obsolete references remain reachable | Implemented | Missing | Missing | cpp: Not implemented in this phase: rule uses a Python-specific API/semantics or Python-AST guard (Python cache-eviction guard).; javascript: Not implemented in this phase: rule uses a Python-specific API/semantics or Python-AST guard (Python cache-eviction guard). |
| C6.S4.R3 | Large representations retained unnecessarily | Implemented | Missing | Missing | cpp: Not implemented in this phase: rule uses a Python-specific API/semantics or Python-AST guard (Python requests/text-response idiom).; javascript: Not implemented in this phase: rule uses a Python-specific API/semantics or Python-AST guard (Python requests/text-response idiom). |
| C6.S5.R2 | Excessive pre-allocation | Implemented | Implemented | Implemented | Implemented for all three languages. |
| C6.S5.R3 | Repeated buffer allocation | Implemented | Missing | Implemented | cpp: Applicable but missing: existing guard is Python-AST-specific or pattern translation was not validated in this phase. |
| C6.S6.R1 | Resource is not released on every execution path | Implemented | Missing | Missing | cpp: Not implemented in this phase: rule uses a Python-specific API/semantics or Python-AST guard (Python open() resource API).; javascript: Not implemented in this phase: rule uses a Python-specific API/semantics or Python-AST guard (Python open() resource API). |
| C6.S6.R2 | Resource remains open after use | Implemented | Missing | Missing | cpp: Not implemented in this phase: rule uses a Python-specific API/semantics or Python-AST guard (Python open() resource API).; javascript: Not implemented in this phase: rule uses a Python-specific API/semantics or Python-AST guard (Python open() resource API). |
| C6.S6.R3 | Repeated resource acquisition without release | Implemented | Missing | Missing | cpp: Not implemented in this phase: rule uses a Python-specific API/semantics or Python-AST guard (Python open() resource API).; javascript: Not implemented in this phase: rule uses a Python-specific API/semantics or Python-AST guard (Python open() resource API). |
| C6.S7.R1 | Mutable state accumulates between calls | Implemented | Missing | Missing | cpp: Not implemented in this phase: rule uses a Python-specific API/semantics or Python-AST guard (Python mutable default argument semantics).; javascript: Not implemented in this phase: rule uses a Python-specific API/semantics or Python-AST guard (Python mutable default argument semantics). |
| C6.S7.R2 | Shared mutable state has an unclear lifetime | Implemented | Missing | Missing | cpp: Not implemented in this phase: rule uses a Python-specific API/semantics or Python-AST guard (Python global statement semantics).; javascript: Not implemented in this phase: rule uses a Python-specific API/semantics or Python-AST guard (Python global statement semantics). |
| C7.S1.R1 | Suboptimal algorithm choice | Implemented | Implemented | Implemented | Implemented for all three languages. |
| C7.S1.R2 | Inefficient sorting algorithm | Implemented | Missing | Missing | cpp: Not implemented in this phase: rule uses a Python-specific API/semantics or Python-AST guard (Python sort-loop guard).; javascript: Not implemented in this phase: rule uses a Python-specific API/semantics or Python-AST guard (Python sort-loop guard). |
| C7.S1.R3 | Linear search in a sorted collection | Implemented | Missing | Missing | cpp: Not implemented in this phase: rule uses a Python-specific API/semantics or Python-AST guard (Python sorted-loop guard).; javascript: Not implemented in this phase: rule uses a Python-specific API/semantics or Python-AST guard (Python sorted-loop guard). |
| C7.S2.R1 | Unpruned search space | Implemented | Missing | Missing | cpp: Not implemented in this phase: rule uses a Python-specific API/semantics or Python-AST guard (Python pruning-guard analysis).; javascript: Not implemented in this phase: rule uses a Python-specific API/semantics or Python-AST guard (Python pruning-guard analysis). |
| C7.S2.R2 | Repeated subproblem computation | Implemented | Missing | Missing | cpp: Not implemented in this phase: rule uses a Python-specific API/semantics or Python-AST guard (Python recursion syntax and guard).; javascript: Not implemented in this phase: rule uses a Python-specific API/semantics or Python-AST guard (Python recursion syntax and guard). |
| C7.S2.R3 | Unnecessary full-data processing | Implemented | Missing | Missing | cpp: Not implemented in this phase: rule uses a Python-specific API/semantics or Python-AST guard (Python sorted() API).; javascript: Not implemented in this phase: rule uses a Python-specific API/semantics or Python-AST guard (Python sorted() API). |
| C7.S3.R1 | Recursive linear processing | Implemented | Missing | Missing | cpp: Not implemented in this phase: rule uses a Python-specific API/semantics or Python-AST guard (Python slice syntax).; javascript: Not implemented in this phase: rule uses a Python-specific API/semantics or Python-AST guard (Python slice syntax). |
| C7.S3.R2 | Deep recursive traversal | Implemented | Missing | Missing | cpp: Not implemented in this phase: rule uses a Python-specific API/semantics or Python-AST guard (Python attribute traversal idiom).; javascript: Not implemented in this phase: rule uses a Python-specific API/semantics or Python-AST guard (Python attribute traversal idiom). |
| C7.S3.R3 | Repeated recursive recomputation | Implemented | Missing | Missing | cpp: Not implemented in this phase: rule uses a Python-specific API/semantics or Python-AST guard (Python recursion syntax and guard).; javascript: Not implemented in this phase: rule uses a Python-specific API/semantics or Python-AST guard (Python recursion syntax and guard). |
| C7.S4.R1 | Expensive operation before filtering | Implemented | Missing | Missing | cpp: Not implemented in this phase: rule uses a Python-specific API/semantics or Python-AST guard (Python list(filter(...)) idiom).; javascript: Not implemented in this phase: rule uses a Python-specific API/semantics or Python-AST guard (Python list(filter(...)) idiom). |
| C7.S4.R3 | Expensive validation after transformation | Implemented | Missing | Missing | cpp: Not implemented in this phase: rule uses a Python-specific API/semantics or Python-AST guard (Python json.loads() API).; javascript: Not implemented in this phase: rule uses a Python-specific API/semantics or Python-AST guard (Python json.loads() API). |
| C7.S5.R1 | Algebraically unsimplified expression | Implemented | Missing | Missing | cpp: Not implemented in this phase: rule uses a Python-specific API/semantics or Python-AST guard (Python identity-expression pattern (guard only unresolved)).; javascript: Not implemented in this phase: rule uses a Python-specific API/semantics or Python-AST guard (Python identity-expression pattern (guard only unresolved)). |
| C7.S5.R2 | General-purpose processing for simple cases | Implemented | Missing | Missing | cpp: Not implemented in this phase: rule uses a Python-specific API/semantics or Python-AST guard (Python copy.deepcopy() API).; javascript: Not implemented in this phase: rule uses a Python-specific API/semantics or Python-AST guard (Python copy.deepcopy() API). |
| C7.S5.R3 | Expensive matching without simplification | Implemented | Missing | Missing | cpp: Not implemented in this phase: rule uses a Python-specific API/semantics or Python-AST guard (Python regex API).; javascript: Not implemented in this phase: rule uses a Python-specific API/semantics or Python-AST guard (Python regex API). |
| C8.S1.R1 | Missing memoization cache | Implemented | Missing | Missing | cpp: Not implemented in this phase: rule uses a Python-specific API/semantics or Python-AST guard (Python recursion/memoization guard).; javascript: Not implemented in this phase: rule uses a Python-specific API/semantics or Python-AST guard (Python recursion/memoization guard). |
| C8.S1.R3 | Missing reuse of overlapping subproblems | Implemented | Missing | Missing | cpp: Not implemented in this phase: rule uses a Python-specific API/semantics or Python-AST guard (Python function-call duplication guard).; javascript: Not implemented in this phase: rule uses a Python-specific API/semantics or Python-AST guard (Python function-call duplication guard). |
| C8.S2.R1 | Repeated regular-expression preparation | Implemented | Missing | Missing | cpp: Not implemented in this phase: rule uses a Python-specific API/semantics or Python-AST guard (Python re.compile() API).; javascript: Not implemented in this phase: rule uses a Python-specific API/semantics or Python-AST guard (Python re.compile() API). |
| C8.S2.R3 | Repeated statement or template preparation | Implemented | Missing | Missing | cpp: Not implemented in this phase: rule uses a Python-specific API/semantics or Python-AST guard (Python cursor.execute() SQL API).; javascript: Not implemented in this phase: rule uses a Python-specific API/semantics or Python-AST guard (Python cursor.execute() SQL API). |
| C8.S3.R1 | Repeated chained attribute lookup | Implemented | Missing | Missing | cpp: Not implemented in this phase: rule uses a Python-specific API/semantics or Python-AST guard (Python attribute-chain guard).; javascript: Not implemented in this phase: rule uses a Python-specific API/semantics or Python-AST guard (Python attribute-chain guard). |
| C8.S4.R3 | Repeated file or resource loading | Implemented | Missing | Missing | cpp: Not implemented in this phase: rule uses a Python-specific API/semantics or Python-AST guard (Python file/HTTP resource APIs).; javascript: Not implemented in this phase: rule uses a Python-specific API/semantics or Python-AST guard (Python file/HTTP resource APIs). |
| C9.S1.R1 | Fragmented database write operations | Implemented | Missing | Missing | cpp: Not implemented in this phase: rule uses a Python-specific API/semantics or Python-AST guard (Python database cursor API).; javascript: Not implemented in this phase: rule uses a Python-specific API/semantics or Python-AST guard (Python database cursor API). |
| C9.S1.R2 | Excessive small file-write operations | Implemented | Missing | Missing | cpp: Not implemented in this phase: rule uses a Python-specific API/semantics or Python-AST guard (Python file.write() API).; javascript: Not implemented in this phase: rule uses a Python-specific API/semantics or Python-AST guard (Python file.write() API). |
| C9.S2.R1 | Retrieving unnecessary database columns | Implemented | Missing | Missing | cpp: Not implemented in this phase: rule uses a Python-specific API/semantics or Python-AST guard (Python SQL cursor API).; javascript: Not implemented in this phase: rule uses a Python-specific API/semantics or Python-AST guard (Python SQL cursor API). |
| C9.S2.R2 | Retrieving an entire dataset when only a limited result is required | Implemented | Missing | Missing | cpp: Not implemented in this phase: rule uses a Python-specific API/semantics or Python-AST guard (Python cursor.fetchall() API).; javascript: Not implemented in this phase: rule uses a Python-specific API/semantics or Python-AST guard (Python cursor.fetchall() API). |
| C9.S3.R1 | N+1 database query anti-pattern | Implemented | Missing | Missing | cpp: Not implemented in this phase: rule uses a Python-specific API/semantics or Python-AST guard (Python database cursor API).; javascript: Not implemented in this phase: rule uses a Python-specific API/semantics or Python-AST guard (Python database cursor API). |
| C9.S4.R1 | Unnecessary Cartesian products during query execution | Implemented | Missing | Missing | cpp: Not implemented in this phase: rule uses a Python-specific API/semantics or Python-AST guard (Python SQL cursor API).; javascript: Not implemented in this phase: rule uses a Python-specific API/semantics or Python-AST guard (Python SQL cursor API). |
| C9.S4.R2 | Unnecessary duplicate elimination in SQL queries | Implemented | Missing | Missing | cpp: Not implemented in this phase: rule uses a Python-specific API/semantics or Python-AST guard (Python SQL string-assignment pattern).; javascript: Not implemented in this phase: rule uses a Python-specific API/semantics or Python-AST guard (Python SQL string-assignment pattern). |

## 2. Unique implemented rule count per language

| Language | Before | After | Change |
|---|---:|---:|---:|
| Python | 130 | 130 | 0 |
| C++ | 22 | 41 | +19 |
| JavaScript | 27 | 48 | +21 |
| Total implemented OKEB IDs | 132 | 132 | 0 |

Note: Python patterns cover 130 of the 132 implemented IDs. `C3.S3.R1` is covered by the dedicated Python regex rule `C8.S2.R1`, and `C10.S6.R1` is C++-specific.

## 3. Detection pattern count per language

| Language | Before | After | Change |
|---|---:|---:|---:|
| Python | 175 | 175 | 0 |
| C++ | 24 | 55 | +31 |
| JavaScript | 32 | 68 | +36 |
| Total | 231 | 298 | +67 |

## 4. Applicable missing rule-language combinations implemented

- C++: 19 new rule-language combinations implemented.
- JavaScript: 21 new rule-language combinations implemented.
- Total: 40 applicable missing rule-language combinations implemented.

## 5. Remaining unsupported combinations and individual technical justifications

Every remaining missing cell is listed with its reason in the matrix table above. The main groups are:

- Python-specific APIs and syntax (for example `gc.collect()`, `open()`, SQL cursor APIs, Python list comprehensions, slicing, `re.search`, `re.compile`, `json.loads`, `copy.deepcopy`, chained comparisons). These rules do not have an equivalent C++ or JavaScript pattern without changing the rule meaning.
- Python-AST-specific guards. Some rules are conceptually language-agnostic, but their existing guard implementations hard-code Python node types or Python statement shapes. Examples: `C1.S2.R2`, `C1.S6.R2`, `C1.S7.R2`, `C3.S2.R2`, `C4.S1.R1`, `C4.S1.R3`, `C4.S6.*`, `C4.S7.*`, `C5.S1.R1`, `C6.S1.*`, `C6.S4.R2`, `C7.S2.R1`, `C7.S2.R2`, `C7.S3.*`, `C8.S1.*`, `C8.S3.R1`, `C8.S4.R3`. Extending these would require new reusable semantic guards and more validation than this phase covered.
- Guarding caveats: some rules were intentionally left out where a C++/JavaScript pattern would be too broad and create false positives (for example `C4.S4.R1`, `C7.S5.R1`, and Python-only control-flow patterns).
- `C3.S3.R1` (Python) is covered by `C8.S2.R1`; adding the same `re.compile` pattern under a second rule would duplicate a detection pattern.
- `C10.S6.R1` is C++-specific because it targets C++ overloaded-operator temporary creation.

## 6. Patterns implemented entirely through YAML

- New patterns total: 67 (31 C++, 36 JavaScript).
- New patterns implemented with existing guards and no Python code changes: 32.
- New patterns that reuse existing guards after reusable helper generalization: 35.
- New hard-coded per-language detection functions added: 0.

## 7. Existing generic and specialized guards reused

Generic guards reused: `captures_have_concept`, `distinct_literal_captures`, `capture_numeric_at_least`, `loop_exit`, `preceding_assignment`, `collection_mutated` (via `variable_unchanged` family conventions).

Specialized guards reused after language-neutral generalization: `unused_local_assignment`, `immediately_overwritten_literal`, `initial_value_overwritten_after_gap`, `clear_immediately_overwritten`, `single_use_transformed_temporary`, `single_branch_reduction`, `loop_bound_invariant`, `empty_input_check_follows_json_parse`.

## 8. New guards or language adapter changes

- New guards added: 0.
- `LanguageConcepts.simple_literals` now includes `null` for C++ and JavaScript.
- Shared analysis helpers generalized in `modules/energy_detection/guards/analysis.py`: `_single_assignment_name` supports `assignment_expression`, C++ `declaration`/`init_declarator`, and JavaScript `lexical_declaration`/`variable_declaration`; mutation helpers and `_assigned_names` recognize `assignment_expression`/`augmented_assignment_expression`.
- Specialized guards now use language concepts for literal and transformed-expression types, and `single_branch_reduction` unwraps C++ `condition_clause` and JavaScript `parenthesized_expression` conditions.

## 9. Cross-language guard reuse examples

- `captures_have_concept` with `simple_conditions` drives `C1.S3.R2`, `C1.S3.R3`, and `C4.S2.R3` in both C++ and JavaScript.
- `distinct_literal_captures` drives `C4.S3.R2` and `C4.S4.R2` in C++ and JavaScript.
- `capture_numeric_at_least` drives `C6.S5.R2` for C++ `new int[COUNT]` and JavaScript `new Array(COUNT)`.
- `loop_exit` drives `C3.S5.R1`, `C3.S5.R3`, and `C3.S5.R4` in C++ and JavaScript.
- `single_branch_reduction` plus `preceding_assignment` drives `C3.S1.R4` reduction loops in C++ and JavaScript.
- `loop_bound_invariant` drives `C3.S2.R1` in both languages after the mutation helper extension.

## 10. Files created and modified

- Modified: `modules/energy_detection/rules.yaml` (67 new C++/JavaScript patterns; existing 231 patterns unchanged).
- Modified: `modules/energy_detection/guards/analysis.py` (language-neutral assignment, declaration, mutation, and loop helpers).
- Modified: `modules/energy_detection/guards/dataflow.py` (concept-based literal/transformed types, condition unwrapping, operator validation).
- Modified: `modules/code_understanding/adapters.py` (`simple_literals` includes `null` for C++/JavaScript).
- Modified: `modules/energy_detection/selftest.py` (84 new cases; existing 438 cases preserved).
- Modified: `tests/test_energy_detection_guards.py` (2 cross-language reuse tests; existing 181 pytest cases preserved).
- Created: `CROSS_LANGUAGE_COVERAGE_REPORT.md`.

## 11. Complete test and regression results

- Pytest: 183 passed (181 existing + 2 new).
- Self-test: 522/522 passed, 0 failed, 0 overlap failures (438 existing + 84 new).
- YAML configuration validation: parsed 324 patterns; 132 rule IDs preserved; `okeb.json` active rule count is 135.
- Baseline semantic comparison: 98/534 entries differ. Nine are the previously documented guard-name-only differences. The remaining differences are expected new detections from the 67 added C++/JavaScript patterns and the 84 new self-test cases. No existing pattern was removed or weakened.

## 12. Remaining limitations and false-positive risks

- Patterns with only `unresolved` guards can report medium-confidence hypotheses; they still require review, as in the Python rule set.
- C++ templates, overloaded operators, RAII/ownership, aliasing, and compiler optimizations are not modeled. Rules that depend on those details stay conservative or unsupported.
- JavaScript coercion, dynamic types, closures, prototypes, and asynchronous scheduling are not modeled. Synchronous-I/O rules already use conservative unresolved guards.
- Some conceptually applicable rules remain unsupported because their Python guards are not yet language-neutral. Adding them needs new reusable guards rather than more YAML-only patterns.
- Broad declaration/assignment patterns (for example `C1.S1.R2`) can report code that is unused only within the matched function scope; the guard counts identifier uses in the nearest function body only.
