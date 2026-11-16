# Energy Regression & Optimization Tracking in CI/CD — Working Demo

This document explains the CI/CD regression demo that was added to OASIS: what was
built, why it exists, how it works internally, and exactly how to run it.

---

## 1. The idea in one paragraph

OASIS already answers *"is this file energy-inefficient, and how could it be optimized?"*
for a single snapshot of code. That is useful once, but it is easy to close the tab and
never come back. The recurring use case is **pull requests**: a change lands, and someone
has to answer — *did this PR make the code worse?* This demo adds that second half:

1. store a **baseline** for a file (what its detections/measurements looked like before),
2. compare the **current version** of that file against the baseline,
3. report **what changed**, whether it is a **regression**, and **which OKEB strategies**
   apply to the new signals,
4. emit a **PR-style verdict** a reviewer can act on.

The design constraint was *smallest thing that works today*: it reuses the existing
detection pipeline and the existing decision thresholds, and it does **not** generate
candidates or invent measurements.

---

## 2. What was added

| Path | Type | Purpose |
| --- | --- | --- |
| `modules/optimization_decision/baseline.py` | new module | Baseline snapshot store + comparison entry point |
| `modules/optimization_decision/service.py` | extended | `BaselineSnapshot`, `RegressionResult`, `compare_to_baseline` (verdict logic) |
| `modules/optimization_decision/__init__.py` | extended | Re-exports the new baseline/regression API |
| `backend/routes_ci_regression.py` | new router | `/api/ci/*` endpoints for baseline management + regression checks |
| `backend/main.py` | extended | Mounts the new router |
| `deployments/demo_ci_regression.py` | new CLI | End-to-end demo you can run in one command |
| `deployments/samples/baseline.py`, `changed.py`, `demo_target.py` | new samples | Clean vs. regressed versions of the same function |
| `frontend/app/(app)/ci/page.tsx` | new page | `/ci` route in the dashboard |
| `frontend/components/ci/CiRegressionView.tsx` | new view | Guided capture → check → verdict UI, with a one-click demo |
| `frontend/lib/types.ts`, `frontend/lib/api.ts`, `frontend/components/AppShell.tsx` | extended | CI types, `apiDelete`, sidebar entry |
| `results/baseline_snapshots.json` | generated | The baseline store (created on first capture) |

Nothing in the existing detect → generate → verify → benchmark → decide pipeline was
changed. This is a parallel, smaller flow that reads from the same detection modules.

---

## 3. How it works

### 3.1 The flow

```
  ┌─────────────────────────────────────────────────────────────────┐
  │ 1. CAPTURE (once, e.g. on main)                                 │
  │    file ──► parse_code ──► detect_smells ──► snapshot           │
  │                                              │                  │
  │                                              ▼                  │
  │                              results/baseline_snapshots.json    │
  │                              keyed by absolute file path        │
  └─────────────────────────────────────────────────────────────────┘
                                    │
  ┌─────────────────────────────────▼───────────────────────────────┐
  │ 2. COMPARE (per PR)                                             │
  │    changed file ──► parse_code ──► detect_smells ──► current    │
  │                                                       │         │
  │    baseline detections ───────────────────────────────┤         │
  │                                                       ▼         │
  │                                              compare_to_baseline│
  │                                                       │         │
  │              ┌────────────────────────────────────────┴───┐     │
  │              ▼                       ▼                    ▼     │
  │        detection delta       measured energy delta     notes    │
  │              └───────────────────────┴────────────────────┘     │
  │                                      ▼                          │
  │                    verdict + relevant OKEB strategies           │
  │                                      ▼                          │
  │                    pr_message (paste into a PR comment)         │
  └─────────────────────────────────────────────────────────────────┘
```

### 3.2 How a detection is compared

Detectors emit records like:

```json
{
  "category_id": "C3",
  "subcategory_id": "C3.S1",
  "location": { "function": "has_target", "line": 13 },
  "description": "Using range(len(...)) instead of iterating the collection ...",
  "suggestion": "Iterate directly: 'for item in collection:'"
}
```

Each record is normalized to a comparison key of `(rule_id or subcategory_id, line)`, with
the line read from `location.line`. Two sets are built — baseline and current — and:

