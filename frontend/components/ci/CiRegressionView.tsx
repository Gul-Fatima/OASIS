"use client";

/**
 * CI regression check.
 *
 * The point of this page is to make the CI/CD story visible without a terminal:
 * capture a baseline for a file, then check a newer version of it and read a
 * verdict a reviewer could act on. The "Run the built-in demo" button does the
 * whole thing with the sample files that ship with the repo.
 *
 * Detection is static analysis, so the page never calls a detection signal a
 * measured regression — that wording is reserved for a supplied measurement.
 */

import { useCallback, useEffect, useState } from "react";

import { useWorkspace } from "@/components/workspace/WorkspaceContext";
import {
  Alert,
  Badge,
  Card,
  EmptyState,
  Field,
  KeyValue,
  MetricCard,
  PageHeader,
  SectionHeader,
  Spinner,
  buttonDanger,
  buttonGhost,
  buttonPrimary,
  inputClass,
  type Tone,
} from "@/components/ui";
import { apiDelete, apiGet, apiPost } from "@/lib/api";
import { formatInteger, formatSignedPercent } from "@/lib/format";
import type {
  BaselineCaptureResponse,
  BaselineListResponse,
  BaselineSnapshotRecord,
  CiCompareResult,
  Detection,
} from "@/lib/types";

const DEMO_BASELINE = "deployments/samples/baseline.py";
const DEMO_CHANGED = "deployments/samples/changed.py";

type Busy = null | "capture" | "check" | "demo" | "delete";

/* ------------------------------------------------------------------
   VERDICT PRESENTATION
   ------------------------------------------------------------------ */

type VerdictCopy = { tone: Tone; label: string; summary: string };

function verdictCopy(verdict: string, status: string): VerdictCopy {
  switch (verdict) {
    case "REVIEW_REGRESSION_SIGNAL":
      return {
        tone: "danger",
        label: "Review before merging",
        summary:
          "New energy-relevant patterns appeared compared with the baseline. " +
          "This is a static signal, not a measurement, so the PR should be reviewed.",
      };
    case "REGRESSION":
      return {
        tone: "danger",
        label: "Measured regression",
        summary:
          "Measured energy use is worse than the baseline by more than the noise floor.",
      };
    case "IMPROVED":
      return {
        tone: "accent",
        label: "Measured improvement",
        summary:
          "Measured energy use is better than the baseline by more than the noise floor.",
      };
    case "NO_BASELINE":
      return {
        tone: "warn",
        label: "No baseline yet",
        summary:
          "Nothing is stored for this file, so there is nothing to compare against. " +
          "Capture a baseline for the unchanged version first.",
      };
    case "NO_REGRESSION":
      if (status === "WITHIN_NOISE") {
        return {
          tone: "info",
          label: "No meaningful change",
          summary:
            "The measured difference is inside the noise floor, so it is not a regression.",
        };
      }
      if (status === "IMPROVED_DETECTION") {
        return {
          tone: "accent",
          label: "Cleaner than baseline",
          summary:
            "Detections present in the baseline are gone. This change looks better, not worse.",
        };
      }
      return {
        tone: "muted",
        label: "Unchanged",
        summary: "The same detections as the baseline — nothing new to review.",
      };
    default:
      return { tone: "muted", label: verdict, summary: "No interpretation available." };
  }
}

/* ------------------------------------------------------------------
   DETECTION DIFF
   ------------------------------------------------------------------ */

/** Same comparison key the backend uses: (rule / subcategory, line). */
function detectionKey(detection: Detection): string {
  const rule = detection.subcategory_id || detection.category_id || "unknown";
  const line = detection.location?.line ?? null;
  return `${rule}|${line ?? ""}`;
}

function detectionLabel(detection: Detection): string {
  const rule = detection.subcategory_id || detection.category_id || "detection";
  const where: string[] = [];
  if (detection.location?.line) where.push(`line ${detection.location.line}`);
  if (detection.location?.function) where.push(detection.location.function);
  return where.length > 0 ? `${rule} · ${where.join(" · ")}` : rule;
}

