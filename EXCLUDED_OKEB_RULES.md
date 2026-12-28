# Excluded OKEB Rules

This document records the 25 OKEB rules that are **not** part of the active OASIS knowledge base.

The exclusion is based on the **static analysis scope of OASIS**, not on the validity of the original OKEB rules. The original OKEB rules remain valid hypotheses; they simply require runtime or profiling evidence that OASIS does not collect.

The original 160-rule knowledge base is preserved unchanged as `okeb_original.json` for reference. The active OASIS knowledge base (`okeb.json`) contains 135 supported rule IDs.


## Summary

- Original OKEB knowledge base: 160 rules.
- Active OASIS knowledge base: 135 supported rule IDs.
- Directly implemented rules: 132.
- Supported aliases: 3.
- Excluded runtime-dependent rules: 20.
- Excluded profiling-dependent rules: 5.

## Runtime-dependent rules (20)

These rules require runtime or workload context in addition to source structure. Static source patterns alone cannot establish them.

### C1.S4.R3

- **Category:** C1 - Redundant Computation
- **Subcategory:** C1.S4
- **Pattern:** Repeated expensive function call
- **Detection:** Profiling reveals repeated expensive calls with equivalent inputs and repeatable results.
- **Strategy:** Apply memoization, caching, or result reuse.
- **Preconditions:** Manage determinism, cache invalidation, memory usage, and concurrency.
- **Expected benefit:** Potentially fewer function evaluations and lower execution time.
- **Original detection mode:** hybrid
- **Reason for exclusion:** Requires runtime or workload context; cannot be established from static source alone.
- **Requirements for future implementation:** Collect runtime/workload evidence (execution frequency, hot-path data, framework context) and validate with measurement before enabling.

### C1.S8.R3

- **Category:** C1 - Redundant Computation
- **Subcategory:** C1.S8
- **Pattern:** Repeated resource setup and teardown
- **Detection:** Expensive resources are repeatedly initialized and closed in a frequently executed path.
- **Strategy:** Reuse safely managed resources, use suitable pooling, or batch operations.
- **Preconditions:** Preserve cleanup, isolation, concurrency, and timeout requirements.
- **Expected benefit:** Potentially lower setup overhead and fewer repeated system calls.
- **Original detection mode:** hybrid
- **Reason for exclusion:** Requires runtime or workload context; cannot be established from static source alone.
- **Requirements for future implementation:** Collect runtime/workload evidence (execution frequency, hot-path data, framework context) and validate with measurement before enabling.

### C11.S4.R2

- **Category:** C11 - Inefficient Concurrency Management
- **Subcategory:** C11.S4
- **Pattern:** CPU-intensive computation runs on the main thread
- **Detection:** Expensive computation, such as image processing or large data transformations, executes on the UI thread or event loop
- **Strategy:** Offload computation to a worker process, suitable thread, or platform-specific background execution mechanism
- **Preconditions:** For CPU-bound work in CPython, consider multiprocessing or native parallel execution because of the GIL; account for task-transfer and startup overhead
- **Expected benefit:** Keeps the interface responsive and may reduce completion time and energy consumption
- **Original detection mode:** hybrid
- **Reason for exclusion:** Requires runtime or workload context; cannot be established from static source alone.
- **Requirements for future implementation:** Collect runtime/workload evidence (execution frequency, hot-path data, framework context) and validate with measurement before enabling.

### C2.S1.R2

- **Category:** C2 - Unnecessary Call Overhead
- **Subcategory:** C2.S1
- **Pattern:** Unnecessary getter/setter or property access
- **Detection:** IF a trivial accessor only retrieves or assigns an attribute AND is repeatedly invoked in a hot path, THEN flag unnecessary accessor overhead.
- **Strategy:** Optimize trivial accessors: Inline getters/setters or replace them with direct attribute access where safe.
- **Preconditions:** Preserve encapsulation, validation, synchronization, and property behavior.
- **Expected benefit:** Reduced accessor invocation overhead and faster repeated attribute access.
- **Original detection mode:** hybrid
- **Reason for exclusion:** Requires runtime or workload context; cannot be established from static source alone.
- **Requirements for future implementation:** Collect runtime/workload evidence (execution frequency, hot-path data, framework context) and validate with measurement before enabling.

### C2.S3.R1

