"use client";

import Link from "next/link";
import { useEffect, useState } from "react";

import { FindingsExplorer } from "@/components/workspace/FindingsExplorer";
import { StageHeader } from "@/components/workspace/StageChrome";
import { useWorkspace, targetName } from "@/components/workspace/WorkspaceContext";
import { Alert, Badge, Card, EmptyState, buttonGhost } from "@/components/ui";
import type { Detection } from "@/lib/types";

type SeverityFilter = "all" | "high" | "medium" | "low";

export function ScanFindingsView() {
  const { scan } = useWorkspace();
  const [severity, setSeverity] = useState<SeverityFilter>("all");
  const [category, setCategory] = useState("all");
  const [file, setFile] = useState("all");

  useEffect(() => {
    const params = new URLSearchParams(window.location.search);
    const requestedSeverity = params.get("severity");
    if (requestedSeverity === "high" || requestedSeverity === "medium" || requestedSeverity === "low") {
      setSeverity(requestedSeverity);
    }
    setCategory(params.get("category") || "all");
    setFile(params.get("file") || "all");
  }, []);

  if (!scan) return <EmptyState icon="⌕" title="No scan in this session" message="Return to the project scan and run a scan to see findings." />;
  const detections: Detection[] = scan.detections;

  return <>
    <StageHeader stage="scan" title="All findings" description={`${detections.length} static pattern${detections.length === 1 ? "" : "s"} in ${targetName(scan.filePath) || scan.filePath}. Select a finding to inspect its evidence.`}
      actions={<Link href="/workspace/scan" className={buttonGhost}>Back to overview</Link>} />
    {detections.length ? <FindingsExplorer detections={detections} copySource={targetName(scan.filePath) || scan.filePath}
      initialSeverity={severity} initialCategory={category} initialFile={file} /> : <Card><Alert tone="info" title="No findings">This scan did not match any known patterns.</Alert></Card>}
  </>;
}

export function FindingDetailView({ index }: { index: number }) {
  const { scan } = useWorkspace();
  const finding = scan?.detections[index];
  if (!scan || !finding) return <EmptyState icon="⌕" title="Finding not available" message="Run a scan in this session, then open a finding from the overview." />;

  const location = finding.location;
  const fileLabel = location?.file ?? (scan.scope === "file" ? targetName(scan.filePath) : null);

  return <>
    <StageHeader stage="scan" title={finding.subcategory_name} description={`${finding.rule_id ? `${finding.rule_id} · ` : ""}${finding.category_id} / ${finding.subcategory_id}`}
      actions={<Link href="/workspace/scan/findings" className={buttonGhost}>All findings</Link>} />
    <div className="mb-4 flex flex-wrap items-center gap-2">
      <Badge tone={finding.severity === "high" ? "danger" : finding.severity === "medium" ? "warn" : "info"}>{finding.severity} priority</Badge>
      {finding.rule_id ? <Badge tone="info" className="font-mono">{finding.rule_id}</Badge> : null}
      {fileLabel ? <span className="font-mono text-xs text-muted">{fileLabel}{location?.line ? `:${location.line}` : ""}</span> : null}
      {location?.function ? <span className="font-mono text-xs text-muted">{location.function}()</span> : null}
    </div>

    <div className="grid gap-4 lg:grid-cols-[minmax(0,1fr)_280px]">
      <Card>
        <p className="overline mb-2">What the scan noticed</p>
        <p className="text-sm leading-relaxed text-ink">{finding.description}</p>
        {finding.suggestion ? <div className="mt-5 rounded-lg border border-accent/25 bg-accent-soft/30 p-4">
          <p className="overline mb-1 text-accent">Possible direction</p>
          <p className="text-sm leading-relaxed text-ink">{finding.suggestion}</p>
        </div> : null}
        {finding.evidence ? <details className="mt-5 rounded-lg border border-line bg-surface-2/40 p-3">
          <summary className="cursor-pointer text-xs font-medium text-muted">Detection evidence</summary>
          <p className="mt-2 text-xs leading-relaxed text-muted">{finding.evidence}</p>
        </details> : null}
      </Card>
      <Card className="!p-4">
        <p className="overline mb-3">Next step</p>
        <p className="text-sm font-medium text-ink">A static pattern is a lead, not an energy measurement.</p>
        <p className="mt-2 text-xs leading-relaxed text-muted">Run the project to see whether this workload produces measurable energy use.</p>
        <Link href="/workspace/measure" className="mt-4 inline-flex text-sm font-semibold text-accent hover:underline">Measure this project</Link>
      </Card>
    </div>
    <div className="mt-5 flex justify-between border-t border-line pt-4 text-xs">
      {index > 0 ? <Link href={`/workspace/scan/findings/${index - 1}`} className="text-muted hover:text-accent">Previous finding</Link> : <span />}
      {index < scan.detections.length - 1 ? <Link href={`/workspace/scan/findings/${index + 1}`} className="text-muted hover:text-accent">Next finding</Link> : <Link href="/workspace/scan/findings" className="text-muted hover:text-accent">Back to all findings</Link>}
    </div>
  </>;
}
