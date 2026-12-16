"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";

import { Alert, Badge, Card, CodeBlock, EmptyState, PageHeader, Spinner, buttonDanger, buttonGhost, buttonPrimary } from "@/components/ui";
import {
  companyDelete,
  companyGet,
  companyPost,
  companyPut,
  chooseCompanyOrganization,
  downloadCompanyReport,
  readCompanyFile,
  setCompanyOrganizationId,
  uploadCompanyFile,
  type CompanyOrganization,
  type CompanyCandidate,
  type CompanyFile,
  type CompanyFinding,
  type CompanyProjectDetail as Detail,
  type CompanyMember,
} from "@/lib/companyApi";

function message(error: unknown) {
  return error instanceof Error ? error.message : String(error);
}

export function CompanyProjectDetail({ projectId }: { projectId: string }) {
  const [detail, setDetail] = useState<Detail | null>(null);
  const [members, setMembers] = useState<CompanyMember[]>([]);
  const [assignments, setAssignments] = useState<{ user_id: string; full_name: string; email: string; role: string }[]>([]);
  const [selectedFile, setSelectedFile] = useState<string | null>(null);
  const [source, setSource] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [assignUser, setAssignUser] = useState("");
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
      const [projectResult, teamResult, assignmentsResult] = await Promise.all([
        companyGet<Detail>(`/projects/${encodeURIComponent(projectId)}`),
        companyGet<{ members: CompanyMember[] }>("/team"),
        companyGet<{ assignments: { user_id: string; full_name: string; email: string; role: string }[] }>(`/projects/${encodeURIComponent(projectId)}/assignments`),
      ]);
      setDetail(projectResult);
      setMembers(teamResult.members.filter((member) => member.is_active));
      setAssignments(assignmentsResult.assignments);
    } catch (caught) {
      setError(message(caught));
    } finally {
      setLoading(false);
    }
  }, [projectId]);

  useEffect(() => { void load(); }, [load]);

  async function uploadFiles(files: FileList | null) {
    if (!files?.length) return;
    setBusy(true);
    setError(null);
    setNotice(null);
    try {
      for (const file of Array.from(files)) await uploadCompanyFile(projectId, file);
      setNotice(`${files.length} file${files.length === 1 ? "" : "s"} uploaded.`);
      await load();
    } catch (caught) { setError(message(caught)); }
    finally { setBusy(false); }
  }

  async function analyze() {
    setBusy(true);
    setError(null);
    setNotice(null);
    try {
      const result = await companyPost<{ status: string; finding_count: number; warnings: string[] }>(`/projects/${encodeURIComponent(projectId)}/analyze`);
      setNotice(`Analysis ${result.status.toLowerCase()}: ${result.finding_count} issue(s) found.${result.warnings.length ? ` ${result.warnings.join(" ")}` : ""}`);
      await load();
    } catch (caught) { setError(message(caught)); }
    finally { setBusy(false); }
  }

  async function showSource(file: CompanyFile) {
    setSelectedFile(file.id);
    setSource(null);
    setError(null);
    try { setSource(await readCompanyFile(projectId, file.id)); }
    catch (caught) { setError(message(caught)); }
  }

  async function removeFile(file: CompanyFile) {
    if (!window.confirm(`Remove "${file.file_name}" and its stored findings?`)) return;
    setError(null);
    try {
      await companyDelete(`/projects/${encodeURIComponent(projectId)}/files/${encodeURIComponent(file.id)}`);
      if (selectedFile === file.id) { setSelectedFile(null); setSource(null); }
      await load();
    } catch (caught) { setError(message(caught)); }
  }

  async function generate(finding: CompanyFinding) {
    setBusy(true);
    setError(null);
    try {
      await companyPost(`/projects/${encodeURIComponent(projectId)}/findings/${encodeURIComponent(finding.id)}/candidates`);
      setNotice("Optimization candidate generation completed.");
      await load();
    } catch (caught) { setError(message(caught)); }
    finally { setBusy(false); }
  }

  async function verify(candidate: CompanyCandidate) {
    setBusy(true);
    setError(null);
    try {
      const result = await companyPost<{ status: string; message: string }>(`/projects/${encodeURIComponent(projectId)}/candidates/${encodeURIComponent(candidate.id)}/verify`);
      setNotice(`${result.status}: ${result.message}`);
      await load();
    } catch (caught) { setError(message(caught)); }
    finally { setBusy(false); }
  }

  async function decide(candidate: CompanyCandidate, decision: "ACCEPTED" | "REJECTED") {
    setError(null);
    try {
      await companyPost(`/projects/${encodeURIComponent(projectId)}/candidates/${encodeURIComponent(candidate.id)}/decision`, { decision });
      setNotice(`Candidate ${decision.toLowerCase()}.`);
      await load();
    } catch (caught) { setError(message(caught)); }
  }

  async function assign() {
    if (!assignUser) return;
    setError(null);
    try {
      await companyPut(`/projects/${encodeURIComponent(projectId)}/assignments`, { user_id: assignUser, role: "developer" });
      setAssignUser("");
      await load();
    } catch (caught) { setError(message(caught)); }
  }

  async function unassign(userId: string) {
    if (!window.confirm("Remove this member's project assignment?")) return;
    setError(null);
    try {
      await companyDelete(`/projects/${encodeURIComponent(projectId)}/assignments/${encodeURIComponent(userId)}`);
      await load();
    } catch (caught) { setError(message(caught)); }
  }

  async function downloadReport() {
    try { await downloadCompanyReport(`/reports/project/${encodeURIComponent(projectId)}.csv`, `oasis-project-${projectId}.csv`); }
    catch (caught) { setError(message(caught)); }
  }

  if (loading && !detail) return <div className="rounded-xl border border-line bg-surface px-5 py-8 text-center"><Spinner label="Loading project…" /></div>;
  if (!detail) return <Alert tone="danger" title="Project unavailable">{error || "No project details were returned."}</Alert>;

  const assignedIds = new Set(assignments.map((member) => member.user_id));
  const unassigned = members.filter((member) => !assignedIds.has(member.id) && member.role !== "owner");
  const canWriteProject = detail.role !== "viewer";

  return (
    <>
      <PageHeader overline="Company project" title={detail.project.name} description={`${detail.project.programming_language} · ${detail.project.description || "No description provided."}`}
        actions={<><select aria-label="Select organization" className="rounded-lg border border-line bg-surface-2 px-3 py-2 text-sm text-ink" value={organizationId} onChange={(event) => { setCompanyOrganizationId(event.target.value); setOrganizationId(event.target.value); void load(); }}><option value="">Select organization</option>{organizations.map((organization) => <option key={organization.id} value={organization.id}>{organization.name}</option>)}</select><Link href="/company/projects" className={buttonGhost}>All projects</Link><button type="button" className={buttonGhost} onClick={() => void downloadReport()}>Download report</button></>} />
      {error ? <div className="mb-4"><Alert tone="danger" title="Action failed">{error}</Alert></div> : null}
      {notice ? <div className="mb-4"><Alert tone="info" title="Update">{notice}</Alert></div> : null}
      <div className="mb-4 grid gap-3 md:grid-cols-3">
        <Card><p className="overline">Project status</p><p className="mt-2 text-sm font-semibold text-ink">{detail.project.status || "Active"}</p><p className="mt-1 text-xs text-muted">{detail.analyses.length} analysis runs · {detail.findings.length} findings</p></Card>
        <Card><p className="overline">Project access</p><p className="mt-2 text-xs leading-relaxed text-muted">Private source is not opened automatically. Preview is available only after choosing a file.</p></Card>
        <Card><p className="overline">Measured benchmarks</p><p className="mt-2 text-sm font-semibold text-ink">{detail.benchmarks.length} stored runs</p><p className="mt-1 text-xs text-muted">The current benchmark service returns results but does not persist them to the database.</p></Card>
      </div>
      <Card className="mb-4">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div><h2 className="text-sm font-semibold text-ink">Project source files</h2><p className="mt-1 text-xs text-muted">Upload source files or a ZIP archive. Analysis currently supports Python files.</p></div>
          <div className="flex items-center gap-2">
            {canWriteProject ? <><label className={`${buttonGhost} cursor-pointer`}>Upload files<input type="file" multiple className="sr-only" onChange={(event) => void uploadFiles(event.target.files)} disabled={busy} /></label>
            <label className={`${buttonGhost} cursor-pointer`}>Upload ZIP<input type="file" accept=".zip,application/zip" className="sr-only" onChange={(event) => void uploadFiles(event.target.files)} disabled={busy} /></label>
            <button type="button" className={buttonPrimary} disabled={busy || detail.files.length === 0} onClick={() => void analyze()}>{busy ? "Working…" : "Analyze code"}</button></> : null}
          </div>
        </div>
        {detail.files.length ? <div className="mt-4 divide-y divide-line">{detail.files.map((file) => <div key={file.id} className="flex flex-wrap items-center justify-between gap-2 py-2.5 text-xs"><div><span className="font-medium text-ink">{file.file_name}</span><span className="ml-2 text-muted">{file.file_size ? `${(file.file_size / 1024).toFixed(1)} KB` : ""}</span></div><div className="flex gap-2"><button type="button" className={buttonGhost} onClick={() => void showSource(file)}>Preview source</button>{canWriteProject ? <button type="button" className={buttonDanger} onClick={() => void removeFile(file)}>Remove</button> : null}</div></div>)}</div> : <div className="mt-4"><EmptyState title="No source files" message="Upload code files or a ZIP to start a static analysis." /></div>}
        {selectedFile && source !== null ? <div className="mt-4"><div className="mb-2 flex justify-between text-xs text-muted"><span>Explicit source preview: {detail.files.find((file) => file.id === selectedFile)?.file_name}</span><button type="button" onClick={() => { setSelectedFile(null); setSource(null); }} className="text-accent">Close preview</button></div><CodeBlock code={source} language="source" maxHeight={480} /></div> : null}
      </Card>
      <div className="grid gap-4 xl:grid-cols-[minmax(0,1.5fr)_minmax(280px,0.7fr)]">
        <div className="space-y-4">
          <Card>
            <h2 className="mb-3 text-sm font-semibold text-ink">Detected issues</h2>
            {detail.findings.length ? <div className="space-y-3">{detail.findings.map((finding) => <FindingCard key={finding.id} finding={finding} onGenerate={() => void generate(finding)} busy={busy} canWrite={canWriteProject} />)}</div> : <EmptyState title="No findings yet" message="Run a project analysis after uploading Python source files." />}
          </Card>
          <Card>
            <h2 className="mb-3 text-sm font-semibold text-ink">Optimization candidates</h2>
            {detail.candidates.length ? <div className="space-y-3">{detail.candidates.map((candidate) => <CandidateCard key={candidate.id} candidate={candidate} onVerify={() => void verify(candidate)} onDecision={(decision) => void decide(candidate, decision)} busy={busy} canWrite={canWriteProject} />)}</div> : <EmptyState title="No candidates yet" message="Generate candidates from an issue above. Candidate behavior is not executed or claimed verified." />}
          </Card>
        </div>
        <div className="space-y-4">
          <Card><h2 className="mb-3 text-sm font-semibold text-ink">Project assignments</h2>
            {detail.role === "owner" || detail.role === "manager" ? <div className="mb-3 flex gap-2"><select className="min-w-0 flex-1 rounded-lg border border-line bg-surface-2 px-2 py-2 text-xs text-ink" value={assignUser} onChange={(event) => setAssignUser(event.target.value)}><option value="">Select a team member</option>{unassigned.map((member) => <option key={member.id} value={member.id}>{member.full_name || member.email}</option>)}</select><button className={buttonPrimary} type="button" disabled={!assignUser} onClick={() => void assign()}>Assign</button></div> : null}
            {assignments.length ? <div className="divide-y divide-line">{assignments.map((member) => <div key={member.user_id} className="flex items-center justify-between gap-2 py-2 text-xs"><span className="min-w-0 truncate text-ink">{member.full_name || member.email}<span className="ml-1 text-muted">· {member.role}</span></span>{detail.role === "owner" || detail.role === "manager" ? <button className="text-danger" type="button" onClick={() => void unassign(member.user_id)}>Remove</button> : null}</div>)}</div> : <p className="text-xs text-muted">No team members assigned.</p>}
          </Card>
          <Card><h2 className="mb-3 text-sm font-semibold text-ink">Analysis history</h2>{detail.analyses.length ? <div className="divide-y divide-line">{detail.analyses.map((analysis) => <div key={analysis.id} className="flex items-center justify-between gap-2 py-2 text-xs"><span className="text-ink">{analysis.status} · {analysis.total_findings} findings</span><span className="text-muted">{analysis.created_at ? new Date(analysis.created_at).toLocaleDateString() : "—"}</span></div>)}</div> : <p className="text-xs text-muted">No analysis runs yet.</p>}</Card>
          <Card><h2 className="mb-3 text-sm font-semibold text-ink">Benchmark history</h2>{detail.benchmarks.length ? <div className="divide-y divide-line">{detail.benchmarks.map((run) => <div key={run.id} className="py-2 text-xs"><div className="flex justify-between gap-2"><span className="text-ink">{run.run_type} · {run.status}</span><span className="text-muted">{run.created_at ? new Date(run.created_at).toLocaleDateString() : "—"}</span></div><p className="mt-1 text-muted">{run.execution_time_ms == null ? "—" : `${run.execution_time_ms} ms`} · {run.energy_consumption_kwh == null ? "—" : `${run.energy_consumption_kwh} kWh`} · {run.carbon_emissions_kg == null ? "—" : `${run.carbon_emissions_kg} kg CO₂`}</p></div>)}</div> : <p className="text-xs text-muted">No persisted benchmark records.</p>}</Card>
        </div>
      </div>
    </>
  );
}

