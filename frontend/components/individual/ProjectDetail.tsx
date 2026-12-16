"use client";

import Link from "next/link";
import { useCallback, useEffect, useState, type ChangeEvent } from "react";

import {
  Alert,
  Badge,
  Card,
  CodeBlock,
  EmptyState,
  PageHeader,
  SectionHeader,
  Spinner,
  buttonDanger,
  buttonGhost,
  buttonPrimary,
} from "@/components/ui";
import {
  downloadProjectReport,
  individualDelete,
  individualGet,
  individualPost,
  readProjectFile,
  uploadProjectFile,
  type OptimizationCandidate,
  type ProjectDetail as ProjectDetailData,
  type ProjectFile,
  type ProjectFinding,
} from "@/lib/individualApi";

function bytes(value: number | null): string {
  if (value == null) return "Size unavailable";
  if (value < 1024) return `${value} B`;
  if (value < 1024 * 1024) return `${(value / 1024).toFixed(1)} KB`;
  return `${(value / (1024 * 1024)).toFixed(1)} MB`;
}

function severityTone(value: string | null): "danger" | "warn" | "info" | "muted" {
  switch (value?.toLowerCase()) {
    case "critical":
    case "high":
      return "danger";
    case "medium":
      return "warn";
    case "low":
      return "info";
    default:
      return "muted";
  }
}