* `current − baseline` → **new detections** (the regression signal)
* `baseline − current` → **resolved detections** (improvement)

This is a presence/absence comparison, so it survives unstable line numbers and records
that carry no line at all (those compare as `(rule_id, None)`).

### 3.3 The verdict hierarchy

The rules are deliberately conservative — no evidence means no claim.

| Condition | `verdict` | `comparison_status` |
| --- | --- | --- |
| No stored baseline at all | `NO_BASELINE` | `INCONCLUSIVE` |
| New detections vs baseline | `REVIEW_REGRESSION_SIGNAL` | `DETECTION_REGRESSION` |
| Same detections | `NO_REGRESSION` | `UNCHANGED` |
| Detections resolved | `NO_REGRESSION` | `IMPROVED_DETECTION` |
| Measured energy gain ≥ threshold | `IMPROVED` | `MEASURED_IMPROVEMENT` |
| Measured energy loss ≥ threshold | `REGRESSION` | `MEASURED_REGRESSION` |
| Measured change inside noise floor | `NO_REGRESSION` | `WITHIN_NOISE` |

The threshold is `max(min_improvement_percent, MIN_NOISE_FLOOR_PERCENT)` — the same rule and
the same 2% noise floor the optimization decision module already uses. A **measured**
delta, when supplied, always overrides the detection-only verdict.

Note the wording of `REVIEW_REGRESSION_SIGNAL`: it says *review this*, not *this is
slower*. Detection evidence is a strong prior, not a measurement.

### 3.4 What a result carries

`RegressionResult.to_dict()` returns:

```json
{
  "file_path": "...",
  "baseline": { "snapshot_at": "...", "baseline_summary": {...}, "baseline_detections": [...] },
  "current_summary": { "detection_count": 1, "by_subcategory": { "C3.S1": 1 } },
  "current_detections": [ ... ],
  "measured_improvement_percent": null,
  "comparison_status": "DETECTION_REGRESSION",
  "verdict": "REVIEW_REGRESSION_SIGNAL",
  "notes": ["1 new detection(s) vs baseline.", "..."],
  "relevant_strategies": [
    {
      "rule_id": "C3.S1",
      "category_id": "C3",
      "subcategory_id": "C3.S1",
      "strategy": "Iterate directly: 'for item in collection:'",
      "function": "has_target",
      "line": 13,
      "description": "..."
    }
  ]
}
```

`relevant_strategies` is what links the regression back to **OKEB**: only the strategies
attached to *newly introduced* detections are surfaced, so the PR comment suggests fixes
for the change under review, not for pre-existing debt.

---

## 4. How to run it

### 4.1 One-time setup

The project's dependencies live in `venv/`. Activate it first — `tree_sitter`, `fastapi`
and friends are **not** importable from the bare system Python.

```bash
# Git Bash / macOS / Linux
cd OASIS
source venv/Scripts/activate      # Windows
# source venv/bin/activate        # macOS / Linux
```

```powershell
# PowerShell
cd OASIS
.\venv\Scripts\Activate.ps1
```

### 4.2 The demo (one command)

```bash
python deployments/demo_ci_regression.py
```

Expected output (abridged):

```
OASIS CI regression MVP demo
======================================================================
Baseline path   : .../deployments/samples/baseline.py
Changed path    : .../deployments/samples/changed.py

Captured baseline for: .../deployments/samples/baseline.py
Language: python
Detections: 0

Comparing: .../deployments/samples/changed.py (as .../deployments/samples/baseline.py)
File: `.../deployments/samples/baseline.py`
Verdict: REVIEW_REGRESSION_SIGNAL
- 1 new detection(s) vs baseline.
- Detections regressed vs baseline (1 new). The stored baseline does not contain a
  comparable measurement, so this is a detection signal, not a measured energy regression.
Relevant OKEB strategies:
- C3.S1 (line 13, has_target): Iterate directly: 'for item in collection:'

Baseline detections: 0
Current detections: 1

New vs baseline (1):
  + C3.S1 @ line 13 in has_target()
```

