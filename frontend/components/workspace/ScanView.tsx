"use client";

import Link from "next/link";
import { useState, type ReactNode } from "react";

import { StageHeader } from "@/components/workspace/StageChrome";
import { DETECTION_LANGUAGES, useWorkspace, targetName } from "@/components/workspace/WorkspaceContext";
import { Alert, Badge, Card, EmptyState, MetricCard, buttonPrimary, inputClass } from "@/components/ui";
import { apiPost } from "@/lib/api";
import { formatInteger } from "@/lib/format";
import type { Detection, DetectionSummary } from "@/lib/types";

type ScanResponse = {
  file_path: string; language: string; line_count: number; function_count: number;
  class_count: number; loop_count: number; detections: Detection[];
  detection_summary?: DetectionSummary;
};

export function ScanView() {
  const { settings, updateSettings, scan, setScan } = useWorkspace();
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function runScan() {
    const filePath = settings.filePath.trim();
    if (!filePath) {
      setError("Enter a source file path to scan.");
      return;
    }
    setLoading(true);
    setError(null);
    try {
      const response = await apiPost<ScanResponse>("/api/detect", {
        file_path: filePath,
        language: settings.language || "auto",
      });
      setScan({
        filePath: response.file_path,
        scope: "file",
        language: response.language,
        lineCount: response.line_count,
        functionCount: response.function_count,
        classCount: response.class_count,
        loopCount: response.loop_count,
        detections: response.detections ?? [],
        summary: response.detection_summary ?? null,
        scannedAt: new Date().toISOString(),
      });
      updateSettings({ language: response.language });
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : String(caught));
    } finally {
      setLoading(false);
    }
  }

  const detections = scan?.detections ?? [];
  const count = detections.length;
  const rankedFindings = detections.map((item, index) => ({ item, index })).sort((a, b) => {
    const rank: Record<string, number> = { high: 0, medium: 1, low: 2 };
    return (rank[a.item.severity] ?? 3) - (rank[b.item.severity] ?? 3)
      || (a.item.location?.line ?? Number.MAX_SAFE_INTEGER) - (b.item.location?.line ?? Number.MAX_SAFE_INTEGER);
  });
  const severityCounts = ["high", "medium", "low"].map((key) => ({
    key,
    count: Number(scan?.summary?.by_severity?.[key] ?? detections.filter((item) => item.severity === key).length),
  }));
  const categories = groupCounts(detections, (item) => item.category_id, (item) => item.category_name).slice(0, 5);
  const maxSeverity = Math.max(...severityCounts.map((item) => item.count), 1);
  const maxCategory = Math.max(...categories.map((item) => item.count), 1);
  const highCount = severityCounts[0].count;

  return <>
    <StageHeader stage="scan" title="Code scan" description="See the most important patterns first. Open a finding for the full evidence." />
    <Card className="mb-5 !p-4">
      <div className="flex flex-col gap-3 sm:flex-row sm:items-end">
        <label className="min-w-0 flex-1">
          <span className="mb-1.5 block text-xs font-medium text-muted">Source file</span>
          <input className={inputClass} value={settings.filePath}
            onChange={(event) => updateSettings({ filePath: event.target.value })}
            placeholder="C:/projects/my-app/main.py" disabled={loading}
            onKeyDown={(event) => { if (event.key === "Enter") void runScan(); }} />
        </label>
        <label className="block sm:w-44">
          <span className="mb-1.5 block text-xs font-medium text-muted">Language</span>
          <select className={inputClass} value={settings.language}
            onChange={(event) => updateSettings({ language: event.target.value })}
            disabled={loading}>
            {DETECTION_LANGUAGES.map((item) => (
              <option key={item.value} value={item.value}>{item.label}</option>
            ))}
          </select>
        </label>
        <button type="button" className={buttonPrimary} onClick={() => void runScan()} disabled={loading}>
          {loading ? "Scanning..." : scan ? "Scan again" : "Scan file"}
        </button>
      </div>
      {error ? <div className="mt-3"><Alert tone="danger" title="Scan failed">{error}</Alert></div> : null}
    </Card>

    {!scan ? <EmptyState icon="⌕" title="Your scan overview will appear here" message="Scan a Python, C++, or JavaScript file to see where potential hotspots appear." /> : <>
      <div className="mb-4 flex flex-wrap items-end justify-between gap-2">
        <div><p className="overline">Latest scan</p><h2 className="text-lg font-semibold text-ink">{targetName(scan.filePath) || scan.filePath}</h2></div>
        <div className="flex items-center gap-2"><Badge tone="info">{scan.language.toUpperCase()}</Badge><span className="text-[11px] text-muted">{new Date(scan.scannedAt).toLocaleString()}</span></div>
      </div>
      <div className="mb-5 grid gap-3 sm:grid-cols-3">
        <MetricCard label="Potential hotspots" value={formatInteger(count)} tone={count ? "warn" : "accent"} hint="Static patterns, not measured energy" />
        <MetricCard label="High priority" value={formatInteger(highCount)} tone={highCount ? "danger" : "muted"} hint="Start your review here" />
        <MetricCard label="Lines reviewed" value={formatInteger(scan.lineCount)} hint={`${scan.functionCount} functions · ${scan.loopCount} loops`} />
      </div>

      {count === 0 ? <Card className="mb-5"><EmptyState icon="✓" title="No known patterns matched" message="This is not proof of low energy use. Run the project to collect runtime measurements." /></Card> : <>
        <div className="mb-5 grid gap-4 lg:grid-cols-2">
          <ChartCard title="Findings by severity" subtitle="Select a level to review matching findings">
            {severityCounts.map((item) => <BarLink key={item.key} label={capitalize(item.key)} count={item.count} max={maxSeverity}
              href={`/workspace/scan/findings?severity=${item.key}`} tone={item.key === "high" ? "danger" : item.key === "medium" ? "warn" : "info"} />)}
          </ChartCard>
          <ChartCard title="Common patterns" subtitle="Select a category to filter the findings">
            {categories.map((item) => <BarLink key={item.id} label={item.name} count={item.count} max={maxCategory}
              href={`/workspace/scan/findings?category=${encodeURIComponent(item.id)}`} tone="accent" />)}
          </ChartCard>
          <ChartCard title="Needs attention" subtitle="Highest severity findings first">
            <div className="divide-y divide-line">
              {rankedFindings.slice(0, 5).map(({ item, index }) => <Link key={`${item.subcategory_id}-${index}`} href={`/workspace/scan/findings/${index}`}
                className="flex items-center gap-3 py-2.5 first:pt-0 last:pb-0 hover:text-accent">
                <SeverityDot severity={item.severity} />
                <span className="min-w-0 flex-1"><span className="block truncate text-xs font-medium text-ink">{item.rule_id ? `${item.rule_id} · ` : ""}{item.subcategory_name}</span>
                  <span className="block truncate text-[10px] text-muted">{item.location?.function ? `${item.location.function}() · ` : ""}line {item.location?.line ?? "—"}</span></span>
                <span className="shrink-0 text-[10px] text-muted">Open</span>
              </Link>)}
            </div>
          </ChartCard>
        </div>
        <div className="flex flex-wrap items-center justify-between gap-3 border-t border-line pt-4">
          <p className="text-xs text-muted">Patterns are static signals; measure the run to confirm energy use.</p>
          <Link href="/workspace/scan/findings" className="text-sm font-semibold text-accent hover:underline">View all {count} findings</Link>
        </div>
      </>}
      <div className="mt-5"><Link href="/workspace/measure" className={buttonPrimary}>Measure this project</Link></div>
    </>}
  </>;
}

