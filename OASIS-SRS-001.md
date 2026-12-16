# OASIS — Software Requirements Specification (Draft v1.0)

**Document ID:** OASIS-SRS-001
**Status:** Draft
**Created:** 2026-11-14
**Based on:** Repository inspection of OASIS (backend `main.py`, `routes_candidates.py`, frontend Next.js app, modules, `README.md`, taxonomy and rule base)
**Intended use:** Internal SRS for development, review and alignment; to be refined with stakeholder sign-off, acceptance criteria, test cases and operational runbooks before release.

---

## 1. Introduction

### 1.1 Purpose
This document states the functional, non-functional, interface, constraint and lifecycle requirements for **OASIS** (Optimizing Algorithms for Sustainable Intelligent Systems): an AI-assisted software energy optimization and empirical validation framework.

OASIS is a developer tool. It accepts source code, identifies energy smell hypotheses, generates alternative implementations using a configured LLM, verifies functional correctness, and measures actual energy consumption under controlled execution. A developer then accepts or rejects each candidate. No outcome is presented as a measured energy improvement unless it was empirically validated.

This SRS is written to be auditable and implementation-traceable: each requirement can be mapped to existing code, API endpoints, modules, or a clearly named gap.

### 1.2 Definitions and Acronyms

| Term | Meaning |
|---|---|
| OASIS | Optimizing Algorithms for Sustainable Intelligent Systems |
| Energy smell | A static code pattern associated with likely energy waste. Included as a hypothesis, not proof. |
| CodeState | Structured internal representation of parsed source code (functions, classes, loops, conditionals, calls, etc.). |
| Detection | Static pattern matching over CodeState, producing labeled energy smell hypotheses. |
| Candidate | An alternative implementation of source code generated for a detected smell set. |
| Verification (Gate 1) | Syntax and behavior comparison between original code and a candidate. |
| Benchmarking (Gate 2) | Measured energy comparison between original and candidate under controlled execution. |
| Decision | Outcome classification derived from correctness and measured energy evidence, plus the developer's accept/reject action. |
| Measured improvement | Energy improvement confirmed by benchmarking. |
| Predicted impact | LLM/ranker-provided estimate of potential impact. Stored and displayed separately from measured improvement. |
| Noise floor | Measurement variability threshold used to avoid claiming savings that are not real. |
| Taxonomy | The two-level energy smell taxonomy used by OASIS: 12 categories and 65 subcategories. |
| OKEB | Optimization knowledge base of rules, patterns, strategies and preconditions. |
| SSE | Server-Sent Events, used for streamed long-running operations. |
| CFG / EFG | Control-flow graph / energy-flow graph structures available in the analysis library but not yet wired into the pipeline. |

### 1.3 Scope

**In scope:**
- Code understanding and parsing into CodeState.
- Static energy smell detection grouped by the 12-category / 65-subcategory taxonomy.
- LLM-assisted candidate generation from a configured knowledge base and detected smells.
- Candidate ranking.
- Verification of functional correctness.
- Benchmarking of original vs candidate with measured energy and timing.
- Optimization decision logic and developer accept/reject recording.
- Frontend dashboards for analyze, detect, optimize, energy measurement, candidates/pipeline, taxonomy, history and settings.
- Backend API used by the frontend and CLI tools.
- Measurement-first research posture: prediction never treated as measurement.

**Out of scope (explicitly noted in current code/README):**
- Full CFG/EFG integration into the pipeline; that code exists as a library only.
- Sandboxed/container-isolated execution for verification or benchmarking.
- Multi-machine distributed benchmarking.
- Claiming energy savings from prediction alone.
- Presenting only successful outcomes; neutral, regressed and failed candidates are kept and displayed.

### 1.4 References