/* ------------------------------------------------------------------
   VIEW
   ------------------------------------------------------------------ */

export function CiRegressionView() {
  const { settings } = useWorkspace();

  const [baselinePath, setBaselinePath] = useState("");
  const [comparePath, setComparePath] = useState("");
  const [measured, setMeasured] = useState("");

  const [busy, setBusy] = useState<Busy>(null);
  const [error, setError] = useState<string | null>(null);

  const [captured, setCaptured] = useState<BaselineCaptureResponse | null>(null);
  const [result, setResult] = useState<CiCompareResult | null>(null);
  const [baselines, setBaselines] = useState<BaselineSnapshotRecord[]>([]);
  const [copied, setCopied] = useState(false);

  const loadBaselines = useCallback(async () => {
    try {
      const response = await apiGet<BaselineListResponse>("/api/ci/baseline");
      setBaselines(response.snapshots ?? []);
    } catch {
      /* the page still works without the list */
    }
  }, []);

  useEffect(() => {
    const initial = settings.filePath || settings.projectPath || "";
    setBaselinePath(initial);
    setComparePath(initial);
    void loadBaselines();
  }, [settings.filePath, settings.projectPath, loadBaselines]);

  const detectedBaseline = baselines.find((row) => row.file_path === baselinePath);

  async function captureBaseline(path: string, note?: string) {
    const response = await apiPost<BaselineCaptureResponse>("/api/ci/baseline/capture", {
      file_path: path,
      note: note ?? null,
    });
    setCaptured(response);
    await loadBaselines();
    return response;
  }

  async function detectFile(path: string): Promise<Detection[]> {
    const response = await apiPost<{ detections: Detection[] }>("/api/detect", {
      file_path: path,
      language: "auto",
    });
    return response.detections ?? [];
  }

  async function check(baseline: string, current: string, measuredPercent: number | null) {
    const detections = await detectFile(current);
    const response = await apiPost<CiCompareResult>("/api/ci/regressions/check", {
      file_path: baseline,
      current_detections: detections,
      measured_improvement_percent: measuredPercent,
      min_improvement_percent: 5.0,
    });
    setResult(response);
    setCopied(false);
    return response;
  }

  function parseMeasured(): number | null {
    if (measured.trim() === "") return null;
    const value = Number(measured);
    return Number.isFinite(value) ? value : null;
  }

  async function run(
    kind: Exclude<Busy, null | "delete">,
    action: () => Promise<unknown>,
  ) {
    setBusy(kind);
    setError(null);
    try {
      await action();
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : String(caught));
    } finally {
      setBusy(null);
    }
  }

  function onCapture() {
    if (!baselinePath.trim()) {
      setError("Enter the path of the file to use as the baseline.");
      return;
    }
    void run("capture", async () => {
      setResult(null);
      await captureBaseline(baselinePath.trim(), `Captured from the CI page`);
      if (!comparePath.trim()) setComparePath(baselinePath.trim());
    });
  }

  function onCheck() {
    if (!baselinePath.trim() || !comparePath.trim()) {
      setError("Enter both a baseline file and the current version to check.");
      return;
    }
    void run("check", () => check(baselinePath.trim(), comparePath.trim(), parseMeasured()));
  }

  function onDemo() {
    void run("demo", async () => {
      setBaselinePath(DEMO_BASELINE);
      setComparePath(DEMO_CHANGED);
      setMeasured("");
      setResult(null);
      await captureBaseline(DEMO_BASELINE, "Built-in CI demo baseline");
      await check(DEMO_BASELINE, DEMO_CHANGED, null);
    });
  }

  async function onDelete(path: string) {
    setBusy("delete");
    setError(null);
    try {
      await apiDelete(`/api/ci/baseline/${path.split("/").map(encodeURIComponent).join("/")}`);
      if (result?.file_path === path) setResult(null);
      setCaptured(null);
      await loadBaselines();
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : String(caught));
    } finally {
      setBusy(null);
    }
  }

  async function copyMessage() {
    if (!result) return;
    try {
      await navigator.clipboard.writeText(result.pr_message);
      setCopied(true);
      window.setTimeout(() => setCopied(false), 2000);
    } catch {
      setError("Could not copy — select the message and copy it manually.");
    }
  }

  const copy = result ? verdictCopy(result.verdict, result.comparison_status) : null;

  const baselineDetections = result?.baseline?.baseline_detections ?? [];
  const currentDetections = result?.current_detections ?? [];
  const baselineKeys = new Set(baselineDetections.map(detectionKey));
  const currentKeys = new Set(currentDetections.map(detectionKey));
  const newDetections = currentDetections.filter((d) => !baselineKeys.has(detectionKey(d)));
  const resolvedDetections = baselineDetections.filter((d) => !currentKeys.has(detectionKey(d)));
  const baselineCount =
    result?.baseline?.baseline_summary?.detection_count ?? baselineDetections.length;

  return (
    <>
      <PageHeader
        overline="CI / CD"
        title="Energy regression check"
        description="Store what a file looked like before, then check a change against it. The result says whether the change should be reviewed before merging, and which OKEB strategies apply to what changed."
        actions={
          <button type="button" className={buttonGhost} disabled={busy !== null} onClick={onDemo}>
            {busy === "demo" ? "Running demo…" : "Run the built-in demo"}
          </button>
        }
      />

      {/* ---------------- HOW IT WORKS ---------------- */}
      <Card className="mb-5">
        <ol className="grid grid-cols-1 gap-4 text-sm sm:grid-cols-3">
          {[
            {
              n: "1",
              title: "Capture a baseline",
              body: "OASIS runs its detectors on the unchanged file and stores the result.",
            },
            {
              n: "2",
              title: "Check the change",
              body: "The same detectors run on the new version of the file, and the two runs are compared.",
            },
            {
              n: "3",
              title: "Read the verdict",
              body: "New patterns become a review signal, with the OKEB strategies that apply to them.",
            },
          ].map((step) => (
            <li key={step.n} className="flex gap-3">
              <span className="flex h-6 w-6 shrink-0 items-center justify-center rounded-full bg-accent-soft text-[11px] font-bold text-accent">
                {step.n}
              </span>
              <span className="min-w-0">
                <span className="block font-semibold text-ink">{step.title}</span>
                <span className="mt-0.5 block text-xs leading-relaxed text-muted">{step.body}</span>
              </span>
            </li>
          ))}
        </ol>
        <p className="mt-4 border-t border-line pt-3 text-[11px] leading-relaxed text-muted">
          Paths are resolved by the backend, so they are relative to the OASIS project root.
          Detection is static analysis — a new detection is a signal to review, not proof that
          the change uses more energy.
        </p>
      </Card>

      {error ? (
        <div className="mb-5">
          <Alert tone="danger" title="That did not work">
            {error}
          </Alert>
        </div>
      ) : null}

      <div className="grid grid-cols-1 gap-5 lg:grid-cols-[minmax(0,360px)_minmax(0,1fr)]">
        {/* ---------------- FORM ---------------- */}
        <div className="space-y-4">
          <Card>
            <SectionHeader
              overline="Step 1"
              title="Baseline"
              description="The file as it is on main."
            />
            <div className="space-y-3">
              <Field label="Baseline file path" htmlFor="ci-baseline">
                <input
                  id="ci-baseline"
                  className={inputClass}
                  value={baselinePath}
                  onChange={(event) => setBaselinePath(event.target.value)}
                  placeholder="deployments/samples/baseline.py"
                  spellCheck={false}
                />
              </Field>

              <button
                type="button"
                className={`${buttonPrimary} w-full`}
                disabled={busy !== null}
                onClick={onCapture}
              >
                {busy === "capture" ? "Capturing…" : "Capture baseline"}
              </button>

              {captured ? (
                <p className="text-[11px] leading-relaxed text-accent">
                  Stored {captured.baseline_detection_count} detection
                  {captured.baseline_detection_count === 1 ? "" : "s"} for{" "}
                  <span className="font-mono">{captured.file_path}</span>.
                </p>
              ) : detectedBaseline ? (
                <p className="text-[11px] leading-relaxed text-muted">
                  A baseline is already stored ({formatInteger(
                    detectedBaseline.baseline_summary?.detection_count ?? 0,
                  )}{" "}
                  detections). Capturing again replaces it.
                </p>
              ) : (
                <p className="text-[11px] leading-relaxed text-muted">
                  No baseline stored yet for this path.
                </p>
              )}
            </div>
          </Card>

          <Card>
            <SectionHeader
              overline="Step 2"
              title="Check a change"
              description="The new version, measured against the baseline above."
            />
            <div className="space-y-3">
              <Field
                label="Current file path"
                htmlFor="ci-current"
                hint="Defaults to the same file. Pick another file to simulate a change without editing anything."
              >
                <input
                  id="ci-current"
                  className={inputClass}
                  value={comparePath}
                  onChange={(event) => setComparePath(event.target.value)}
                  placeholder="deployments/samples/changed.py"
                  spellCheck={false}
                />
              </Field>

              <Field
                label="Measured energy change (optional)"
                htmlFor="ci-measured"
                hint="From your own benchmark. Positive is an improvement, negative is a regression. Leave empty if you only have detections."
              >
                <input
                  id="ci-measured"
                  className={inputClass}
                  value={measured}
                  onChange={(event) => setMeasured(event.target.value)}
                  placeholder="e.g. -9.5"
                  inputMode="decimal"
                />
              </Field>

              <button
                type="button"
                className={`${buttonPrimary} w-full`}
                disabled={busy !== null}
                onClick={onCheck}
              >
                {busy === "check" ? "Checking…" : "Check for regression"}
              </button>
            </div>
          </Card>
        </div>

        {/* ---------------- RESULT ---------------- */}
        <div className="space-y-4">
          {!result ? (
            <Card className="h-full">
              <EmptyState
                icon="⇄"
                title="No check run yet"
                message="Capture a baseline, then check a change. Or press “Run the built-in demo” to see the whole flow with the sample files."
              />
              {busy === "demo" || busy === "check" ? (
                <div className="mt-4 flex justify-center">
                  <Spinner label="Running detectors…" />
                </div>
              ) : null}
            </Card>
          ) : (
            <>
              <Card
                className={
                  copy?.tone === "danger"
                    ? "border-danger/40"
                    : copy?.tone === "accent"
                      ? "border-accent/40"
                      : undefined
                }
              >
                <div className="mb-3 flex flex-wrap items-center gap-2">
                  <Badge tone={copy?.tone ?? "muted"} className="text-xs">
                    {copy?.label}
                  </Badge>
                  <span className="font-mono text-[10px] uppercase tracking-wide text-muted">
                    {result.verdict} · {result.comparison_status}
                  </span>
                </div>

                <p className="max-w-2xl text-sm leading-relaxed text-ink/90">{copy?.summary}</p>

                <div className="mt-4 grid grid-cols-2 gap-3 lg:grid-cols-4">
                  <MetricCard
                    label="Baseline"
                    value={formatInteger(baselineCount)}
                    unit="detections"
                    tone="muted"
                  />
                  <MetricCard
                    label="Current"
                    value={formatInteger(currentDetections.length)}
                    unit="detections"
                  />
                  <MetricCard
                    label="New"
                    value={formatInteger(newDetections.length)}
                    tone={newDetections.length > 0 ? "danger" : "muted"}
                    hint={resolvedDetections.length > 0 ? `${resolvedDetections.length} resolved` : undefined}
                  />
                  <MetricCard
                    label="Measured"
                    value={
                      result.measured_improvement_percent == null
                        ? "—"
                        : formatSignedPercent(result.measured_improvement_percent)
                    }
                    tone={
                      result.measured_improvement_percent == null
                        ? "muted"
                        : result.measured_improvement_percent < 0
                          ? "danger"
                          : "accent"
                    }
                    hint={
                      result.measured_improvement_percent == null
                        ? "no benchmark supplied"
                        : "vs baseline, 2% noise floor"
                    }
                  />
                </div>

                {result.notes?.length > 0 ? (
                  <ul className="mt-4 space-y-1 text-xs leading-relaxed text-muted">
                    {result.notes.map((note) => (
                      <li key={note}>· {note}</li>
                    ))}
                  </ul>
                ) : null}
              </Card>

              {/* what changed */}
              <Card>
                <SectionHeader
                  overline="What changed"
                  title="Detections vs baseline"
                  description={`Compared as (rule, line) pairs, so a pattern that only moved counts as one resolved and one new signal.`}
                />
                {newDetections.length === 0 && resolvedDetections.length === 0 ? (
                  <p className="text-sm text-muted">
                    The detection set is identical to the baseline.
                  </p>
                ) : (
                  <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
                    <div>
                      <p className="overline mb-2 text-danger">
                        New ({newDetections.length})
                      </p>
                      {newDetections.length === 0 ? (
                        <p className="text-xs text-muted">Nothing new.</p>
                      ) : (
                        <ul className="space-y-1.5">
                          {newDetections.map((detection) => (
                            <li
                              key={`new-${detectionKey(detection)}`}
                              className="rounded-lg border border-danger/30 bg-danger-soft/30 px-2.5 py-1.5"
                            >
                              <span className="block font-mono text-[11px] text-ink">
                                + {detectionLabel(detection)}
                              </span>
                              {detection.suggestion ? (
                                <span className="mt-0.5 block text-[11px] leading-relaxed text-muted">
                                  {detection.suggestion}
                                </span>
                              ) : null}
                            </li>
                          ))}
                        </ul>
                      )}
                    </div>
                    <div>
                      <p className="overline mb-2 text-accent">
                        Resolved ({resolvedDetections.length})
                      </p>
                      {resolvedDetections.length === 0 ? (
                        <p className="text-xs text-muted">Nothing resolved.</p>
                      ) : (
                        <ul className="space-y-1.5">
                          {resolvedDetections.map((detection) => (
                            <li
                              key={`resolved-${detectionKey(detection)}`}
                              className="rounded-lg border border-line bg-surface-2/40 px-2.5 py-1.5"
                            >
                              <span className="block font-mono text-[11px] text-muted line-through">
                                − {detectionLabel(detection)}
                              </span>
                            </li>
                          ))}
                        </ul>
                      )}
                    </div>
                  </div>
                )}
              </Card>

              {/* strategies */}
              <Card>
                <SectionHeader
                  overline="OKEB"
                  title="Relevant strategies"
                  description="Only strategies attached to newly introduced detections are listed, so the suggestion applies to this change rather than to pre-existing debt."
                />
                {result.relevant_strategies?.length > 0 ? (
                  <ul className="space-y-2">
                    {result.relevant_strategies.map((strategy, index) => (
                      <li
                        key={`${strategy.rule_id ?? strategy.subcategory_id ?? "rule"}-${index}`}
                        className="rounded-lg border border-line bg-surface-2/40 px-3 py-2"
                      >
                        <div className="flex flex-wrap items-center gap-2">
                          <span className="font-mono text-[11px] font-semibold text-accent">
                            {strategy.rule_id ?? strategy.subcategory_id}
                          </span>
                          {strategy.subcategory_name ? (
                            <span className="text-[11px] text-muted">
                              {strategy.subcategory_name}
                            </span>
                          ) : null}
                          {strategy.severity ? (
                            <span className="ml-auto text-[10px] uppercase tracking-wide text-muted">
                              {strategy.severity}
                            </span>
                          ) : null}
                        </div>
                        <p className="mt-1 text-xs leading-relaxed text-ink/90">
                          {strategy.strategy || strategy.description || "Review this pattern."}
                        </p>
                        {strategy.line || strategy.function ? (
                          <p className="mt-0.5 font-mono text-[10px] text-muted">
                            {strategy.function ? `${strategy.function}()` : "file level"}
                            {strategy.line ? ` · line ${strategy.line}` : ""}
                          </p>
                        ) : null}
                      </li>
                    ))}
                  </ul>
                ) : (
                  <p className="text-sm text-muted">
                    No strategies — there is nothing new to fix in this change.
                  </p>
                )}
              </Card>

              {/* PR message */}
              <Card>
                <SectionHeader
                  overline="For the pull request"
                  title="PR comment"
                  description="Exactly what a CI job would post. Copy it into the PR."
                  actions={
                    <button type="button" className={buttonGhost} onClick={() => void copyMessage()}>
                      {copied ? "Copied" : "Copy"}
                    </button>
                  }
                />
                <pre className="overflow-auto rounded-lg border border-line bg-canvas p-3 font-mono text-[11px] leading-relaxed whitespace-pre-wrap text-ink/90">
                  {result.pr_message}
                </pre>
                <details className="mt-3 rounded-lg border border-line bg-surface-2/30 px-3 py-2">
                  <summary className="cursor-pointer text-xs font-medium text-muted">
                    How is the verdict decided?
                  </summary>
                  <div className="mt-2 text-[11px] leading-relaxed text-muted">
                    <p>
                      A supplied measurement wins: losing at least the threshold (default 5%, never
                      below the 2% noise floor) is <code className="text-ink">REGRESSION</code>,
                      gaining that much is <code className="text-ink">IMPROVED</code>, and anything
                      smaller is <code className="text-ink">WITHIN_NOISE</code>.
                    </p>
                    <p className="mt-1">
                      Without a measurement, new detections are{" "}
                      <code className="text-ink">REVIEW_REGRESSION_SIGNAL</code>, fewer detections
                      are <code className="text-ink">IMPROVED_DETECTION</code>, and no change is{" "}
                      <code className="text-ink">UNCHANGED</code>. No stored baseline is always{" "}
                      <code className="text-ink">NO_BASELINE</code>.
                    </p>
                  </div>
                </details>
              </Card>
            </>
          )}
        </div>
      </div>

      {/* ---------------- STORED BASELINES ---------------- */}
      <div className="mt-6">
        <Card>
          <SectionHeader
            overline="Store"
            title="Stored baselines"
            description="results/baseline_snapshots.json — one entry per file path."
            actions={
              <button
                type="button"
                className={buttonGhost}
                disabled={busy !== null}
                onClick={() => void loadBaselines()}
              >
                Refresh
              </button>
            }
          />
          {baselines.length === 0 ? (
            <EmptyState
              icon="🗂"
              title="No baselines stored"
              message="Capture one above, or run the built-in demo to create the first entry."
            />
          ) : (
            <ul className="space-y-2">
              {baselines.map((row) => (
                <li
                  key={row.file_path}
                  className="flex flex-wrap items-center gap-3 rounded-lg border border-line bg-surface-2/40 px-3 py-2"
                >
                  <div className="min-w-0 flex-1">
                    <p className="truncate font-mono text-[11px] text-ink" title={row.file_path}>
                      {row.file_path}
                    </p>
                    <p className="mt-0.5 text-[10px] text-muted">
                      {formatInteger(row.baseline_summary?.detection_count ?? 0)} detections
                      {row.note ? ` · ${row.note}` : ""}
                    </p>
                  </div>
                  <KeyValue
                    items={[
                      {
                        label: "Captured",
                        value: row.snapshot_at
                          ? new Date(row.snapshot_at).toLocaleString()
                          : "—",
                      },
                    ]}
                    columns={1}
                  />
                  <button
                    type="button"
                    className={`${buttonDanger} px-2.5 py-1 text-xs`}
                    disabled={busy !== null}
                    onClick={() => void onDelete(row.file_path)}
                  >
                    Delete
                  </button>
                </li>
              ))}
            </ul>
          )}
        </Card>
      </div>
    </>
  );
}