Read that as: *the changed file replaced `target in values` with
`for i in range(len(values))`, which is OKEB rule C3.S1, at line 13 of `has_target()` —
review before merging, and here is the fix.*

### 4.3 The CLI, other modes

```bash
# Capture a baseline for any Python file on disk
python deployments/demo_ci_regression.py --capture path/to/module.py --note "main @ abc123"

# Compare a file against the baseline already stored for it
python deployments/demo_ci_regression.py --compare path/to/module.py

# Capture a baseline for one file, then immediately compare a different file against it
# (this is exactly what the built-in demo does, just with explicit paths)
python deployments/demo_ci_regression.py --capture deployments/samples/baseline.py \
    --compare deployments/samples/changed.py

# Inspect the store
python deployments/demo_ci_regression.py --list

# Use different sample files
python deployments/demo_ci_regression.py --sample baseline.py --changed changed.py
```

`--compare` resolves the baseline by **file path**, so to simulate "same file, new
version" the built-in demo passes the baseline path as the comparison identity while
detecting on the changed file. In a real CI job the file path is simply the same in both
runs.

### 4.4 The HTTP API

Start the backend (either `./run.sh`, or directly):

```bash
uvicorn backend.main:app --host 127.0.0.1 --port 8000
# interactive docs: http://127.0.0.1:8000/docs
```

All routes are under `/api/ci`:

| Method | Route | Purpose |
| --- | --- | --- |
| `POST` | `/api/ci/baseline/capture` | Detect a file on disk and store it as the baseline |
| `POST` | `/api/ci/baseline/store` | Store a baseline you computed yourself |
| `GET` | `/api/ci/baseline` | List all stored baselines (newest first) |
| `GET` | `/api/ci/baseline/{file_path}` | Fetch one baseline |
| `GET` | `/api/ci/baseline/{file_path}/download` | Download one baseline as a CI artifact |
| `POST` | `/api/ci/baseline/{file_path}/refresh` | Bump its timestamp without changing data |
| `DELETE` | `/api/ci/baseline/{file_path}` | Remove a baseline |
| `POST` | `/api/ci/compare` | Full comparison result (JSON) |
| `POST` | `/api/ci/regressions` | Post the runs a CI job just produced; get only the regressions |
| `POST` | `/api/ci/regressions/check` | One file → verdict + ready-to-paste `pr_message` |

Walkthrough:

```bash
# 1. capture a baseline from main
curl -X POST http://127.0.0.1:8000/api/ci/baseline/capture \
  -H "Content-Type: application/json" \
  -d '{"file_path": "deployments/samples/baseline.py", "note": "main @ abc123"}'

# 2. PR check: compare current detections against that baseline
curl -X POST http://127.0.0.1:8000/api/ci/regressions/check \
  -H "Content-Type: application/json" \
  -d '{
        "file_path": "deployments/samples/baseline.py",
        "current_detections": [
          {
            "category_id": "C3",
            "subcategory_id": "C3.S1",
            "location": {"function": "has_target", "line": 13},
            "suggestion": "Iterate directly over the collection"
          }
        ]
      }'
```

Response (abridged):

```json
{
  "verdict": "REVIEW_REGRESSION_SIGNAL",
  "comparison_status": "DETECTION_REGRESSION",
  "pr_message": "File: `deployments/samples/baseline.py`\nVerdict: REVIEW_REGRESSION_SIGNAL\nNotes:\n- 1 new detection(s) vs baseline.\n...\nRelevant OKEB strategies:\n- C3.S1 (line 13, has_target): Iterate directly over the collection",
  "relevant_strategies": [ ... ]
}
```

```bash
# 3. all-in-one: post the runs the CI job produced
curl -X POST http://127.0.0.1:8000/api/ci/regressions \
  -H "Content-Type: application/json" \
  -d '{"runs": [{"file_path": "deployments/samples/baseline.py", "current_detections": [ ... ]}]}'
# → {"count": 1, "checked": 1, "skipped_no_baseline": [], "regressions": [ ... ]}
```

Files with no stored baseline are listed in `skipped_no_baseline` rather than being
reported as clean.

### 4.5 Supplying a real measurement