- `README.md` — architecture, pipeline, API surface, prerequisites, usage examples and limitations.
- `backend/main.py` — FastAPI application, request models, energy estimation, detection, optimization prompt, code understanding and taxonomy endpoints.
- `backend/routes_candidates.py` — candidate pipeline API and full pipeline SSE orchestration.
- `modules/energy_detection/taxonomy.py` — canonical in-code taxonomy mirror.
- `modules/energy_detection/` — detector, matcher, rulebase, opportunities, prompts and alignment tooling.
- `modules/code_understanding/` — parser, adapters, folder scan and language configuration.
- `modules/energy_estimation/` — CodeCarbon-based measurement.
- `modules/verification/`, `modules/benchmarking/`, `modules/candidate_generation/`, `modules/candidate_ranking/`, `modules/optimization_decision/` — domain logic behind the pipeline.
- `frontend/` — Next.js App Router application, API client and shared UI primitives.
- `.env.example` and `modules/config.py` — configuration handling.

---

## 2. Overall Description

### 2.1 Product Perspective

OASIS is composed of three layers:

- **Presentation layer:** Next.js frontend application providing dashboards for analysis, detection, optimization, energy measurement, candidate pipeline, taxonomy, history and settings. Two route groups exist:
  - `(app)/` routes rendered inside the app shell with the dark theme.
  - `(public)/` routes (`/` landing and `/home` dashboard) without the shell.
- **Application layer:** FastAPI backend with:
  - `backend/main.py` for energy estimation, code understanding, detection, taxonomy, rules, optimize prompt and folder analysis.
  - `backend/routes_candidates.py` for candidate generation, ranking, verification, benchmarking, decision and full pipeline orchestration.
- **Domain modules:** Python modules implementing parsing, detection, generation, ranking, verification, benchmarking, decision and energy estimation.

The frontend communicates with the backend over HTTP/JSON and SSE. The backend uses Python domain modules and CodeCarbon for measured energy estimation.

### 2.2 Product Functions (Summary)

OASIS supports these high-level functions:

1. **Parse and understand code** into a structured representation without making energy claims.
2. **Detect energy smells** using rules/taxonomy; report hypotheses with category/subcategory labels.
3. **Analyze a file and produce a developer-facing optimization prompt** with taxonomy-labeled issues and strategy text.
4. **Generate optimization candidates** from detected smells using a configured LLM.
5. **Rank candidates** by predicted impact, confidence, coverage and rewrite risk.
6. **Verify correctness** of candidates against the original.
7. **Benchmark candidates** with warm-up and measured runs of original vs candidate.
8. **Decide outcomes** using correctness and measured energy; record developer accept/reject actions.
9. **Measure energy** for finite and continuous/long-running processes, with streaming and stop control.
10. **Browse taxonomy and knowledge base** for the energy smell categories, subcategories and rules.
11. **Review history** of recorded decisions.

### 2.3 User Classes and Characteristics

| User class | Characteristics |
|---|---|
| Developer / researcher using the UI | Interacts through Next.js dashboards; starts analyses, reviews issues and candidates, runs measurements, and records decisions. |
| Developer / researcher using the API | Calls REST/SSE endpoints directly, including from scripts or CLIs. |
| Administrator / operator | Starts and stops backend and frontend services, configures environment variables, manages API keys and language support. |
| LLM-dependent workflow | Candidate generation requires `AI_PROVIDER=openai` and a configured OpenAI API key. Without it, the system still supports detection, analysis and measurement, but not generation. |

### 2.4 Operating Environment

- **Backend:** Python service run with an ASGI server (Uvicorn is referenced in README). In documented usage it runs on port 8000.
- **Frontend:** Next.js dev server on port 3000 in development; production build/serving details are outside the current scope of this draft.
- **API docs:** FastAPI auto-generated docs available at `/docs`.
- **Runtime model:** Backend exposes synchronous endpoints and SSE streaming endpoints. Long-running measurements and the full pipeline can stream progress and results.
- **Execution model for verification/benchmarking:** Candidates and originals are executed as subprocesses with timeouts; the current implementation is not a container sandbox.

### 2.5 Design and Implementation Constraints

- Prediction and measurement must remain clearly separated in storage, API shape and UI presentation.
- The system must not claim an energy saving unless it was measured.
- Detection output must be labeled as a hypothesis.
- The taxonomy and rule base alignment must remain verifiable; drift should be detectable.
- The frontend should display syntax errors as warnings where the backend returns them, not as hard failures.
- The app shell route groups must follow the existing styling contract; new `(app)/` pages must use the shell design tokens.

