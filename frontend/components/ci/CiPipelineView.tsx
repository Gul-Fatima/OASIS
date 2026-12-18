"use client";

import { useCallback, useEffect, useState } from "react";
import {
  Alert,
  Badge,
  Card,
  PageHeader,
  SectionHeader,
  Spinner,
  buttonGhost,
  buttonPrimary,
} from "@/components/ui";
import { apiGet, apiPost } from "@/lib/api";

type Finding = {
  file_path: string;
  line?: number | null;
  severity?: string;
  category?: string;
  title?: string;
  description?: string;
};

type PipelineRun = {
  id: string;
  repository_url: string;
  repository: string;
  branch: string;
  commit_sha: string;
  changed_files: string[];
  workflow_run_id?: string;
  started_at: string;
  status: string;
  analysis: {
    findings?: Finding[];
    recommendations?: string[];
    source?: Record<string, string>;
  };
  optimization: {
    status?: string;
    progress?: number;
    candidates?: Array<{
      file_path: string;
      original_code: string;
      optimized_code: string;
      strategy?: string;
      reasoning?: string;
      verification?: { status: string; passed: boolean; errors?: string[]; notes?: string[] };
      metrics?: Record<string, unknown>;
    }>;
    limitation?: string;
  };
  decision?: { decision: string; decided_by?: string; decided_at?: string; identity?: string } | null;
  test_results: Record<string, unknown>;
};

const STAGES = [
  "Repository Received",
  "CI Checks",
  "Code Analysis",
  "Analysis Results Ready",
  "Awaiting Developer Decision",
  "Optimization",
  "Verification",
  "Completed",
] as const;

function stageIndex(status: string): number {
  if (status.includes("COMPLETED")) return 7;
  if (status === "VERIFICATION_RUNNING") return 6;
  if (status === "OPTIMIZATION_RUNNING" || status === "OPTIMIZATION_APPROVED" || status === "OPTIMIZATION_FAILED") return 5;
  if (status === "AWAITING_DEVELOPER_DECISION") return 4;
  if (status === "ANALYSIS_COMPLETED") return 3;
  if (status === "ANALYSIS_RUNNING") return 2;
  if (status === "CI_CHECKS_COMPLETED") return 1;
  return 0;
}

