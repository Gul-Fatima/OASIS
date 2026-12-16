"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";

import {
  Alert,
  Card,
  EmptyState,
  Grid,
  MetricCard,
  PageHeader,
  SectionHeader,
  Spinner,
  buttonGhost,
  buttonPrimary,
} from "@/components/ui";
import {
  individualGet,
  type DashboardData,
  type ProjectSummary,
} from "@/lib/individualApi";

function number(value: number): string {
  return new Intl.NumberFormat(undefined, { maximumFractionDigits: 2 }).format(value);
}

function dateLabel(value: string): string {
  return new Date(`${value}T00:00:00`).toLocaleDateString(undefined, {
    month: "short",
    day: "numeric",
  });
}

function TrendBars({
  title,
  points,
  field,
  color = "bg-accent",
  unit = "",
}: {
  title: string;
  points: { date: string; [key: string]: string | number | null }[];
  field: string;
  color?: string;
  unit?: string;
}) {
  const max = Math.max(0, ...points.map((point) => Number(point[field] ?? 0)));
  const hasData = points.some((point) => Number(point[field] ?? 0) > 0);

  return (
    <Card>
      <div className="mb-4 flex items-center justify-between gap-3">
        <h3 className="text-sm font-semibold text-ink">{title}</h3>
        <span className="text-[11px] text-muted">Last 14 days</span>
      </div>
      {hasData ? (
        <>
          <div
            role="img"
            aria-label={`${title} over the last 14 days`}
            className="flex h-36 items-end gap-1 border-b border-line px-1"
          >
            {points.map((point) => {
              const value = Number(point[field] ?? 0);
              const height = max > 0 ? Math.max(value > 0 ? 5 : 1, (value / max) * 100) : 1;
              return (
                <div
                  key={point.date}
                  className="group relative flex h-full flex-1 items-end"
                  title={`${dateLabel(point.date)}: ${number(value)}${unit ? ` ${unit}` : ""}`}
                >
                  <span
                    className={`block w-full rounded-t-sm ${color} opacity-80 transition group-hover:opacity-100`}
                    style={{ height: `${height}%` }}
                  />
                </div>
              );
            })}
          </div>
          <div className="mt-2 flex justify-between text-[10px] text-muted">
            <span>{points[0] ? dateLabel(points[0].date) : ""}</span>
            <span>{points.length ? dateLabel(points[points.length - 1].date) : ""}</span>
          </div>
        </>
      ) : (
        <div className="flex h-36 items-center justify-center rounded-lg border border-dashed border-line text-xs text-muted">
          No recorded data for this period.
        </div>
      )}
    </Card>
  );
}

const SEVERITY_STYLE: Record<string, { label: string; color: string }> = {
  critical: { label: "Critical", color: "bg-danger" },
  high: { label: "High", color: "bg-orange-500" },
  medium: { label: "Medium", color: "bg-warn" },
  low: { label: "Low", color: "bg-info" },
  unknown: { label: "Unspecified", color: "bg-muted" },
};

function SeverityChart({ values }: { values: Record<string, number> }) {
  const ordered = ["critical", "high", "medium", "low", "unknown"]
    .map((key) => ({ key, count: values[key] ?? 0, ...SEVERITY_STYLE[key] }))
    .filter((item) => item.count > 0);
  const total = ordered.reduce((sum, item) => sum + item.count, 0);

  return (
    <Card>
      <h3 className="mb-4 text-sm font-semibold text-ink">Issues by severity</h3>
      {total === 0 ? (
        <div className="flex h-36 items-center justify-center rounded-lg border border-dashed border-line text-xs text-muted">
          No findings have been recorded.
        </div>
      ) : (
        <>
          <div className="flex h-3 overflow-hidden rounded-full bg-surface-3" aria-label={`${total} findings by severity`}>
            {ordered.map((item) => (
              <span
                key={item.key}
                className={item.color}
                style={{ width: `${(item.count / total) * 100}%` }}
                title={`${item.label}: ${item.count}`}
              />
            ))}
          </div>
          <ul className="mt-4 space-y-2">
            {ordered.map((item) => (
              <li key={item.key} className="flex items-center justify-between text-xs">
                <span className="flex items-center gap-2 text-muted">
                  <span className={`h-2 w-2 rounded-full ${item.color}`} />
                  {item.label}
                </span>
                <span className="font-mono font-medium text-ink">{number(item.count)}</span>
              </li>
            ))}
          </ul>
        </>
      )}
    </Card>
  );
}