---

## 3. System Features and Requirements

This section states requirements as traceable items. Each item has a stable ID. Where the current codebase already implements the behavior, that is noted as **Implemented (as inspected)**. Where a requirement is partially implemented or not yet wired, that is noted as a **Gap** or **Future**.

### 3.1 Code Understanding

| ID | Requirement | Notes |
|---|---|---|
| F-3.1.1 | The system shall parse source code into a structured CodeState representation. | Implemented (as inspected) via `modules/code_understanding/parser.py`. |
| F-3.1.2 | The system shall support multiple languages through adapters, with node-type configuration driven by JSON config. | Implemented (as inspected) in `modules/code_understanding/adapters.py`. |
| F-3.1.3 | The system shall detect language from filename and/or content when `language=auto`. | Implemented (as inspected) in backend and candidate routes. |
| F-3.1.4 | The system shall accept a single file for analysis and return a CodeState-derived result. | Implemented (as inspected) via `/api/code/analyze`. |
| F-3.1.5 | The system shall support folder-level analysis, including recursive scanning and max-file bounds. | Implemented (as inspected) via `/api/code/analyze/folder` and `/api/code/analyze/stream`. |
| F-3.1.6 | A syntax error shall not abort analysis; the system shall return the recovered result and report the syntax error. | Backend behavior is implemented in the inspection; frontend field support is a gap. |

**Gap:** `frontend/lib/types.ts` does not yet include the `syntax_error` field mentioned in README, so the parse view cannot fully surface it.

### 3.2 Energy Smell Detection

| ID | Requirement | Notes |
|---|---|---|
| F-3.2.1 | The system shall detect energy smells using static pattern matching over CodeState. | Implemented (as inspected) via `modules/energy_detection/detector.py` and `/api/detect`. |
| F-3.2.2 | Detections shall be labeled with taxonomy category and subcategory identifiers. | Implemented (as inspected). |
| F-3.2.3 | Detection output shall be presented as hypotheses, not proof of energy inefficiency. | Implemented (as inspected) in API wording and README posture. |
| F-3.2.4 | The system shall expose the 12-category / 65-subcategory taxonomy. | Implemented (as inspected) via `/api/taxonomy`. |
| F-3.2.5 | The system shall expose the rule base with matcher coverage information. | Implemented (as inspected) via `/api/rules`. |
| F-3.2.6 | The system shall provide a rule matcher self-test regression bench. | Implemented (as inspected) via `/api/rules/selftest`. |
| F-3.2.7 | The system shall allow matching pasted source against implemented structural rules. | Implemented (as inspected) via `/api/rules/test`. |
| F-3.2.8 | The system shall support an optimize endpoint that merges structural and pattern detections into issues plus a copyable prompt. | Implemented (as inspected) via `/api/optimize`. |

**Note:** The matcher currently covers 8 of the 160 knowledge-base rules and is not yet wired into `/api/detect`. That is an implementation-scope fact rather than a requirement violation.

### 3.3 Candidate Generation

| ID | Requirement | Notes |
|---|---|---|
| F-3.3.1 | The system shall generate alternative implementations from detected smells using a configured LLM. | Implemented (as inspected) in `modules/candidate_generation` and `/api/candidates/generate`. |
| F-3.3.2 | Generation shall require a configured API key; the system shall return a clear status indicator without exposing the key. | Implemented (as inspected) via `/api/llm/status`. |
| F-3.3.3 | The system shall allow generating one to five candidates per request. | Implemented (as inspected) via request validation. |
| F.3.3.4 | Predicted impact shall be stored as prediction metadata, not as a measurement. | Implemented (as inspected) in naming and pipeline behavior. |

**Dependency:** Candidate generation depends on the configured LLM provider. If the key is missing or the provider fails, the system must return appropriate status/error codes.

### 3.4 Candidate Ranking

| ID | Requirement | Notes |
|---|---|---|
| F-3.4.1 | The system shall score and rank candidates by predicted impact, confidence, smell coverage and rewrite risk. | Implemented (as inspected) in `modules/candidate_ranking`. |
| F-3.4.2 | Ranking shall be treated as prioritization, not validation. | Present in README and pipeline behavior. |
| F-3.4.3 | The system shall support re-ranking with optional custom weights. | Implemented (as inspected) via `/api/candidates/rank`. |