- **Category:** C2 - Unnecessary Call Overhead
- **Subcategory:** C2.S3
- **Pattern:** Excessive invocation of trivial functions in a hot path
- **Detection:** IF a frequently executed region repeatedly calls small functions AND profiling identifies meaningful invocation overhead, THEN flag calls for inlining.
- **Strategy:** Inline trivial functions: Replace suitable function calls with their equivalent operations.
- **Preconditions:** Preserve correctness, evaluation order, and side effects; avoid excessive code duplication.
- **Expected benefit:** Fewer function calls, reduced execution overhead, and potentially lower energy consumption.
- **Original detection mode:** hybrid
- **Reason for exclusion:** Requires runtime or workload context; cannot be established from static source alone.
- **Requirements for future implementation:** Collect runtime/workload evidence (execution frequency, hot-path data, framework context) and validate with measurement before enabling.

### C2.S3.R2

- **Category:** C2 - Unnecessary Call Overhead
- **Subcategory:** C2.S3
- **Pattern:** Excessive fragmentation of sequential operations
- **Detection:** IF multiple lightweight functions are repeatedly executed sequentially AND their combined overhead is significant, THEN flag them for fusion.
- **Strategy:** Function fusion: Combine compatible lightweight operations into a single function or processing pass.
- **Preconditions:** Preserve control flow, data dependencies, error handling, and maintainability.
- **Expected benefit:** Reduced call and intermediate-processing overhead, potentially improving runtime and energy efficiency.
- **Original detection mode:** hybrid
- **Reason for exclusion:** Requires runtime or workload context; cannot be established from static source alone.
- **Requirements for future implementation:** Collect runtime/workload evidence (execution frequency, hot-path data, framework context) and validate with measurement before enabling.

### C5.S1.R2

- **Category:** C5 - Suboptimal Data Structures
- **Subcategory:** C5.S1
- **Pattern:** Data representation does not match the dominant access pattern
- **Detection:** IF records are stored in a row-oriented or nested structure AND the workload repeatedly processes only a small subset of fields across many records, THEN flag the representation as a candidate for optimization.
- **Strategy:** Use a column-oriented representation: Store frequently processed fields in contiguous arrays or columns rather than repeatedly traversing complete records.
- **Preconditions:** Suitable for column-wise processing or analytical workloads. Record relationships, data types, and update requirements must be preserved.
- **Expected benefit:** Reduced unnecessary data access, improved memory locality, and potentially lower memory and CPU overhead.
- **Original detection mode:** hybrid
- **Reason for exclusion:** Requires runtime or workload context; cannot be established from static source alone.
- **Requirements for future implementation:** Collect runtime/workload evidence (execution frequency, hot-path data, framework context) and validate with measurement before enabling.

### C5.S2.R2

- **Category:** C5 - Suboptimal Data Structures
- **Subcategory:** C5.S2
- **Pattern:** Repeated computation or retrieval of frequently requested results
- **Detection:** IF the same expensive lookup, query, or computation is repeatedly performed on unchanged data, THEN flag the absence of reusable precomputed results.
- **Strategy:** Introduce caching or materialization: Store frequently reused results in an auxiliary lookup structure instead of recomputing them.
- **Preconditions:** Results must be reusable; cache invalidation or refresh must preserve correctness. Storage and maintenance costs must be justified.
- **Expected benefit:** Reduced repeated computations, fewer data accesses, and faster subsequent requests.
- **Original detection mode:** hybrid
- **Reason for exclusion:** Requires runtime or workload context; cannot be established from static source alone.
- **Requirements for future implementation:** Collect runtime/workload evidence (execution frequency, hot-path data, framework context) and validate with measurement before enabling.

### C5.S3.R1

- **Category:** C5 - Suboptimal Data Structures
- **Subcategory:** C5.S3
- **Pattern:** Over-provisioned record representation
- **Detection:** IF a large collection of simple, fixed-schema records uses a general-purpose representation with unnecessary metadata or storage overhead, THEN flag the representation for optimization.
- **Strategy:** Use compact data representation: Replace heavyweight or general-purpose representations with compact arrays or structured storage appropriate to the workload.
- **Preconditions:** Schema must be sufficiently stable. Required field access, updates, and semantics must be preserved. Measure memory and conversion costs before replacement.
- **Expected benefit:** Reduced memory footprint, potentially improved cache locality, and lower memory-access overhead.
- **Original detection mode:** hybrid
- **Reason for exclusion:** Requires runtime or workload context; cannot be established from static source alone.
- **Requirements for future implementation:** Collect runtime/workload evidence (execution frequency, hot-path data, framework context) and validate with measurement before enabling.