function ExecutionComparisonChart({
  values,
}: {
  values: DashboardData["benchmark_comparisons"];
}) {
  const rows = values
    .filter((item) => item.original_execution_time_ms != null || item.optimized_execution_time_ms != null)
    .slice(0, 8);
  const max = Math.max(
    1,
    ...rows.flatMap((item) => [
      item.original_execution_time_ms ?? 0,
      item.optimized_execution_time_ms ?? 0,
    ]),
  );

  return (
    <Card>
      <div className="mb-4 flex flex-wrap items-center justify-between gap-3">
        <h3 className="text-sm font-semibold text-ink">Original vs optimized execution time</h3>
        <div className="flex gap-3 text-[10px] text-muted">
          <span className="flex items-center gap-1"><span className="h-2 w-2 rounded-sm bg-muted" />Original</span>
          <span className="flex items-center gap-1"><span className="h-2 w-2 rounded-sm bg-accent" />Optimized</span>
        </div>
      </div>
      {rows.length === 0 ? (
        <div className="flex h-36 items-center justify-center rounded-lg border border-dashed border-line text-xs text-muted">
          No paired execution-time measurements.
        </div>
      ) : (
        <div className="space-y-4" role="img" aria-label="Measured original and optimized execution times">
          {rows.map((item) => (
            <div key={item.candidate_id}>
              <p className="mb-1.5 font-mono text-[10px] text-muted">Candidate {item.candidate_id.slice(0, 8)}</p>
              <div className="space-y-1">
                {([
                  ["Original", item.original_execution_time_ms, "bg-muted"],
                  ["Optimized", item.optimized_execution_time_ms, "bg-accent"],
                ] as const).map(([label, elapsed, color]) => (
                  <div key={label} className="flex items-center gap-2 text-[10px]">
                    <span className="w-16 shrink-0 text-muted">{label}</span>
                    <span className="h-2 flex-1 overflow-hidden rounded-full bg-surface-3">
                      <span className={`block h-full rounded-full ${color}`} style={{ width: `${elapsed == null ? 0 : Math.max(1, (elapsed / max) * 100)}%` }} />
                    </span>
                    <span className="w-24 shrink-0 text-right font-mono text-muted">{elapsed == null ? "—" : `${number(elapsed)} ms`}</span>
                  </div>
                ))}
              </div>
            </div>
          ))}
        </div>
      )}
    </Card>
  );
}