### 3.5 Verification

| ID | Requirement | Notes |
|---|---|---|
| F-3.5.1 | The system shall verify a candidate against the original using syntax and behavior comparison in isolated subprocesses. | Implemented (as inspected) in `modules/verification` and `/api/candidates/verify`. |
| F-3.5.2 | When no usable comparison signal is available, the result shall be inconclusive, not verified. | Implemented (as inspected) in verification service design. |
| F-3.5.3 | Verification shall support optional test inputs/outputs for stronger evidence. | Implemented (as inspected) in the verify request model. |
| F-3.5.4 | Verification shall enforce a configurable timeout. | Implemented (as inspected) in request validation and service. |

**Limitation (documented, not a requirement violation):** verification is not a container sandbox; only code the operator is willing to execute on the host should be analyzed.

### 3.6 Benchmarking

| ID | Requirement | Notes |
|---|---|---|
| F-3.6.1 | The system shall benchmark original and candidate code under the same execution command. | Implemented (as inspected) in `modules/benchmarking` and `/api/candidates/benchmark`. |
| F-3.6.2 | Benchmarking shall include warm-up runs before measured runs. | Implemented (as inspected) in request model and service. |
| F-3.6.3 | The system shall report mean/min/max energy and run spread for each side where available. | Implemented (as inspected) in benchmarking design and pipeline output shaping. |
| F-3.6.4 | Benchmarking shall copy the project into a temporary workspace before writing the candidate over the target file. | Implemented (as inspected) in benchmarking service behavior. |
| F-3.6.5 | The system shall not claim a measured saving unless benchmarking produced evidence. | Enforced by decision logic and pipeline/report wording. |

### 3.7 Optimization Decision

| ID | Requirement | Notes |
|---|---|-----------|
| F-3.7.1 | The system shall classify candidates from correctness and measured evidence. | Implemented (as inspected) in `modules/optimization_decision`. |
| F-3.7.2 | A candidate shall be classified as improved only when verified and the measured improvement exceeds the threshold. | Implemented (as inspected). |
| F-3.7.3 | When differences are within the noise floor, the outcome shall be neutral rather than a claimed saving. | Implemented (as inspected) as decision design. |
| F-3.7.4 | Worse measurements shall be classified as regressed. | Implemented (as inspected). |
| F-3.7.5 | The system shall record developer accept/reject actions with rationale and measured improvement where available. | Implemented (as inspected) via `/api/candidates/decision/record`. |
| F-3.7.6 | The system shall return recent decision history. | Implemented (as inspected) via `/api/candidates/history`. |

### 3.8 Energy Measurement

| ID | Requirement | Notes |
|---|---|---|
| F-3.8.1 | The system shall measure energy consumption using CodeCarbon. | Implemented (as inspected) in `modules/energy_estimation`. |
| F-3.8.2 | The system shall support finite process measurement with a timeout. | Implemented (as inspected) via `/api/energy/estimate`. |
| F-3.8.3 | The system shall support continuous/long-running process measurement with periodic snapshots. | Implemented (as inspected) via `/api/energy/estimate/stream`. |
| F-3.8.4 | The system shall stream heartbeat/heartbeat-style events for long finite executions so the UI does not appear frozen. | Implemented (as inspected) in `_finite_estimate_events`. |
| F-3.8.5 | The system shall support stopping a running continuous measurement. | Implemented (as inspected) via `/api/energy/stop`. |
| F-3.8.6 | The system shall reject continuous mode on the finite endpoint and direct users to the stream endpoint. | Implemented (as inspected) via 400 response. |

### 3.9 Pipeline

