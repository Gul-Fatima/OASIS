"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";

import { Alert, Badge, Card, EmptyState, Grid, MetricCard, PageHeader, Spinner } from "@/components/ui";
import { chooseCompanyOrganization, companyGet, setCompanyOrganizationId, type CompanyDashboardData, type CompanyOrganization } from "@/lib/companyApi";

function number(value: number | null | undefined, digits = 0): string {
  return value == null ? "—" : new Intl.NumberFormat(undefined, { maximumFractionDigits: digits }).format(value);
}

function TrendBars({ title, rows }: { title: string; rows: { date: string; count: number }[] }) {
  const max = Math.max(1, ...rows.map((row) => row.count));
  return (
    <Card>
      <h2 className="text-sm font-semibold text-ink">{title}</h2>
      {rows.every((row) => row.count === 0) ? (
        <p className="mt-4 text-xs text-muted">No recorded activity in this period.</p>
      ) : (
        <div className="mt-5 flex h-32 items-end gap-1" role="img" aria-label={`${title} over the last 14 days`}>
          {rows.map((row) => (
            <div key={row.date} className="group relative flex h-full flex-1 items-end" title={`${row.date}: ${row.count}`}>
              <div className="w-full rounded-t bg-accent/80 transition group-hover:bg-accent" style={{ height: `${Math.max(3, (row.count / max) * 100)}%` }} />
            </div>
          ))}
        </div>
      )}
      <div className="mt-2 flex justify-between text-[10px] text-muted">
        <span>{rows[0]?.date ?? ""}</span><span>{rows.at(-1)?.date ?? ""}</span>
      </div>
    </Card>
  );
}

function ValueBars({ title, rows, valueKey, unit }: {
  title: string;
  rows: { date: string; energy_saved_kwh: number | null }[];
  valueKey: "energy_saved_kwh";
  unit: string;
}) {
  const values = rows.map((row) => typeof row[valueKey] === "number" ? row[valueKey] as number : 0);
  const max = Math.max(0, ...values);
  return (
    <Card>
      <h2 className="text-sm font-semibold text-ink">{title}</h2>
      {max === 0 ? <p className="mt-4 text-xs text-muted">No paired successful benchmark savings recorded in this period.</p> : (
        <div className="mt-5 flex h-32 items-end gap-1" role="img" aria-label={`${title} over the last 14 days`}>
          {rows.map((row, index) => (
            <div key={row.date} className="group relative flex h-full flex-1 items-end" title={`${row.date}: ${values[index]} ${unit}`}>
              <div className="w-full rounded-t bg-info/80 transition group-hover:bg-info" style={{ height: `${Math.max(3, values[index] / max * 100)}%` }} />
            </div>
          ))}
        </div>
      )}
      <div className="mt-2 flex justify-between text-[10px] text-muted"><span>{rows[0]?.date ?? ""}</span><span>{rows.at(-1)?.date ?? ""}</span></div>
    </Card>
  );
}