export function IndividualDashboard() {
  const [dashboard, setDashboard] = useState<DashboardData | null>(null);
  const [projects, setProjects] = useState<ProjectSummary[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const [overview, projectResult] = await Promise.all([
        individualGet<DashboardData>("/api/user/dashboard"),
        individualGet<{ projects: ProjectSummary[] }>("/api/user/projects"),
      ]);
      setDashboard(overview);
      setProjects(projectResult.projects);
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : String(caught));
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  return (
    <>
      <PageHeader
        overline="Individual workspace"
        title="Your sustainability overview"
        description="A live view of your projects, analysis findings, optimization decisions, and measured impact."
        actions={
          <>
            <button type="button" className={buttonGhost} onClick={() => void load()} disabled={loading}>
              Refresh
            </button>
            <Link href="/projects" className={buttonPrimary}>Manage projects</Link>
          </>
        }
      />

      {error ? (
        <div className="mb-5">
          <Alert tone="danger" title="Could not load your workspace">{error}</Alert>
        </div>
      ) : null}
      {loading && !dashboard ? (
        <div className="rounded-xl border border-line bg-surface px-5 py-8 text-center">
          <Spinner label="Loading your project data…" />
        </div>
      ) : null}
      {dashboard ? (
        <>
          <Grid columns={4} className="mb-6">
            <MetricCard label="Projects" value={number(dashboard.stats.projects)} tone="accent" emphasized />
            <MetricCard label="Code analyses" value={number(dashboard.stats.analyses)} hint="Completed and failed analysis runs" />
            <MetricCard label="Detected issues" value={number(dashboard.stats.findings)} tone="warn" />
            <MetricCard label="Optimization candidates" value={number(dashboard.stats.candidates)} />
            <MetricCard label="Accepted optimizations" value={number(dashboard.stats.accepted_optimizations)} tone="accent" />
            <MetricCard label="Benchmark runs" value={number(dashboard.stats.benchmark_runs)} />
            <MetricCard label="Energy saved" value={dashboard.stats.energy_saved_kwh == null ? "—" : number(dashboard.stats.energy_saved_kwh)} unit={dashboard.stats.energy_saved_kwh == null ? undefined : "kWh"} tone="accent" hint="Measured original-to-optimized comparisons only" />
            <MetricCard label="Carbon reduced" value={dashboard.stats.carbon_reduced_kg == null ? "—" : number(dashboard.stats.carbon_reduced_kg)} unit={dashboard.stats.carbon_reduced_kg == null ? undefined : "kg CO₂"} tone="accent" hint="Derived from paired benchmark records" />
          </Grid>

          <SectionHeader
            overline="Analytics"
            title="Project activity and impact"
            description="Charts use records stored for your account. Empty charts mean no measurements or analyses have been recorded yet."
          />
          <div className="mb-6 grid gap-4 lg:grid-cols-2">
            <TrendBars title="Analysis activity" points={dashboard.analysis_activity} field="count" unit="analyses" />
            <TrendBars title="Measured energy consumption" points={dashboard.energy_history} field="energy_kwh" color="bg-info" unit="kWh" />
            <SeverityChart values={dashboard.severity_distribution} />
            <TrendBars
              title="Optimization decisions"
              points={dashboard.optimization_history.map((item) => ({
                date: item.date,
                count: (item.accepted ?? 0) + (item.rejected ?? 0),
              }))}
              field="count"
              color="bg-violet"
              unit="decisions"
            />
          </div>

          <SectionHeader
            overline="Recent work"
            title="Your projects"
            actions={<Link href="/projects" className="text-xs font-semibold text-accent hover:underline">View all →</Link>}
          />
          {projects.length === 0 ? (
            <>
              <EmptyState
                icon="▧"
                title="No projects yet"
                message="Create a project to upload source files and start saving your analysis history."
              />
              <div className="mt-4 text-center">
                <Link href="/projects" className={buttonPrimary}>Create your first project</Link>
              </div>
            </>
          ) : (
            <Card className="overflow-x-auto p-0">
              <table className="w-full min-w-[38rem] border-collapse text-left text-xs">
                <thead className="bg-surface-2 text-muted">
                  <tr>
                    {["Project", "Language", "Analyses", "Findings", "Last analysis"].map((heading) => (
                      <th key={heading} className="px-4 py-3 font-semibold">{heading}</th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {projects.slice(0, 6).map((project) => (
                    <tr key={project.id} className="border-t border-line/70 hover:bg-surface-2/50">
                      <td className="px-4 py-3">
                        <Link href={`/projects/${encodeURIComponent(project.id)}`} className="font-semibold text-ink hover:text-accent">
                          {project.name}
                        </Link>
                      </td>
                      <td className="px-4 py-3 text-muted">{project.programming_language}</td>
                      <td className="px-4 py-3 font-mono">{number(project.analysis_count ?? 0)}</td>
                      <td className="px-4 py-3 font-mono">{number(project.finding_count ?? 0)}</td>
                      <td className="px-4 py-3 text-muted">
                        {project.latest_analysis_at ? new Date(project.latest_analysis_at).toLocaleDateString() : "Not analyzed"}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </Card>
          )}

          <SectionHeader overline="Measured evidence" title="Original vs optimized execution time" />
          {dashboard.benchmark_comparisons.length === 0 ? (
            <Card>
              <p className="text-sm font-medium text-ink">No paired benchmark results</p>
              <p className="mt-1 text-xs leading-relaxed text-muted">
                Execution-time and energy comparisons appear here when the database contains successful original and optimized runs for the same candidate.
              </p>
            </Card>
          ) : (
            <>
              <div className="mb-4"><ExecutionComparisonChart values={dashboard.benchmark_comparisons} /></div>
              <Card className="overflow-x-auto p-0">
                <table className="w-full min-w-[34rem] border-collapse text-left text-xs">
                  <thead className="bg-surface-2 text-muted">
                    <tr>
                      {["Candidate", "Original time", "Optimized time", "Energy saved"].map((heading) => (
                        <th key={heading} className="px-4 py-3 font-semibold">{heading}</th>
                      ))}
                    </tr>
                  </thead>
                  <tbody>
                    {dashboard.benchmark_comparisons.map((item) => (
                      <tr key={item.candidate_id} className="border-t border-line/70">
                        <td className="px-4 py-3 font-mono text-muted">{item.candidate_id.slice(0, 8)}</td>
                        <td className="px-4 py-3">{item.original_execution_time_ms == null ? "—" : `${number(item.original_execution_time_ms)} ms`}</td>
                        <td className="px-4 py-3">{item.optimized_execution_time_ms == null ? "—" : `${number(item.optimized_execution_time_ms)} ms`}</td>
                        <td className="px-4 py-3">{item.energy_saved_kwh == null ? "—" : `${number(item.energy_saved_kwh)} kWh`}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </Card>
            </>
          )}
        </>
      ) : null}
    </>
  );
}