| ID | Requirement | Notes |
|---|---|---|
| F-3.9.1 | The system shall support running the full pipeline as a streamed workflow: detect → generate → rank → verify → (benchmark) → decide. | Implemented (as inspected) via `/api/pipeline/run/stream`. |
| F-3.9.2 | The pipeline shall emit progress, partial, result and error events. | Implemented (as inspected). |
| F-3.9.3 | The pipeline shall skip benchmarking when the user requests it or when there is no execution command. | Implemented (as inspected) via `skip_benchmark` and command checks. |
| F.3.9.4 | The pipeline shall not present prediction as a measured saving. | Enforced in result wording and field handling. |
| F.3.9.5 | A pipeline run with no detections shall stop early and report that there is nothing to optimize. | Implemented (as inspected). |

### 3.10 Frontend Experience

| ID | Requirement | Notes |
|---|---|---|
| F-3.10.1 | The frontend shall provide dashboards for analyze, detect, optimize, energy, candidates, taxonomy, history and settings. | Implemented (as inspected) as route-group structure. |
| F-3.10.2 | The app shell shall provide a sidebar navigation and mobile header, plus a health probe for backend availability. | Implemented (as inspected) in `AppShell.tsx`. |
| F-3.10.3 | The UI shall clearly distinguish predicted impact from measured improvement. | Described in README layout rule; implemented in candidate card styling guidance. |
| F-3.10.4 | Dashboards shall be summary-first, with detailed data inside collapsed disclosures. | Described in README layout rule. |
| F-3.10.5 | The UI shall handle backend offline state by polling `/api/health` through the app shell. | Implemented (as inspected) in AppShell. |
| F-3.10.6 | The UI shall use the shell design tokens for `(app)/` routes. | Stated as layout rule. |

**Gap:** Syntax error warning display depends on frontend field support that is not yet in `frontend/lib/types.ts` per README.

### 3.11 Configuration

| ID | Requirement | Notes |
|---|---|-----------|
| F-3.11.1 | The system shall read backend configuration from `backend/.env` and `OASIS/.env`. | Implemented (as inspected) in `modules/config.py`. |
| F-3.11.2 | The system shall support the OpenAI provider, model, base URL, timeout and output token settings. | Implemented (as inspected) in config and README. |
| F-3.11.3 | The system shall support an optional CodeCarbon Electricity Maps key for region-aware carbon intensity. | Implemented (as inspected) in config and README. |
| F-3.11.4 | The frontend shall support configuring the backend base URL through `NEXT_PUBLIC_API_BASE_URL`. | Implemented (as inspected) in README and frontend environment handling. |

---

## 4. Interface Requirements

### 4.1 User Interfaces

- The primary user interface is the Next.js web application.
- Public routes (`/`, `/home`) are bare-layout pages without the app shell.
- App-shell routes (`/analyze`, `/detect`, `/optimize`, `/energy`, `/candidates`, `/taxonomy`, `/history`, `/settings`) render inside the shell with dark theme styling and sidebar navigation.
- The sidebar `NAV` array in `AppShell.tsx` is the canonical source of navigation entries.

### 4.2 Hardware Interfaces

- The system measures host energy via CodeCarbon on the machine running the backend.
- Verification and benchmarking run code in host subprocesses.
- No specialized hardware interface is currently required beyond the host running the service.

### 4.3 Software Interfaces

#### 4.3.1 Backend API

The backend exposes REST and SSE endpoints. Selected contract points:

| Endpoint | Type | Purpose |
|---|---|---|
| `GET /api/health` | REST | Health check |
| `GET /api/languages` | REST | Supported languages/extensions |
| `GET /api/taxonomy` | REST | Energy smell taxonomy |
| `GET /api/rules` | REST | Knowledge base with matcher coverage |
| `GET /api/rules/selftest` | REST | Matcher regression bench |
| `POST /api/rules/test` | REST | Match pasted Python source |
| `POST /api/detect` | REST | Detect energy smells in a file |
| `POST /api/optimize` | REST | Analyze file and return issues + prompt |
| `POST /api/code/analyze` | REST | Parse a file into CodeState |
| `POST /api/code/analyze/folder` | REST | Blocking folder analysis |
| `POST /api/code/analyze/stream` | SSE | Streaming folder/file analysis |
| `POST /api/energy/estimate` | REST | Finite energy measurement |
| `POST /api/energy/estimate/stream` | SSE | Streaming/continuous energy measurement |
| `POST /api/energy/stop` | REST | Stop a running continuous measurement |
| `GET /api/llm/status` | REST | Generation configured status |
| `GET /api/llm/models` | REST | Available models for the configured key |
| `POST /api/candidates/generate` | REST | Detect + generate candidates |
| `POST /api/candidates/rank` | REST | Re-rank candidates |
| `POST /api/candidates/verify` | REST | Verify candidate correctness |
| `POST /api/candidates/benchmark` | REST | Benchmark original vs candidate |
| `POST /api/candidates/decision` | REST | Classify candidate from evidence |
| `POST /api/candidates/decision/record` | REST | Record developer decision |
| `GET /api/candidates/history` | REST | Recent decisions |
| `POST /api/pipeline/run/stream` | SSE | Full pipeline streamed |