export function CiPipelineView({ runId }: { runId: string }) {
  const [run, setRun] = useState<PipelineRun | null>(null);
  const [events, setEvents] = useState<Array<{ status: string; message: string; created_at: string }>>([]);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const load = useCallback(async () => {
    try {
      const [nextRun, nextEvents] = await Promise.all([
        apiGet<PipelineRun>(`/api/ci/runs/${encodeURIComponent(runId)}`),
        apiGet<{ events: Array<{ status: string; message: string; created_at: string }> }>(
          `/api/ci/runs/${encodeURIComponent(runId)}/events`,
        ),
      ]);
      setRun(nextRun);
      setEvents(nextEvents.events ?? []);
      setError(null);
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : String(caught));
    }
  }, [runId]);

  useEffect(() => {
    void load();
    const timer = window.setInterval(() => void load(), 3000);
    return () => window.clearInterval(timer);
  }, [load]);

  async function decide(decision: "optimize" | "skip") {
    setBusy(true);
    setError(null);
    try {
      await apiPost(`/api/ci/runs/${encodeURIComponent(runId)}/decision`, { decision });
      if (decision === "optimize") {
        await apiPost(`/api/ci/runs/${encodeURIComponent(runId)}/optimize`, {});
      }
      await load();
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : String(caught));
    } finally {
      setBusy(false);
    }
  }

  if (!run) return <Spinner label="Loading CI/CD pipeline…" />;

  const currentStage = stageIndex(run.status);
  const findings = run.analysis?.findings ?? [];

  return (
    <div className="space-y-5">
      <PageHeader
        overline="GitHub CI/CD"
        title={`Pipeline ${run.id.slice(0, 8)}`}
        description="Analysis, developer decision, optimization and verification."
      />
      {error ? <Alert tone="danger">{error}</Alert> : null}

      <Card>
        <SectionHeader overline="Run" title={run.repository} description={run.repository_url} />
        <div className="grid gap-3 md:grid-cols-2 lg:grid-cols-4">
          <div><p className="text-xs text-muted">Branch</p><p className="text-sm">{run.branch}</p></div>
          <div><p className="text-xs text-muted">Commit</p><p className="font-mono text-sm">{run.commit_sha}</p></div>
          <div><p className="text-xs text-muted">Workflow run</p><p className="text-sm">{run.workflow_run_id || "Not provided"}</p></div>
          <div><p className="text-xs text-muted">Status</p><Badge tone="accent">{run.status}</Badge></div>
        </div>
        <div className="mt-5">
          <p className="mb-2 text-xs font-medium text-muted">Pipeline progress</p>
          <div className="grid grid-cols-2 gap-2 md:grid-cols-4 lg:grid-cols-8">
            {STAGES.map((stage, index) => (
              <div key={stage} className={`rounded-lg border px-2 py-2 text-center text-xs ${index <= currentStage ? "border-accent/50 bg-accent-soft text-accent" : "border-line text-muted"}`}>
                {index + 1}. {stage}
              </div>
            ))}
          </div>
        </div>
      </Card>

      <Card>
        <SectionHeader overline="Files" title="Changed files" />
        {run.changed_files?.length ? (
          <div className="flex flex-wrap gap-2">
            {run.changed_files.map((file) => <Badge key={file}>{file}</Badge>)}
          </div>
        ) : <Alert tone="info">No changed source files were reported.</Alert>}
      </Card>

      <Card>
        <SectionHeader
          overline="Analysis"
          title={`${findings.length} finding${findings.length === 1 ? "" : "s"}`}
          description={run.status === "ANALYSIS_RUNNING" ? "Analysis is in progress." : "Persisted static analysis results."}
          actions={<Badge tone={findings.length ? "warn" : "accent"}>{run.status}</Badge>}
        />
        {findings.length ? (
          <div className="space-y-3">
            {findings.map((finding, index) => (
              <div key={`${finding.file_path}-${finding.line}-${index}`} className="rounded-lg border border-line p-3">
                <div className="flex items-center justify-between gap-2">
                  <p className="font-mono text-sm">{finding.file_path}{finding.line ? `:${finding.line}` : ""}</p>
                  <Badge tone={finding.severity === "high" ? "danger" : finding.severity === "medium" ? "warn" : "muted"}>
                    {finding.severity || "medium"}
                  </Badge>
                </div>
                <p className="mt-2 font-medium">{finding.title || finding.category}</p>
                <p className="mt-1 text-sm text-muted">{finding.description}</p>
              </div>
            ))}
          </div>
        ) : <Alert tone="info">No code or energy smells were detected in the changed files.</Alert>}
        {run.analysis?.recommendations?.length ? (
          <div className="mt-4">
            <p className="text-xs font-medium text-muted">Recommendations</p>
            <ul className="mt-2 list-disc pl-5 text-sm text-muted">
              {run.analysis.recommendations.map((item) => <li key={item}>{item}</li>)}
            </ul>
          </div>
        ) : null}
      </Card>

      {["ANALYSIS_COMPLETED", "AWAITING_DEVELOPER_DECISION"].includes(run.status) && !run.decision ? (
        <Card>
          <SectionHeader overline="Developer decision" title="Would you like OASIS to optimize this code?" />
          <div className="flex gap-3">
            <button className={buttonPrimary} disabled={busy} onClick={() => void decide("optimize")}>Optimize with OASIS</button>
            <button className={buttonGhost} disabled={busy} onClick={() => void decide("skip")}>Skip Optimization</button>
          </div>
        </Card>
      ) : null}

      {run.decision ? (
        <Card>
          <SectionHeader overline="Decision" title={run.decision.decision === "optimize" ? "Optimization approved" : "Optimization skipped"} />
          <p className="text-sm text-muted">
            {run.decision.identity || run.decision.decided_by || "Developer"} at {run.decision.decided_at}
          </p>
        </Card>
      ) : null}

      {run.optimization?.candidates?.length ? (
        <Card>
          <SectionHeader overline="Candidates" title="Original and proposed code" />
          <div className="space-y-4">
            {run.optimization.candidates.map((candidate) => (
              <div key={`${candidate.file_path}-${candidate.original_code.length}`} className="rounded-lg border border-line p-4">
                <p className="font-mono text-sm">{candidate.file_path}</p>
                <p className="mt-2 text-sm"><strong>Strategy:</strong> {candidate.strategy || "Generated optimization"}</p>
                {candidate.reasoning ? <p className="mt-1 text-sm text-muted">{candidate.reasoning}</p> : null}
                <Badge tone={candidate.verification?.passed ? "accent" : "danger"}>{candidate.verification?.status || "PENDING"}</Badge>
                <div className="mt-3 grid gap-3 md:grid-cols-2">
                  <div><p className="mb-1 text-xs text-muted">Original</p><pre className="max-h-72 overflow-auto rounded bg-canvas p-3 text-xs">{candidate.original_code}</pre></div>
                  <div><p className="mb-1 text-xs text-muted">Optimized candidate</p><pre className="max-h-72 overflow-auto rounded bg-canvas p-3 text-xs">{candidate.optimized_code}</pre></div>
                </div>
              </div>
            ))}
          </div>
        </Card>
      ) : null}

      {run.optimization?.limitation ? <Alert tone="warn">{run.optimization.limitation}</Alert> : null}

      <Card>
        <SectionHeader overline="Progress log" title="Pipeline events" />
        <div className="space-y-2">
          {events.map((event, index) => (
            <div key={`${event.created_at}-${index}`} className="flex justify-between gap-3 border-b border-line pb-2 text-sm">
              <span><strong>{event.status}</strong> — {event.message}</span>
              <span className="shrink-0 text-xs text-muted">{new Date(event.created_at).toLocaleString()}</span>
            </div>
          ))}
        </div>
      </Card>
    </div>
  );
}