### C5.S3.R2

- **Category:** C5 - Suboptimal Data Structures
- **Subcategory:** C5.S3
- **Pattern:** Excessive storage overhead for approximate membership information
- **Detection:** IF a large collection is maintained primarily for membership checks AND exact membership confirmation is unnecessary, THEN identify a compact probabilistic representation opportunity.
- **Strategy:** Use a compact membership filter: Replace an unnecessarily large membership representation with a suitable Bloom or Cuckoo filter.
- **Preconditions:** False positives must be acceptable. Required deletion support, error rate, and memory constraints must be considered.
- **Expected benefit:** Reduced storage requirements and efficient membership testing for suitable workloads.
- **Original detection mode:** hybrid
- **Reason for exclusion:** Requires runtime or workload context; cannot be established from static source alone.
- **Requirements for future implementation:** Collect runtime/workload evidence (execution frequency, hot-path data, framework context) and validate with measurement before enabling.

### C5.S4.R2

- **Category:** C5 - Suboptimal Data Structures
- **Subcategory:** C5.S4
- **Pattern:** Repeated serialization/deserialization or avoidable representation conversion
- **Detection:** IF data is repeatedly serialized and deserialized within a performance-critical processing path without requiring an interchange format at every step, THEN flag redundant conversion overhead.
- **Strategy:** Avoid repeated representation changes: Retain a consistent internal representation or use direct/zero-copy access when supported.
- **Preconditions:** Serialization required for persistence, communication, security boundaries, or interoperability must be preserved. Data ownership and lifetime must remain correct.
- **Expected benefit:** Reduced conversion overhead, fewer memory copies, and potentially faster data processing.
- **Original detection mode:** hybrid
- **Reason for exclusion:** Requires runtime or workload context; cannot be established from static source alone.
- **Requirements for future implementation:** Collect runtime/workload evidence (execution frequency, hot-path data, framework context) and validate with measurement before enabling.

### C7.S4.R2

- **Category:** C7 - Suboptimal Algorithmic
- **Subcategory:** C7.S4
- **Pattern:** Inefficient query-operation ordering
- **Detection:** Database joins or pipeline transformations process large intermediate datasets before filtering.
- **Strategy:** Push selective filters earlier where the query plan or pipeline permits.
- **Preconditions:** Respect join semantics, aggregation, null handling, and database optimizer behavior.
- **Expected benefit:** May reduce intermediate data volume and resource usage.
- **Original detection mode:** hybrid
- **Reason for exclusion:** Requires runtime or workload context; cannot be established from static source alone.
- **Requirements for future implementation:** Collect runtime/workload evidence (execution frequency, hot-path data, framework context) and validate with measurement before enabling.

### C8.S1.R2

- **Category:** C8 - Missing Reuse
- **Subcategory:** C8.S1
- **Pattern:** Missing reuse across requests
- **Detection:** Multiple requests independently calculate the same result from unchanged inputs or data.
- **Strategy:** Introduce a request-level or shared cache with appropriate lifecycle management.
- **Preconditions:** Consider concurrency, data isolation, freshness, and invalidation.
- **Expected benefit:** May reduce repeated processing and improve response time.
- **Original detection mode:** hybrid
- **Reason for exclusion:** Requires runtime or workload context; cannot be established from static source alone.
- **Requirements for future implementation:** Collect runtime/workload evidence (execution frequency, hot-path data, framework context) and validate with measurement before enabling.

### C8.S2.R2

- **Category:** C8 - Missing Reuse
- **Subcategory:** C8.S2
- **Pattern:** Repeated configuration parsing
- **Detection:** Unchanged configuration is repeatedly read and parsed across calls.
- **Strategy:** Parse once and reuse the result until the configuration changes.
- **Preconditions:** Preserve configuration freshness and thread safety.
- **Expected benefit:** May reduce repeated file access and parsing.
- **Original detection mode:** hybrid
- **Reason for exclusion:** Requires runtime or workload context; cannot be established from static source alone.
- **Requirements for future implementation:** Collect runtime/workload evidence (execution frequency, hot-path data, framework context) and validate with measurement before enabling.

### C8.S3.R2