Request bodies are JSON. SSE endpoints use POST and a custom streaming reader on the frontend side; native `EventSource` cannot be used for them.

#### 4.3.2 Frontend-to-Backend Interface

- The frontend uses a shared API client and types.

**Gap:** The README notes a mismatch between backend behavior and `frontend/lib/types.ts` for the syntax error field; that should be reconciled before the parse view can surface syntax warnings.

#### 4.3.3 External Services

- Candidate generation: configured OpenAI API.
- Energy/carbon intensity resolution: optional Electricity Maps key for CodeCarbon.
- No other external hosted service is currently a hard dependency for the core workflow.

### 4.4 Communication Interfaces

- HTTP/1.1+ JSON API between frontend and backend.
- SSE for long-running streamed endpoints.

---

## 5. Non-Functional Requirements

### 5.1 Correctness and Integrity

- NFR-5.1.1: The system shall not present a predicted value as a measured energy improvement.
- NFR-5.1.2: Detection results shall be labeled as hypotheses.
- NFR-5.1.3: Neutral, regressed and failed outcomes shall remain visible in decision history; the history shall not be filtered to successes only.
- NFR-5.1.4: Measurement records shall include enough metadata to reproduce the experiment.

### 5.2 Security

- NFR-5.2.1: The API shall not expose API keys in responses or logs beyond operational needs.
- NFR-5.2.2: LLM status endpoints shall report configuration presence without returning the key.
- NFR-5.2.3: The backend shall not execute untrusted code in a sandbox beyond the current subprocess model; operators must only submit code they are willing to run.
- NFR-5.2.4: CORS is currently open; the current posture is acceptable for local development but should be reviewed before exposing the API beyond the intended deployment.

### 5.3 Reliability

- NFR-5.3.1: Long-running measurements and pipeline runs shall stream progress to avoid appearing hung.
- NFR-5.3.2: The system shall provide a health endpoint used by the UI for backend availability indication.
- NFR-5.3.3: The system shall handle missing files, bad input, decoding issues and LLM unavailability with clear HTTP status codes.

### 5.4 Performance

- NFR-5.4.1: Folder scanning shall support bounded file limits.
- NFR-5.4.2: File counting and similar metadata work shall not block the live measurement snapshot path unnecessarily; final results may include richer metadata.

### 5.5 Maintainability and Traceability

- NFR-5.5.1: Taxonomy and rule base alignment shall be checkable; drift should be detectable.
- NFR-5.5.2: Rule matchers shall have positive/negative self-test cases.
- NFR-5.5.3: New language support shall be addable by adding a JSON config and installing the tree-sitter grammar, without Python code changes where possible.

### 5.6 Usability

- NFR-5.6.1: Issues and candidates shall be presented with taxonomy labels and strategy information where applicable.
- NFR-5.6.2: The UI shall separate predicted impact and measured improvement visually.

### 5.7 Portability

- NFR-5.7.1: The backend shall support Python 3.10+.
- NFR-5.7.2: The frontend shall support Node 20.9+ (Next.js version requirements referenced in README).

---

## 6. Data Requirements

### 6.1 Persistent and Generated Data

- CodeState JSON from code understanding.
- Emissions/output from CodeCarbon measurement (`emissions.csv` and related outputs).
- Decision records in `results/decisions.jsonl` or equivalent experiment history storage.
- Knowledge base `okeb.json`, aligned onto `modules/energy_detection/taxonomy.py`.