If your CI job has a benchmark number for the file (joules, energy-per-run, whatever
`baseline_summary` stores under `mean_energy_joules`), pass it. The measured delta wins
over detection evidence:

```bash
curl -X POST http://127.0.0.1:8000/api/ci/compare \
  -H "Content-Type: application/json" \
  -d '{"file_path": "deployments/samples/baseline.py", "measured_improvement_percent": -9.5}'
# → REGRESSION / MEASURED_REGRESSION

# -1.0% is inside the 2% noise floor
# → NO_REGRESSION / WITHIN_NOISE
```

`measured_improvement_percent` is positive for a gain and negative for a regression.

### 4.6 The dashboard page

Everything above also has a UI, which is the shortest way to see what the feature does.
Start the backend (port 8000), then the frontend:

```bash
cd frontend
npm install      # first time only
npm run dev      # http://localhost:3000
```

`./run.sh` starts both at once if you prefer. Open **CI regression** under *More tools* in
the sidebar, or go straight to <http://localhost:3000/ci>.

The page is a three-step flow:

1. **Baseline** — path of the unchanged file, then *Capture baseline*. OASIS runs the
detectors and stores how many detections it found.
2. **Check a change** — path of the new version (defaults to the same file; point it at
   another file to simulate a PR without editing anything), plus an optional measured
   energy change.
3. **Result** — a plain-English verdict, baseline vs. current detection counts, a
   new/resolved detection diff, the OKEB strategies for what is new, and the exact PR
   comment with a copy button.

Press **Run the built-in demo** to do all of it with `deployments/samples/baseline.py` and
`changed.py`: it captures the baseline, detects the regression, and shows
`REVIEW_REGRESSION_SIGNAL` with `C3.S1 · line 13 · has_target`. The *Stored baselines*
card lists everything captured and can delete entries.

Paths are resolved by the backend, so they are relative to the OASIS project root — the
backend must be running from there for the sample paths to resolve.

---

## 5. Where the data lives

`results/baseline_snapshots.json`, keyed by absolute file path:

```json
{
  "/abs/path/deployments/samples/baseline.py": {
    "file_path": "/abs/path/deployments/samples/baseline.py",
    "snapshot_at": "2026-11-14T15:14:07.026905+00:00",
    "baseline_summary": { "detection_count": 0, "by_subcategory": {} },
    "baseline_detections": [],
    "baseline_command": "",
    "note": "CI MVP demo baseline"
  }
}
```

A snapshot with **zero** detections is still a real baseline — a clean file is a valid
reference point, which is why `detection_summary` always returns a non-empty dict. Delete
the file (or `DELETE /api/ci/baseline/{path}`) to reset the demo.

---

## 6. Known limitations

These are deliberate scope cuts, not hidden bugs:

1. **Detection evidence is not measurement.** The sample flow passes
   `measured_improvement_percent = None`, so the demo verdict is
   `REVIEW_REGRESSION_SIGNAL`, not a proven energy regression. Producing a real
   `REGRESSION` needs a runnable target project to benchmark.
2. **Python-only baseline capture from disk.** `POST /api/ci/baseline/capture` returns a
   400 for other languages; the detection pipeline currently only handles Python there.
   You can still `POST /api/ci/baseline/store` with precomputed detections for other
   languages.
3. **Comparison is presence/absence per `(rule, line)`.** A detection that merely moves
   down the file counts as one resolved + one new. It is a signal, not a diff.
4. **Single-file scope.** No cross-file or project-wide energy budget yet.
5. **The store is a JSON file.** Fine for one machine and a demo; not concurrent-safe and
   not a shared service.

---

## 7. Sensible next steps

* Benchmark a runnable sample project so the demo can emit a true `REGRESSION`.
* Wrap `POST /api/ci/regressions/check` in a GitHub Actions job that fails the PR on
  `REGRESSION` and warns on `REVIEW_REGRESSION_SIGNAL`.
* Fold `REVIEW_REGRESSION_SIGNAL` into the optimization prioritization/ranking idea, so
  several regressions in one PR are ordered by expected energy impact.
* Show the verdict and `relevant_strategies` in the workspace UI next to scan findings.