- **Category:** C8 - Missing Reuse
- **Subcategory:** C8.S3
- **Pattern:** Repeated global or shared-reference lookup
- **Detection:** A frequently accessed reference is repeatedly resolved in a performance-critical path.
- **Strategy:** Bind the reference locally or pass it explicitly when measurements justify the change.
- **Preconditions:** Ensure dynamic updates and rebinding semantics are preserved.
- **Expected benefit:** May reduce lookup overhead in some runtimes.
- **Original detection mode:** hybrid
- **Reason for exclusion:** Requires runtime or workload context; cannot be established from static source alone.
- **Requirements for future implementation:** Collect runtime/workload evidence (execution frequency, hot-path data, framework context) and validate with measurement before enabling.

### C8.S3.R3

- **Category:** C8 - Missing Reuse
- **Subcategory:** C8.S3
- **Pattern:** Repeated derived-property computation
- **Detection:** An expensive derived value is recalculated even though its dependencies remain unchanged.
- **Strategy:** Compute and retain the derived value until its dependencies change.
- **Preconditions:** Handle mutation, invalidation, memory usage, and lazy evaluation.
- **Expected benefit:** May reduce repeated calculation.
- **Original detection mode:** hybrid
- **Reason for exclusion:** Requires runtime or workload context; cannot be established from static source alone.
- **Requirements for future implementation:** Collect runtime/workload evidence (execution frequency, hot-path data, framework context) and validate with measurement before enabling.

### C8.S4.R1

- **Category:** C8 - Missing Reuse
- **Subcategory:** C8.S4
- **Pattern:** Repeated identical database queries
- **Detection:** Equivalent queries retrieve unchanged data multiple times within a request or across requests.
- **Strategy:** Reuse results within a valid scope or introduce an appropriately managed cache.
- **Preconditions:** Respect transaction consistency, authorization, freshness, and invalidation.
- **Expected benefit:** May reduce database computation and resource consumption.
- **Original detection mode:** hybrid
- **Reason for exclusion:** Requires runtime or workload context; cannot be established from static source alone.
- **Requirements for future implementation:** Collect runtime/workload evidence (execution frequency, hot-path data, framework context) and validate with measurement before enabling.

### C8.S4.R2

- **Category:** C8 - Missing Reuse
- **Subcategory:** C8.S4
- **Pattern:** Repeated remote API requests
- **Detection:** Identical requests repeatedly fetch data that remains valid for a known period.
- **Strategy:** Cache eligible responses using a suitable freshness policy or time-to-live.
- **Preconditions:** Respect API policies, permissions, data sensitivity, and freshness requirements.
- **Expected benefit:** May reduce network traffic and communication energy.
- **Original detection mode:** hybrid
- **Reason for exclusion:** Requires runtime or workload context; cannot be established from static source alone.
- **Requirements for future implementation:** Collect runtime/workload evidence (execution frequency, hot-path data, framework context) and validate with measurement before enabling.

### C9.S3.R2

- **Category:** C9 - Inefficient External Data Access
- **Subcategory:** C9.S3
- **Pattern:** Repeated ORM queries caused by unnecessary lazy retrieval
- **Detection:** IF application code repeatedly accesses related database entities through ORM calls AND this triggers multiple avoidable retrieval operations, THEN flag an inefficient retrieval path.
- **Strategy:** Optimize ORM retrieval: Refactor repeated ORM access into a combined database retrieval operation or appropriately batched relationship loading.
- **Preconditions:** Required associations must be known. Preserve query semantics, lazy-loading requirements, and memory constraints.
- **Expected benefit:** Reduced query count, fewer database interactions, and potentially faster execution.
- **Original detection mode:** hybrid
- **Reason for exclusion:** Requires runtime or workload context; cannot be established from static source alone.
- **Requirements for future implementation:** Collect runtime/workload evidence (execution frequency, hot-path data, framework context) and validate with measurement before enabling.

### C9.S4.R3

- **Category:** C9 - Inefficient External Data Access
- **Subcategory:** C9.S4
- **Pattern:** Repeated query optimization for similar parameterized queries
- **Detection:** IF structurally identical parameterized queries are repeatedly executed AND the DBMS repeatedly incurs significant query-planning overhead, THEN identify an opportunity for plan reuse.
- **Strategy:** Parameterized query-plan caching: Use supported prepared-query or cached-plan mechanisms to reuse suitable execution plans where beneficial.
- **Preconditions:** Database must support applicable caching mechanisms. Parameter sensitivity and plan validity must be considered; cached plans are not always optimal.
- **Expected benefit:** Reduced repeated planning overhead and potentially faster query execution.
- **Original detection mode:** hybrid
- **Reason for exclusion:** Requires runtime or workload context; cannot be established from static source alone.
- **Requirements for future implementation:** Collect runtime/workload evidence (execution frequency, hot-path data, framework context) and validate with measurement before enabling.