### 6.2 Data Integrity

- D-6.2.1: The system shall keep predicted and measured values in separate fields.
- D-6.2.2: Decision history shall retain context such as candidate, verification, benchmark and developer action where applicable.

---

## 7. Constraints

- C-7.1: The core research principle is measurement-first. No claim of energy savings is allowed from prediction alone.
- C-7.2: Verification and benchmarking currently use host subprocesses, not container isolation.
- C-7.3: Energy smell detection currently supports Python only in the detect path.
- C-7.4: CFG/EFG analysis is available as a library and is not yet integrated into the pipeline.
- C-7.5: The app shell uses a dark theme for `(app)/` routes and a light public layout for `(public)/` routes.

---

## 8. Assumptions and Dependencies

### 8.1 Assumptions

- A-8.1.1: The operator provides a valid project path or file for analysis and measurement.
- A-8.1.2: The operator understands that detection is a hypothesis and measurement is the source of truth for energy claims.
- A-8.1.3: For generation, a valid OpenAI API key is available when needed.

### 8.2 Dependencies

- D-8.2.1: Python domain modules under `modules/`.
- D-8.2.2: FastAPI backend and Pydantic models.
- D-8.2.3: CodeCarbon for energy estimation.
- D-8.2.4: tree-sitter and language grammars for parsing.
- D-8.2.5: Next.js frontend and API client.
- D-8.2.6: External LLM provider for candidate generation.
- D-8.2.7: Optional external carbon-intensity service for region-aware metrics.

---

## 9. Acceptance Criteria (Draft Gate List)

These are draft acceptance criteria. They should be converted into test cases and reviewed before sign-off.

| ID | Criterion |
|---|---|
| AC-9.1 | Parsing a supported file returns a CodeState-derived result; syntax errors are reported as warnings, not hard failures. |
| AC-9.2 | `/api/taxonomy` returns 12 categories and 65 subcategories. |
| AC-9.3 | Detection returns labeled hypotheses with category/subcategory information. |
| AC-9.4 | Candidate generation requires configuration and returns a clear status when unavailable. |
| AC-9.5 | Verification returns inconclusive when no comparison signal is available. |
| AC-9.6 | Benchmarking reports measured energy/timing for original and candidate where applicable. |
| AC-9.7 | Decision logic does not classify a candidate as improved unless verified and above the threshold. |
| AC-9.8 | History endpoint returns recorded decisions and does not filter to successes only. |
| AC-9.9 | Streamed endpoints emit progress/partial/result/error events and keep the UI informed. |
| AC-9.10 | The UI clearly distinguishes predicted impact and measured improvement. |
| AC-9.11 | Prediction and measurement remain separate in API fields and UI presentation. |
| AC-9.12 | Taxonomy/rule-base alignment can be checked and matcher selftests can be run. |

---

## 10. Open Items and Known Gaps

This draft was produced from repository inspection only. The following items should be resolved before this SRS is considered final:

1. **Frontend syntax error field gap:** README says the UI should surface `syntax_error` as a warning, but `frontend/lib/types.ts` does not yet include it. This affects parse view usability and should be reconciled.
2. **Config endpoint coverage:** Review whether every config item referenced in README is exposed and testable through the API or settings UI as intended.
3. **Operational runbook:** Starting/stopping services, API key handling, continuous measurement lifecycle, and failure modes should be documented in a separate operations guide.
4. **Test mapping:** Each requirement above should be mapped to concrete tests (unit, integration, and where useful end-to-end UI checks).
5. **CORS and deployment posture:** Review whether the current open CORS policy is acceptable for the intended deployment environment.
6. **CFG/EFG future work:** Decide whether/when the analysis library is integrated into the pipeline, and document the scope of that future feature.

---

## 11. Revision History

| Version | Date | Changes |
|---|---|---|
| 0.1 Draft | 2026-11-14 | Initial SRS generated from repository inspection. Functional coverage mapped to existing code/APIs; gaps and future work noted. |

---

*This is a draft SRS based on the current repository state. It should be reviewed against stakeholder expectations, acceptance tests and the final deployment context before being treated as authoritative.*