function FindingCard({ finding, onGenerate, busy, canWrite }: { finding: CompanyFinding; onGenerate: () => void; busy: boolean; canWrite: boolean }) {
  const tone = ["critical", "high"].includes((finding.severity || "").toLowerCase()) ? "danger" : finding.severity?.toLowerCase() === "medium" ? "warn" : "muted";
  return <div className="rounded-lg border border-line bg-surface-2 p-3"><div className="flex flex-wrap items-center justify-between gap-2"><p className="font-medium text-ink">{finding.title}</p><Badge tone={tone}>{finding.severity || "unknown"}</Badge></div><p className="mt-1 text-xs text-muted">{finding.category_name || "Uncategorized"}{finding.subcategory_name ? ` / ${finding.subcategory_name}` : ""} · {finding.file_name || "unknown file"}{finding.line_start ? `:${finding.line_start}` : ""}</p>{finding.description ? <p className="mt-2 whitespace-pre-wrap text-xs leading-relaxed text-muted">{finding.description}</p> : null}{finding.code_snippet ? <pre className="mt-2 max-h-40 overflow-auto rounded bg-canvas p-2 font-mono text-[11px] text-ink">{finding.code_snippet}</pre> : null}{canWrite ? <div className="mt-3 flex justify-end"><button type="button" className={buttonGhost} onClick={onGenerate} disabled={busy}>Generate optimization candidates</button></div> : null}</div>;
}