## Profiling-dependent rules (5)

These rules require runtime profiling or hardware counters. Static source patterns cannot establish them.

### C1.S8.R2

- **Category:** C1 - Redundant Computation
- **Subcategory:** C1.S8
- **Pattern:** Excessive object creation and disposal
- **Detection:** Profiling identifies high allocation rates or repeated creation of short-lived objects.
- **Strategy:** Reduce unnecessary allocations; consider safe reuse or suitable data structures.
- **Preconditions:** Pooling may increase memory retention and complexity.
- **Expected benefit:** Potentially less allocation and garbage-collection pressure.
- **Original detection mode:** profiling
- **Reason for exclusion:** Requires runtime profiling or hardware counters; cannot be established from static source alone.
- **Requirements for future implementation:** Integrate profiler/hardware-counter data and validate with measurement before enabling.

### C12.S2.R1

- **Category:** C12 - Poor Hardware Locality Usage
- **Subcategory:** C12.S2
- **Pattern:** Scattered access to large arrays
- **Detection:** Profiling shows frequent cache misses during repeated random or irregular accesses to a large array or data structure.
- **Strategy:** Improve data locality by sorting or grouping indices, processing data in blocks, or using a cache-friendly data structure.
- **Preconditions:** Reordering must preserve required semantics; sorting or grouping has overhead and is unsuitable when access order is significant.
- **Expected benefit:** Better cache utilization and potentially reduced memory traffic and execution time.
- **Original detection mode:** profiling
- **Reason for exclusion:** Requires runtime profiling or hardware counters; cannot be established from static source alone.
- **Requirements for future implementation:** Integrate profiler/hardware-counter data and validate with measurement before enabling.

### C12.S3.R1

- **Category:** C12 - Poor Hardware Locality Usage
- **Subcategory:** C12.S3
- **Pattern:** Unpredictable branches in hot loops
- **Detection:** Profiling or hardware counters show high branch-misprediction rates in a frequently executed, data-dependent conditional.
- **Strategy:** Consider branchless transformations, data partitioning, or separating predictable cases where these approaches are semantically equivalent.
- **Preconditions:** Branchless code is not always faster; avoid unsafe arithmetic, excessive vector operations, and transformations that change behavior.
- **Expected benefit:** Fewer branch mispredictions and pipeline stalls; potential performance and energy improvements.
- **Original detection mode:** profiling
- **Reason for exclusion:** Requires runtime profiling or hardware counters; cannot be established from static source alone.
- **Requirements for future implementation:** Integrate profiler/hardware-counter data and validate with measurement before enabling.

### C12.S4.R1

- **Category:** C12 - Poor Hardware Locality Usage
- **Subcategory:** C12.S4
- **Pattern:** Poor data layout for frequently accessed fields
- **Detection:** Profiling indicates that frequently used fields are interleaved with unused data, causing unnecessary cache-line loads in performance-critical loops.
- **Strategy:** Consider structure-of-arrays (SoA) instead of array-of-structures (AoS), or group frequently accessed fields together.
- **Preconditions:** Depends on language, object layout, access patterns, and compiler/runtime behavior; validate with profiling.
- **Expected benefit:** Better spatial locality and fewer unnecessary memory transfers for suitable workloads.
- **Original detection mode:** profiling
- **Reason for exclusion:** Requires runtime profiling or hardware counters; cannot be established from static source alone.
- **Requirements for future implementation:** Integrate profiler/hardware-counter data and validate with measurement before enabling.

### C6.S5.R1

- **Category:** C6 - Unnecessary Memory Usage
- **Subcategory:** C6.S5
- **Pattern:** Buffer capacity greatly exceeds normal demand
- **Detection:** Allocated capacity consistently exceeds observed workload requirements
- **Strategy:** Size buffers using realistic workload estimates
- **Preconditions:** Allow for workload peaks and safe growth
- **Expected benefit:** Less unused allocated memory
- **Original detection mode:** profiling
- **Reason for exclusion:** Requires runtime profiling or hardware counters; cannot be established from static source alone.
- **Requirements for future implementation:** Integrate profiler/hardware-counter data and validate with measurement before enabling.

## Notes

Rules that are hybrid or have unresolved runtime guards but already have a validated static pattern are **retained** in the active knowledge base. The exclusion above applies only to rules with no validated static pattern.