function ChartCard({ title, subtitle, children }: { title: string; subtitle: string; children: ReactNode }) {
  return <Card className="!p-4"><div className="mb-4"><h3 className="text-sm font-semibold text-ink">{title}</h3><p className="mt-1 text-[11px] text-muted">{subtitle}</p></div><div className="space-y-3">{children}</div></Card>;
}

function BarLink({ label, count, max, href, tone }: { label: string; count: number; max: number; href: string; tone: string }) {
  const fill = tone === "danger" ? "bg-danger" : tone === "warn" ? "bg-warn" : tone === "info" ? "bg-info" : "bg-accent";
  return <Link href={href} className="group block rounded-md px-1 py-0.5 hover:bg-surface-2" aria-label={`Show ${label}: ${count} findings`}>
    <div className="mb-1 flex justify-between gap-3 text-xs"><span className="truncate text-ink group-hover:text-accent">{label}</span><span className="font-mono text-muted">{count}</span></div>
    <div className="h-2 overflow-hidden rounded-full bg-surface-3"><div className={`h-full rounded-full ${fill}`} style={{ width: `${Math.max(count ? 4 : 0, count / max * 100)}%` }} /></div>
  </Link>;
}

function SeverityDot({ severity }: { severity: string }) {
  const color = severity === "high" ? "bg-danger" : severity === "medium" ? "bg-warn" : "bg-info";
  return <span className={`h-2 w-2 shrink-0 rounded-full ${color}`} aria-label={`${severity} severity`} />;
}

function groupCounts(detections: Detection[], getId: (item: Detection) => string | undefined, getName: (item: Detection) => string | undefined) {
  const grouped = new Map<string, { id: string; name: string; count: number }>();
  for (const item of detections) {
    const id = getId(item) || "unknown";
    const current = grouped.get(id) ?? { id, name: getName(item) || id, count: 0 };
    current.count += 1;
    grouped.set(id, current);
  }
  return [...grouped.values()].sort((a, b) => b.count - a.count || a.name.localeCompare(b.name));
}

function capitalize(value: string) {
  return value.charAt(0).toUpperCase() + value.slice(1);
}