export function CompanyDashboard() {
  const [data, setData] = useState<CompanyDashboardData | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [organizations, setOrganizations] = useState<CompanyOrganization[]>([]);
  const [organizationId, setOrganizationId] = useState("");

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const context = await companyGet<{ organizations: CompanyOrganization[] }>("/context");
      setOrganizations(context.organizations);
      const selected = chooseCompanyOrganization(context.organizations);
      if (!selected) throw new Error("No active company organization is linked to this account.");
      setOrganizationId(selected.id);
      setData(await companyGet<CompanyDashboardData>("/dashboard"));
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : String(caught));
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => { void load(); }, [load]);

  if (loading && !data) return <div className="rounded-xl border border-line bg-surface px-5 py-8 text-center"><Spinner label="Loading organization dashboard…" /></div>;
  if (error && !data) return <Alert tone="danger" title="Company dashboard unavailable">{error}</Alert>;
  if (!data) return null;

  return (
    <>
      <PageHeader
        overline="Company workspace"
        title={data.organization.name}
        description="Organization-wide project, analysis, optimization, and measured energy activity."
        actions={<><select aria-label="Select organization" className="rounded-lg border border-line bg-surface-2 px-3 py-2 text-sm text-ink" value={organizationId} onChange={(event) => { setCompanyOrganizationId(event.target.value); setOrganizationId(event.target.value); void load(); }}>{organizations.map((organization) => <option key={organization.id} value={organization.id}>{organization.name}</option>)}</select><button type="button" onClick={() => void load()} className="rounded-lg border border-line bg-surface-2 px-3 py-2 text-sm text-ink" disabled={loading}>{loading ? "Refreshing…" : "Refresh"}</button></>}
      />
      {error ? <div className="mb-4"><Alert tone="danger" title="Refresh failed">{error}</Alert></div> : null}
      <Grid columns={4} className="mb-5">
        <MetricCard label="Team members" value={number(data.stats.members)} hint={`${number(data.stats.developers)} developers`} />
        <MetricCard label="Company projects" value={number(data.stats.projects)} tone="accent" />
        <MetricCard label="Code analyses" value={number(data.stats.analyses)} />
        <MetricCard label="Detected issues" value={number(data.stats.findings)} tone="warn" />
        <MetricCard label="Optimization candidates" value={number(data.stats.candidates)} />
        <MetricCard label="Accepted optimizations" value={number(data.stats.accepted)} tone="accent" />
        <MetricCard label="Energy saved" value={number(data.stats.energy_saved_kwh, 5)} unit={data.stats.energy_saved_kwh == null ? undefined : "kWh"} hint="Paired successful benchmark records only" />
        <MetricCard label="Carbon reduced" value={number(data.stats.carbon_reduced_kg, 5)} unit={data.stats.carbon_reduced_kg == null ? undefined : "kg CO₂"} hint="Paired successful benchmark records only" />
      </Grid>
      <div className="mb-5 grid gap-3 lg:grid-cols-2">
        <TrendBars title="Analysis activity" rows={data.charts.analysis_activity} />
        <TrendBars title="Project activity" rows={data.charts.project_activity} />
      </div>
      <div className="mb-5 grid gap-3 lg:grid-cols-2">
        <ValueBars title="Verified energy savings over time" rows={data.charts.energy_savings} valueKey="energy_saved_kwh" unit="kWh" />
        <Card>
          <h2 className="text-sm font-semibold text-ink">Issue severity distribution</h2>
          {Object.keys(data.charts.issue_severity).length ? <div className="mt-3 space-y-3">{Object.entries(data.charts.issue_severity).map(([severity, count]) => {
            const total = Object.values(data.charts.issue_severity).reduce((sum, value) => sum + value, 0);
            return <div key={severity}><div className="mb-1 flex justify-between text-xs capitalize"><span className="text-ink">{severity}</span><span className="text-muted">{count}</span></div><div className="h-1.5 overflow-hidden rounded bg-surface-3"><div className="h-full rounded bg-warn" style={{ width: `${total ? count / total * 100 : 0}%` }} /></div></div>;
          })}</div> : <p className="mt-4 text-xs text-muted">No findings recorded.</p>}
        </Card>
      </div>
      <div className="mb-5 grid gap-3 lg:grid-cols-2">
        <Card>
          <h2 className="text-sm font-semibold text-ink">Optimization decisions</h2>
          <div className="mt-4 flex h-28 items-end gap-1">{data.charts.optimization_performance.map((day) => {
            const max = Math.max(1, ...data.charts.optimization_performance.map((item) => item.accepted + item.rejected));
            const total = day.accepted + day.rejected;
            return <div key={day.date} className="flex h-full flex-1 items-end" title={`${day.date}: ${day.accepted} accepted, ${day.rejected} rejected`}><div className="w-full rounded-t bg-accent/70" style={{ height: `${total ? Math.max(3, total / max * 100) : 0}%` }} /></div>;
          })}</div>
          <p className="mt-2 text-[10px] text-muted">Accepted and rejected decisions recorded per day.</p>
        </Card>
        <Card>
          <h2 className="text-sm font-semibold text-ink">Team activity</h2>
          {data.charts.team_project_activity.length ? <div className="mt-2 divide-y divide-line">{data.charts.team_project_activity.slice(0, 6).map((member) => <div key={member.user_id} className="flex items-center justify-between gap-3 py-2 text-xs"><span className="truncate text-ink">{member.full_name || member.email}</span><span className="shrink-0 text-muted">{member.analyses} analyses · {member.last_activity ? new Date(member.last_activity).toLocaleDateString() : "No activity"}</span></div>)}</div> : <p className="mt-3 text-xs text-muted">No recent team project activity.</p>}
        </Card>
      </div>
      <div className="mb-5 grid gap-3 lg:grid-cols-2">
        <Card>
          <div className="mb-3 flex items-center justify-between gap-3">
            <div><h2 className="text-sm font-semibold text-ink">Project energy consumption</h2><p className="mt-1 text-xs text-muted">Successful stored benchmark runs; measured values, not predictions.</p></div>
            <Badge>{number(data.stats.benchmarks)} runs</Badge>
          </div>
          {data.charts.project_energy.length ? (
            <div className="space-y-3">
              {data.charts.project_energy.map((project) => (
                <div key={project.project_id}>
                  <div className="mb-1 flex justify-between gap-3 text-xs"><Link href={`/company/projects/${project.project_id}`} className="truncate text-ink hover:text-accent">{project.project_name}</Link><span className="shrink-0 text-muted">{number(project.energy_kwh, 6)} kWh</span></div>
                  <div className="h-1.5 overflow-hidden rounded bg-surface-3"><div className="h-full rounded bg-info" style={{ width: `${Math.max(2, Math.min(100, project.energy_kwh / Math.max(0.000001, ...data.charts.project_energy.map((item) => item.energy_kwh)) * 100))}%` }} /></div>
                </div>
              ))}
            </div>
          ) : <EmptyState title="No benchmark records" message="Measured energy data will appear when successful benchmark rows are stored for company projects." />}
        </Card>
        <Card>
          <h2 className="text-sm font-semibold text-ink">Issues by project</h2>
          <div className="mt-3 divide-y divide-line">
            {data.charts.project_findings.length ? data.charts.project_findings.map((project) => (
              <div key={project.project_id} className="flex items-center justify-between gap-3 py-2.5 text-xs">
                <Link href={`/company/projects/${project.project_id}`} className="truncate font-medium text-ink hover:text-accent">{project.project_name}</Link>
                <span className="shrink-0 text-muted">{project.findings} issues · {project.high_findings} high</span>
              </div>
            )) : <p className="py-3 text-xs text-muted">No project findings are recorded yet.</p>}
          </div>
        </Card>
      </div>
      <div className="grid gap-3 lg:grid-cols-2">
        <Card>
          <h2 className="text-sm font-semibold text-ink">Recent organization activity</h2>
          {data.recent_activity.length ? <div className="mt-3 divide-y divide-line">{data.recent_activity.map((activity) => (
            <div key={activity.id} className="flex items-center justify-between gap-3 py-2.5 text-xs">
              <span className="min-w-0 truncate text-ink">{activity.actor_name || "Team member"} · {activity.action.replaceAll(".", " ")}</span>
              <span className="shrink-0 text-muted">{activity.created_at ? new Date(activity.created_at).toLocaleDateString() : "—"}</span>
            </div>
          ))}</div> : <p className="mt-3 text-xs text-muted">No activity recorded yet.</p>}
        </Card>
        <Card>
          <h2 className="text-sm font-semibold text-ink">Measurement integrity</h2>
          <p className="mt-2 text-xs leading-relaxed text-muted">{data.savings_basis}</p>
          <p className="mt-3 text-xs leading-relaxed text-muted">This dashboard reads benchmark rows persisted in the database. The current benchmark service returns results to its caller but does not itself persist them.</p>
          <div className="mt-4 flex flex-wrap gap-2">
            <Link href="/company/projects" className="rounded-lg bg-accent px-3 py-2 text-xs font-semibold text-canvas">Manage projects</Link>
            <Link href="/company/analytics" className="rounded-lg border border-line bg-surface-2 px-3 py-2 text-xs font-medium text-ink">View analytics</Link>
          </div>
        </Card>
      </div>
      <Card className="mt-5 overflow-x-auto">
        <h2 className="mb-3 text-sm font-semibold text-ink">Original vs optimized benchmark performance</h2>
        {data.charts.benchmark_comparisons.length ? <table className="w-full min-w-[640px] text-left text-xs"><thead className="text-muted"><tr><th className="pb-2">Project</th><th className="pb-2">Original time</th><th className="pb-2">Optimized time</th><th className="pb-2">Energy saved</th><th className="pb-2">Carbon reduced</th></tr></thead><tbody className="divide-y divide-line">{data.charts.benchmark_comparisons.map((row, index) => <tr key={`${row.candidate_id}-${index}`}><td className="py-2.5">{row.project_name}</td><td className="py-2.5">{row.original_execution_time_ms == null ? "—" : `${number(row.original_execution_time_ms, 2)} ms`}</td><td className="py-2.5">{row.optimized_execution_time_ms == null ? "—" : `${number(row.optimized_execution_time_ms, 2)} ms`}</td><td className="py-2.5">{row.energy_saved_kwh == null ? "—" : `${number(row.energy_saved_kwh, 7)} kWh`}</td><td className="py-2.5">{row.carbon_reduced_kg == null ? "—" : `${number(row.carbon_reduced_kg, 7)} kg`}</td></tr>)}</tbody></table> : <EmptyState title="No paired benchmark results" message="This comparison uses successful original and candidate runs with a shared candidate ID." />}
      </Card>
    </>
  );
}