function CandidateCard({ candidate, onVerify, onDecision, busy, canWrite }: { candidate: CompanyCandidate; onVerify: () => void; onDecision: (decision: "ACCEPTED" | "REJECTED") => void; busy: boolean; canWrite: boolean }) {
  return <div className="rounded-lg border border-line bg-surface-2 p-3"><div className="flex flex-wrap items-center justify-between gap-2"><p className="font-medium text-ink">{candidate.finding_title || candidate.strategy || "Optimization candidate"}</p><Badge>{candidate.verification_status || "UNVERIFIED"}</Badge></div><p className="mt-1 text-xs text-muted">{candidate.strategy || "Strategy not specified"}{candidate.ranking_score == null ? "" : ` · rank ${candidate.ranking_score.toFixed(2)}`}</p>{candidate.explanation ? <p className="mt-2 text-xs text-muted">{candidate.explanation}</p> : null}<div className="mt-3 grid gap-2 lg:grid-cols-2"><div><p className="mb-1 text-[10px] uppercase text-muted">Original</p><CodeBlock code={candidate.original_code || "Original source unavailable"} language="code" maxHeight={200} /></div><div><p className="mb-1 text-[10px] uppercase text-muted">Candidate</p><CodeBlock code={candidate.optimized_code} language="code" maxHeight={200} /></div></div>{candidate.predicted_impact ? <p className="mt-2 text-xs text-muted">Predicted impact only: {candidate.predicted_impact}</p> : null}{canWrite ? <><div className="mt-3 flex flex-wrap justify-end gap-2"><button type="button" className={buttonGhost} disabled={busy} onClick={onVerify}>Syntax check</button><button type="button" className={buttonDanger} onClick={() => onDecision("REJECTED")}>Reject</button><button type="button" className={buttonPrimary} onClick={() => onDecision("ACCEPTED")}>Accept</button></div><p className="mt-2 text-right text-[10px] text-muted">Syntax check does not verify behavior; accepted code is not written to your files.</p></> : null}</div>;
}