export function ProjectDetail({ projectId }: { projectId: string }) {
  const [detail, setDetail] = useState<ProjectDetailData | null>(null);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [preview, setPreview] = useState<{ file: ProjectFile; source: string } | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      setDetail(await individualGet<ProjectDetailData>(`/api/user/projects/${encodeURIComponent(projectId)}`));
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : String(caught));
    } finally {
      setLoading(false);
    }
  }, [projectId]);

  useEffect(() => {
    void load();
  }, [load]);

  async function uploadFiles(event: ChangeEvent<HTMLInputElement>) {
    const files = Array.from(event.target.files ?? []);
    event.target.value = "";
    if (!files.length) return;
    setBusy("upload");
    setError(null);
    try {
      for (const file of files) await uploadProjectFile(projectId, file);
      await load();
    } catch (caught) {
      const message = caught instanceof Error ? caught.message : String(caught);
      await load();
      setError(message);
    } finally {
      setBusy(null);
    }
  }

  async function runAnalysis() {
    setBusy("analysis");
    setError(null);
    try {
      await individualPost(`/api/user/projects/${encodeURIComponent(projectId)}/analyze`);
      await load();
      document.getElementById("project-findings")?.scrollIntoView({ behavior: "smooth", block: "start" });
    } catch (caught) {
      const message = caught instanceof Error ? caught.message : String(caught);
      await load();
      setError(message);
    } finally {
      setBusy(null);
    }
  }

  async function removeFile(file: ProjectFile) {
    if (!window.confirm(`Remove "${file.file_name}" and its findings/candidates from this project?`)) return;
    setBusy(`remove:${file.id}`);
    setError(null);
    try {
      await individualDelete(`/api/user/projects/${encodeURIComponent(projectId)}/files/${encodeURIComponent(file.id)}`);
      await load();
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : String(caught));
    } finally {
      setBusy(null);
    }
  }

  async function openFile(file: ProjectFile) {
    setBusy(`preview:${file.id}`);
    setError(null);
    try {
      setPreview({ file, source: await readProjectFile(projectId, file.id) });
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : String(caught));
    } finally {
      setBusy(null);
    }
  }

  async function createCandidates(finding: ProjectFinding) {
    setBusy(`candidate:${finding.id}`);
    setError(null);
    try {
      await individualPost(
        `/api/user/projects/${encodeURIComponent(projectId)}/findings/${encodeURIComponent(finding.id)}/candidates`,
      );
      await load();
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : String(caught));
    } finally {
      setBusy(null);
    }
  }

  async function decide(candidate: OptimizationCandidate, decision: "ACCEPTED" | "REJECTED") {
    setBusy(`decision:${candidate.id}`);
    setError(null);
    try {
      await individualPost(
        `/api/user/projects/${encodeURIComponent(projectId)}/candidates/${encodeURIComponent(candidate.id)}/decision`,
        { decision },
      );
      await load();
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : String(caught));
    } finally {
      setBusy(null);
    }
  }

  async function downloadReport() {
    setBusy("report");
    setError(null);
    try {
      await downloadProjectReport(projectId);
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : String(caught));
    } finally {
      setBusy(null);
    }
  }

  if (loading && !detail) {
    return <div className="rounded-xl border border-line bg-surface px-5 py-8 text-center"><Spinner label="Loading project…" /></div>;
  }
  if (!detail) {
    return (
      <>
        <PageHeader overline="Individual workspace" title="Project unavailable" actions={<Link href="/projects" className={buttonGhost}>Back to projects</Link>} />
        {error ? <Alert tone="danger" title="Could not load project">{error}</Alert> : null}
      </>
    );
  }

  return (
    <>
      <PageHeader
        overline={`${detail.project.programming_language} project`}
        title={detail.project.name}
        description={detail.project.description || "Manage source files, analysis runs, and optimization candidates for this project."}
        actions={
          <>
            <Link href="/projects" className={buttonGhost}>All projects</Link>
            <button type="button" className={buttonGhost} onClick={() => void downloadReport()} disabled={busy === "report"}>
              {busy === "report" ? "Preparing…" : "Download report"}
            </button>
          </>
        }
      />

      {error ? (
        <div className="mb-5">
          <Alert tone="danger" title="Project action failed">{error}</Alert>
        </div>
      ) : null}

      <div id="source-analysis">
        <Card className="mb-6">
        <div className="flex flex-wrap items-center justify-between gap-4">
          <div className="flex flex-wrap gap-5 text-xs">
            <span><strong className="text-ink">{detail.files.length}</strong><span className="ml-1.5 text-muted">source files</span></span>
            <span><strong className="text-ink">{detail.analyses.length}</strong><span className="ml-1.5 text-muted">analysis runs</span></span>
            <span><strong className="text-ink">{detail.findings.length}</strong><span className="ml-1.5 text-muted">findings</span></span>
            <span><strong className="text-ink">{detail.candidates.length}</strong><span className="ml-1.5 text-muted">candidates</span></span>
            <span><strong className="text-ink">{detail.benchmarks.length}</strong><span className="ml-1.5 text-muted">benchmarks</span></span>
          </div>
          <div className="flex flex-wrap gap-2">
            <label className={`${buttonGhost} cursor-pointer`}>
              {busy === "upload" ? "Uploading…" : "Upload files / ZIP"}
              <input type="file" className="sr-only" multiple accept=".zip,.py,.js,.jsx,.ts,.tsx,.java,.c,.h,.cpp,.hpp,.go,.rs,.php,.rb,.swift,.kt,.cs,.sql,.sh,.html,.css,.json,.yaml,.yml,.toml,.md"
                onChange={(event) => void uploadFiles(event)} disabled={busy !== null} />
            </label>
            <button type="button" className={buttonPrimary} onClick={() => void runAnalysis()}
              disabled={busy !== null || detail.files.length === 0}>
              {busy === "analysis" ? "Analyzing…" : "Analyze source"}
            </button>
          </div>
        </div>
        <p className="mt-4 border-t border-line pt-3 text-[11px] leading-relaxed text-muted">
          Source files are private to your account. Static energy-smell analysis currently processes Python files; other uploaded files are retained and listed but reported as unsupported by this analyzer. Generating an AI candidate sends the associated Python source to the configured model provider.
        </p>
        </Card>
      </div>

      <SectionHeader overline="Source code" title="Uploaded files" description="Upload individual source files or a ZIP archive. Files are stored outside the public web root." />
      {detail.files.length === 0 ? (
        <div className="mb-6"><EmptyState icon="⇧" title="No source files" message="Upload one or more files, or a ZIP archive, to analyze this project." /></div>
      ) : (
        <Card className="mb-6 overflow-x-auto p-0">
          <table className="w-full min-w-[35rem] border-collapse text-left text-xs">
            <thead className="bg-surface-2 text-muted">
              <tr>{["File", "Type", "Size", "Uploaded", "Actions"].map((item) => <th key={item} className="px-4 py-3 font-semibold">{item}</th>)}</tr>
            </thead>
            <tbody>
              {detail.files.map((file) => (
                <tr key={file.id} className="border-t border-line/70">
                  <td className="max-w-[22rem] truncate px-4 py-3 font-medium text-ink" title={file.file_name}>{file.file_name}</td>
                  <td className="px-4 py-3 text-muted">{file.file_type || "—"}</td>
                  <td className="px-4 py-3 text-muted">{bytes(file.file_size)}</td>
                  <td className="px-4 py-3 text-muted">{file.uploaded_at ? new Date(file.uploaded_at).toLocaleString() : "—"}</td>
                  <td className="px-4 py-3">
                    <div className="flex gap-2">
                      <button type="button" className="font-semibold text-accent hover:underline"
                        disabled={busy !== null} onClick={() => void openFile(file)}>
                        {busy === `preview:${file.id}` ? "Opening…" : "Preview"}
                      </button>
                      <button type="button" className="font-semibold text-danger hover:underline"
                        disabled={busy !== null} onClick={() => void removeFile(file)}>
                        {busy === `remove:${file.id}` ? "Removing…" : "Remove"}
                      </button>
                    </div>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </Card>
      )}

      <section id="project-findings" className="mb-6 scroll-mt-6">
        <SectionHeader overline="Static analysis" title="Findings" description="Pattern-based hypotheses with source locations; static analysis does not measure energy use." />
        {detail.findings.length === 0 ? (
          <div><EmptyState icon="⌕" title="No findings recorded" message="Run an analysis to see categorized issues and affected lines here." /></div>
        ) : (
          <div className="space-y-3">
            {detail.findings.map((finding) => (
            <Card key={finding.id}>
              <div className="flex flex-wrap items-start justify-between gap-3">
                <div className="min-w-0">
                  <div className="flex flex-wrap items-center gap-2">
                    <Badge tone={severityTone(finding.severity)}>{finding.severity || "Unspecified"}</Badge>
                    <span className="text-xs font-semibold text-ink">{finding.subcategory_name || finding.title}</span>
                    <span className="text-[11px] text-muted">{finding.category_name || "Uncategorized"}</span>
                  </div>
                  <p className="mt-2 text-xs text-muted">
                    {finding.file_name || "Source unavailable"}{finding.line_start ? ` · line ${finding.line_start}${finding.line_end && finding.line_end !== finding.line_start ? `–${finding.line_end}` : ""}` : ""}
                  </p>
                </div>
                <button type="button" className={buttonGhost} disabled={busy !== null}
                  onClick={() => void createCandidates(finding)}>
                  {busy === `candidate:${finding.id}` ? "Generating…" : "Generate alternatives"}
                </button>
              </div>
              {finding.description ? <p className="mt-3 whitespace-pre-wrap text-xs leading-relaxed text-muted">{finding.description}</p> : null}
              {finding.code_snippet ? <CodeBlock code={finding.code_snippet} language={detail.project.programming_language} maxHeight={180} /> : null}
            </Card>
            ))}
          </div>
        )}
      </section>

      <section id="project-optimizations" className="mb-6 scroll-mt-6">
        <SectionHeader overline="AI-assisted optimization" title="Candidates and decisions" description="Generated alternatives are ranked predictions. They are not verified or measured automatically." />
        {detail.candidates.length === 0 ? (
          <EmptyState icon="✧" title="No optimization candidates" message="Generate alternatives from a finding to compare original and optimized code here." />
        ) : (
          <div className="space-y-4">
            {detail.candidates.map((candidate) => (
            <CandidateCard
              key={candidate.id}
              candidate={candidate}
              busy={busy === `decision:${candidate.id}`}
              onDecision={(decision) => void decide(candidate, decision)}
            />
            ))}
          </div>
        )}
      </section>

      <SectionHeader overline="Benchmark evidence" title="Benchmark history" description="Only benchmark rows already persisted for this project are displayed." />
      {detail.benchmarks.length === 0 ? (
        <Card className="mb-6">
          <p className="text-sm font-semibold text-ink">No benchmark runs recorded</p>
          <p className="mt-1 text-xs leading-relaxed text-muted">
            This dashboard does not execute uploaded source code. For controlled local measurements, use the existing measurement workflow on a project you trust; uploaded-project benchmark execution will require an isolated runner.
          </p>
          <Link href="/workspace/measure" className={`${buttonGhost} mt-4`}>Open local measurement workflow</Link>
        </Card>
      ) : (
        <Card className="mb-6 overflow-x-auto p-0">
          <table className="w-full min-w-[40rem] border-collapse text-left text-xs">
            <thead className="bg-surface-2 text-muted"><tr>
              {["Type", "Status", "Execution", "Energy", "Carbon", "Recorded"].map((item) => <th key={item} className="px-4 py-3 font-semibold">{item}</th>)}
            </tr></thead>
            <tbody>
              {detail.benchmarks.map((run) => (
                <tr key={run.id} className="border-t border-line/70">
                  <td className="px-4 py-3">{run.run_type}</td>
                  <td className="px-4 py-3">{run.status || "—"}</td>
                  <td className="px-4 py-3">{run.execution_time_ms == null ? "—" : `${Number(run.execution_time_ms).toFixed(2)} ms`}</td>
                  <td className="px-4 py-3">{run.energy_consumption_kwh == null ? "—" : `${Number(run.energy_consumption_kwh).toPrecision(3)} kWh`}</td>
                  <td className="px-4 py-3">{run.carbon_emissions_kg == null ? "—" : `${Number(run.carbon_emissions_kg).toPrecision(3)} kg`}</td>
                  <td className="px-4 py-3 text-muted">{run.created_at ? new Date(run.created_at).toLocaleString() : "—"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </Card>
      )}

      <SectionHeader overline="History" title="Analysis runs" />
      {detail.analyses.length === 0 ? (
        <EmptyState icon="◷" title="No analysis history" message="Analysis runs and their outcomes will appear here." />
      ) : (
        <Card className="overflow-x-auto p-0">
          <table className="w-full min-w-[32rem] border-collapse text-left text-xs">
            <thead className="bg-surface-2 text-muted"><tr>
              {["Run", "Status", "Files", "Findings", "Started"].map((item) => <th key={item} className="px-4 py-3 font-semibold">{item}</th>)}
            </tr></thead>
            <tbody>
              {detail.analyses.map((run) => (
                <tr key={run.id} className="border-t border-line/70">
                  <td className="px-4 py-3 font-mono text-muted">{run.id.slice(0, 8)}</td>
                  <td className="px-4 py-3"><Badge tone={run.status === "COMPLETED" ? "accent" : run.status === "FAILED" ? "danger" : "warn"}>{run.status}</Badge></td>
                  <td className="px-4 py-3">{run.total_files}</td>
                  <td className="px-4 py-3">{run.total_findings}</td>
                  <td className="px-4 py-3 text-muted">{run.started_at ? new Date(run.started_at).toLocaleString() : "—"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </Card>
      )}

      {preview ? (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/70 p-4" role="dialog" aria-modal="true" aria-label={`Preview ${preview.file.file_name}`}>
          <div className="flex max-h-[90vh] w-full max-w-5xl flex-col rounded-xl border border-line bg-surface shadow-2xl">
            <div className="flex items-center justify-between gap-3 border-b border-line px-4 py-3">
              <h2 className="truncate text-sm font-semibold text-ink">{preview.file.file_name}</h2>
              <button type="button" className={buttonGhost} onClick={() => setPreview(null)}>Close</button>
            </div>
            <pre className="overflow-auto p-4 font-mono text-xs leading-relaxed text-ink">{preview.source}</pre>
          </div>
        </div>
      ) : null}
    </>
  );
}

function CandidateCard({
  candidate,
  busy,
  onDecision,
}: {
  candidate: OptimizationCandidate;
  busy: boolean;
  onDecision: (decision: "ACCEPTED" | "REJECTED") => void;
}) {
  return (
    <Card>
      <div className="mb-4 flex flex-wrap items-center gap-2">
        <Badge tone="violet">{candidate.ranking_score == null ? "Ranked candidate" : `Score ${candidate.ranking_score.toFixed(2)}`}</Badge>
        <Badge tone={candidate.verification_status === "VERIFIED" ? "accent" : "warn"}>{candidate.verification_status || "UNVERIFIED"}</Badge>
        {candidate.decision ? <Badge tone={candidate.decision === "ACCEPTED" ? "accent" : "danger"}>{candidate.decision}</Badge> : null}
        <span className="ml-auto text-[11px] text-muted">{candidate.file_name || "Source file"}</span>
      </div>
      <div className="grid gap-3 lg:grid-cols-2">
        <div>
          <p className="overline mb-1.5">Original code</p>
          <CodeBlock code={candidate.original_code || ""} maxHeight={340} />
        </div>
        <div>
          <p className="overline mb-1.5">Optimized alternative</p>
          <CodeBlock code={candidate.optimized_code} maxHeight={340} />
        </div>
      </div>
      {candidate.strategy ? <p className="mt-3 text-xs leading-relaxed text-ink"><span className="font-semibold">Strategy:</span> {candidate.strategy}</p> : null}
      {candidate.explanation ? <p className="mt-2 text-xs leading-relaxed text-muted">{candidate.explanation}</p> : null}
      {candidate.predicted_impact ? <p className="mt-2 text-xs text-info">Predicted: {candidate.predicted_impact}</p> : null}
      <div className="mt-4 flex flex-wrap items-center justify-between gap-3 border-t border-line pt-3">
        <p className="text-[11px] text-muted">Candidate code is not applied automatically; review it before recording a decision.</p>
        <div className="flex gap-2">
          <button type="button" className={buttonDanger} disabled={busy} onClick={() => onDecision("REJECTED")}>
            {busy ? "Saving…" : "Reject"}
          </button>
          <button type="button" className={buttonPrimary} disabled={busy} onClick={() => onDecision("ACCEPTED")}>
            {busy ? "Saving…" : "Accept"}
          </button>
        </div>
      </div>
    </Card>
  );
}
