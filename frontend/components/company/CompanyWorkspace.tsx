"use client";

import Link from "next/link";
import { useCallback, useEffect, useMemo, useState, type FormEvent } from "react";

import { Alert, Badge, Card, EmptyState, Field, PageHeader, Spinner, buttonDanger, buttonGhost, buttonPrimary, inputClass } from "@/components/ui";
import {
  companyDelete,
  companyGet,
  companyPatch,
  companyPost,
  companyPut,
  downloadCompanyReport,
  chooseCompanyOrganization,
  setCompanyOrganizationId,
  type CompanyInvitation,
  type CompanyMember,
  type CompanyOrganization,
  type CompanyProject,
} from "@/lib/companyApi";

type Section = "projects" | "team" | "analytics" | "ci" | "reports" | "settings";
type OrganizationData = {
  organization: {
    name: string;
    description: string | null;
    contact_email: string | null;
    contact_phone: string | null;
    website: string | null;
    created_at: string | null;
    role: string;
    energy_warning_threshold: number;
    energy_failure_threshold: number;
  };
};

const TITLES: Record<Section, { title: string; description: string }> = {
  projects: { title: "Company projects", description: "Manage projects, upload source files, and review project analysis history." },
  team: { title: "Team management", description: "Invite colleagues, manage organization roles, and review member activity." },
  analytics: { title: "Energy & performance analytics", description: "Organization-wide activity and verified benchmark evidence from stored records." },
  ci: { title: "CI/CD integration", description: "Configure GitHub repository reporting and review pipeline findings and policy outcomes." },
  reports: { title: "Company reports", description: "Download project-level and organization-level analysis reports." },
  settings: { title: "Company settings", description: "Manage organization profile and CI policy thresholds." },
};

function errText(error: unknown) {
  return error instanceof Error ? error.message : String(error);
}

export function CompanyWorkspace({ section }: { section: Section }) {
  const [projects, setProjects] = useState<CompanyProject[]>([]);
  const [members, setMembers] = useState<CompanyMember[]>([]);
  const [invitations, setInvitations] = useState<CompanyInvitation[]>([]);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [query, setQuery] = useState("");
  const [organization, setOrganization] = useState<OrganizationData["organization"] | null>(null);
  const [form, setForm] = useState({ name: "", description: "", contact_email: "", contact_phone: "", website: "", energy_warning_threshold: 3, energy_failure_threshold: 10 });
  const [projectForm, setProjectForm] = useState({ name: "", description: "", programming_language: "Python" });
  const [inviteForm, setInviteForm] = useState({ email: "", role: "developer" });
  const [invitationLink, setInvitationLink] = useState<string | null>(null);
  const [acceptToken, setAcceptToken] = useState("");
  const [organizations, setOrganizations] = useState<CompanyOrganization[]>([]);
  const [organizationId, setOrganizationId] = useState("");
  const [organizationRole, setOrganizationRole] = useState("");
  const canManageOrganization = organizationRole === "owner" || organizationRole === "manager";

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const context = await companyGet<{ organizations: CompanyOrganization[] }>("/context");
      setOrganizations(context.organizations);
      const selected = chooseCompanyOrganization(context.organizations);
      if (!selected) throw new Error("No active company organization is linked to this account.");
      setOrganizationId(selected.id);
      setOrganizationRole(selected.role);
      if (section === "projects" || section === "reports") {
        const result = await companyGet<{ projects: CompanyProject[] }>("/projects");
        setProjects(result.projects);
      } else if (section === "team") {
        const result = await companyGet<{ members: CompanyMember[]; invitations: CompanyInvitation[] }>("/team");
        setMembers(result.members);
        setInvitations(result.invitations);
      } else if (section === "settings") {
        const result = await companyGet<OrganizationData>("/organization");
        setOrganization(result.organization);
        setForm({
          name: result.organization.name,
          description: result.organization.description ?? "",
          contact_email: result.organization.contact_email ?? "",
          contact_phone: result.organization.contact_phone ?? "",
          website: result.organization.website ?? "",
          energy_warning_threshold: result.organization.energy_warning_threshold,
          energy_failure_threshold: result.organization.energy_failure_threshold,
        });
      } else if (section === "ci") {
        const [result, projectResult] = await Promise.all([
          companyGet<{ integrations: CiIntegration[]; runs: CiRun[] }>("/ci"),
          companyGet<{ projects: CompanyProject[] }>("/projects"),
        ]);
        setCiIntegrations(result.integrations as CiIntegration[]);
        setCiRuns(result.runs as CiRun[]);
        setCiProjects(projectResult.projects);
        setCiForm((current) => ({
          ...current,
          project_id: projectResult.projects.some((project) => project.id === current.project_id)
            ? current.project_id
            : projectResult.projects[0]?.id || "",
        }));
      } else if (section === "analytics") {
        setAnalytics(await companyGet<AnalyticsData>("/analytics"));
      }
    } catch (caught) {
      setError(errText(caught));
    } finally {
      setLoading(false);
    }
  }, [section]);

  useEffect(() => { void load(); }, [load]);

  const filteredProjects = useMemo(() => {
    const needle = query.trim().toLowerCase();
    return needle ? projects.filter((project) => `${project.name} ${project.programming_language} ${project.description ?? ""}`.toLowerCase().includes(needle)) : projects;
  }, [projects, query]);

  async function createProject(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setSaving(true);
    setError(null);
    try {
      await companyPost("/projects", { ...projectForm, name: projectForm.name.trim(), description: projectForm.description.trim() || null });
      setProjectForm({ name: "", description: "", programming_language: "Python" });
      setNotice("Project created.");
      await load();
    } catch (caught) { setError(errText(caught)); }
    finally { setSaving(false); }
  }

  async function inviteMember(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setSaving(true);
    setError(null);
    setInvitationLink(null);
    try {
      const result = await companyPost<{ invitation_token: string }>("/invitations", inviteForm);
      const link = new URL("/join", window.location.origin);
      link.searchParams.set("token", result.invitation_token);
      setInvitationLink(link.toString());
      setInviteForm({ email: "", role: "developer" });
      setNotice("Invitation created. Email delivery is not configured; share this one-time link securely.");
      await load();
    } catch (caught) { setError(errText(caught)); }
    finally { setSaving(false); }
  }

  async function changeRole(member: CompanyMember, role: CompanyMember["role"]) {
    setError(null);
    try {
      await companyPatch(`/team/${encodeURIComponent(member.id)}/role`, { role });
      await load();
    } catch (caught) { setError(errText(caught)); }
  }

  async function removeMember(member: CompanyMember) {
    if (!window.confirm(`Remove ${member.full_name || member.email} from the company? Their project assignments will be removed.`)) return;
    setError(null);
    try { await companyDelete(`/team/${encodeURIComponent(member.id)}`); await load(); }
    catch (caught) { setError(errText(caught)); }
  }

  async function archiveProject(project: CompanyProject) {
    if (!window.confirm(`Archive "${project.name}"?`)) return;
    setError(null);
    try { await companyPost(`/projects/${encodeURIComponent(project.id)}/archive`); await load(); }
    catch (caught) { setError(errText(caught)); }
  }

  async function saveOrganization(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setSaving(true);
    setError(null);
    try {
      const result = await companyPatch<OrganizationData>("/organization", {
        name: form.name.trim(),
        description: form.description.trim() || null,
        contact_email: form.contact_email.trim() || null,
        contact_phone: form.contact_phone.trim() || null,
        website: form.website.trim() || null,
        energy_warning_threshold: Number(form.energy_warning_threshold),
        energy_failure_threshold: Number(form.energy_failure_threshold),
      });
      setOrganization(result.organization);
      setNotice("Organization settings saved.");
    } catch (caught) { setError(errText(caught)); }
    finally { setSaving(false); }
  }

  const [ciIntegrations, setCiIntegrations] = useState<CiIntegration[]>([]);
  const [ciRuns, setCiRuns] = useState<CiRun[]>([]);
  const [ciProjects, setCiProjects] = useState<CompanyProject[]>([]);
  const [ciForm, setCiForm] = useState({ project_id: "", repository_url: "", branch_name: "main", warning_threshold: 3, failure_threshold: 10, is_enabled: true });
  const [ciSecret, setCiSecret] = useState<string | null>(null);
  const [analytics, setAnalytics] = useState<AnalyticsData | null>(null);

  async function saveCi(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setSaving(true);
    setError(null);
    setCiSecret(null);
    try {
      const result = await companyPut<{ token?: string; token_note: string }>(`/projects/${encodeURIComponent(ciForm.project_id)}/ci`, {
        repository_url: ciForm.repository_url,
        branch_name: ciForm.branch_name,
        warning_threshold: Number(ciForm.warning_threshold),
        failure_threshold: Number(ciForm.failure_threshold),
        is_enabled: ciForm.is_enabled,
      });
      setCiSecret(result.token ?? null);
      setNotice(result.token_note);
      await load();
    } catch (caught) { setError(errText(caught)); }
    finally { setSaving(false); }
  }

  async function rotateToken(id: string) {
    if (!window.confirm("Rotate this CI token? The old token stops working immediately.")) return;
    setError(null);
    try {
      const result = await companyPost<{ token: string; token_note: string }>(`/ci/integrations/${encodeURIComponent(id)}/rotate-token`);
      setCiSecret(result.token);
      setNotice(result.token_note);
    } catch (caught) { setError(errText(caught)); }
  }

  async function revokeInvitation(invitation: CompanyInvitation) {
    if (!window.confirm(`Revoke the pending invitation for ${invitation.email}?`)) return;
    setError(null);
    try { await companyDelete(`/invitations/${encodeURIComponent(invitation.id)}`); await load(); }
    catch (caught) { setError(errText(caught)); }
  }

  async function acceptInvitation(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setError(null);
    setSaving(true);
    try {
      const result = await companyPost<{ organization_id: string; organization_name: string }>("/invitations/accept?token=" + encodeURIComponent(acceptToken.trim()));
      setCompanyOrganizationId(result.organization_id);
      setAcceptToken("");
      setNotice(`You joined ${result.organization_name}.`);
      await load();
    } catch (caught) { setError(errText(caught)); }
    finally { setSaving(false); }
  }

  async function report(path: string, name: string) {
    setError(null);
    try { await downloadCompanyReport(path, name); }
    catch (caught) { setError(errText(caught)); }
  }

  return (
    <>
      <PageHeader overline="Company workspace" title={TITLES[section].title} description={TITLES[section].description} actions={<><select aria-label="Select organization" className={`${inputClass} w-auto`} value={organizationId} onChange={(event) => { setCompanyOrganizationId(event.target.value); setOrganizationId(event.target.value); void load(); }}>{organizations.map((organization) => <option key={organization.id} value={organization.id}>{organization.name}</option>)}</select><button type="button" className={buttonGhost} onClick={() => void load()} disabled={loading}>{loading ? "Refreshing…" : "Refresh"}</button></>} />
      {error ? <div className="mb-4"><Alert tone="danger" title="Action failed">{error}</Alert></div> : null}
      {notice ? <div className="mb-4"><Alert tone="info" title="Done">{notice}</Alert></div> : null}
      {loading ? <div className="mb-4"><Spinner label="Loading company data…" /></div> : null}

      {section === "projects" ? (
        <>
          {canManageOrganization ? <Card className="mb-4">
            <form onSubmit={(event) => void createProject(event)}>
              <h2 className="mb-3 text-sm font-semibold text-ink">Create a company project</h2>
              <div className="grid gap-3 md:grid-cols-3">
                <Field label="Project name"><input className={inputClass} required maxLength={200} value={projectForm.name} onChange={(event) => setProjectForm({ ...projectForm, name: event.target.value })} /></Field>
                <Field label="Programming language"><input className={inputClass} required maxLength={50} value={projectForm.programming_language} onChange={(event) => setProjectForm({ ...projectForm, programming_language: event.target.value })} /></Field>
                <Field label="Description"><input className={inputClass} maxLength={5000} value={projectForm.description} onChange={(event) => setProjectForm({ ...projectForm, description: event.target.value })} /></Field>
              </div>
              <div className="mt-3 flex justify-end"><button className={buttonPrimary} disabled={saving || !projectForm.name.trim()}>{saving ? "Creating…" : "Create project"}</button></div>
            </form>
          </Card> : null}
          <div className="mb-3 flex items-center justify-between gap-3"><span className="text-xs text-muted">{projects.length} projects</span><input className={`${inputClass} max-w-sm`} type="search" placeholder="Search projects" value={query} onChange={(event) => setQuery(event.target.value)} /></div>
          {filteredProjects.length ? <div className="grid gap-3 lg:grid-cols-2">{filteredProjects.map((project) => (
            <Card key={project.id}>
              <div className="flex items-start justify-between gap-3"><div className="min-w-0"><Link className="font-semibold text-ink hover:text-accent" href={`/company/projects/${project.id}`}>{project.name}</Link><p className="mt-1 text-xs text-muted">{project.programming_language} · {project.status || "active"}</p></div><Badge tone={project.latest_analysis_status === "FAILED" ? "danger" : "muted"}>{project.latest_analysis_status ?? "NOT ANALYZED"}</Badge></div>
              <p className="mt-3 min-h-8 text-xs text-muted">{project.description || "No description provided."}</p>
              <div className="mt-3 flex gap-4 border-t border-line pt-3 text-xs text-muted"><span>{project.analysis_count} analyses</span><span>{project.finding_count} findings</span><span>{project.last_analysis ? new Date(project.last_analysis).toLocaleDateString() : "No analysis yet"}</span></div>
              <div className="mt-3 flex justify-end gap-2">{canManageOrganization ? <button className={buttonDanger} type="button" onClick={() => void archiveProject(project)}>Archive</button> : null}<Link className={buttonPrimary} href={`/company/projects/${project.id}`}>Open project</Link></div>
            </Card>
          ))}</div> : !loading ? <EmptyState title="No company projects" message="Create a project to upload source files, analyze code, and review team activity." /> : null}
        </>
      ) : null}

      {section === "team" ? (
        <>
          <Card className="mb-4">
            <form onSubmit={(event) => void acceptInvitation(event)} className="grid gap-3 md:grid-cols-[1fr_auto] md:items-end">
              <Field label="Accept an invitation"><input className={inputClass} minLength={32} maxLength={128} value={acceptToken} onChange={(event) => setAcceptToken(event.target.value)} placeholder="Paste an invitation token" /></Field>
              <button className={buttonGhost} disabled={saving || acceptToken.trim().length < 32}>Accept invitation</button>
            </form>
          </Card>
          {canManageOrganization ? <Card className="mb-4">
            <form onSubmit={(event) => void inviteMember(event)} className="grid gap-3 md:grid-cols-[1fr_180px_auto] md:items-end">
              <Field label="Invite by email"><input className={inputClass} type="email" required value={inviteForm.email} onChange={(event) => setInviteForm({ ...inviteForm, email: event.target.value })} placeholder="developer@example.com" /></Field>
              <Field label="Organization role"><select className={inputClass} value={inviteForm.role} onChange={(event) => setInviteForm({ ...inviteForm, role: event.target.value })}><option value="developer">Developer</option><option value="viewer">Viewer</option><option value="manager">Manager</option></select></Field>
              <button className={buttonPrimary} disabled={saving}>{saving ? "Inviting…" : "Create invitation"}</button>
            </form>
            {invitationLink ? <div className="mt-4"><Field label="One-time invitation link" hint="Email delivery is not configured. Share this link only with the intended recipient. It expires in seven days."><input className={inputClass} readOnly value={invitationLink} onFocus={(event) => event.target.select()} /></Field></div> : null}
          </Card> : null}
          <Card className="mb-4 overflow-x-auto">
            <h2 className="mb-3 text-sm font-semibold text-ink">Team members</h2>
            {members.length ? <table className="w-full min-w-[700px] text-left text-xs"><thead className="text-muted"><tr><th className="pb-2">Member</th><th className="pb-2">Role</th><th className="pb-2">Projects</th><th className="pb-2">Analyses</th><th className="pb-2">Last activity</th><th className="pb-2">Actions</th></tr></thead><tbody className="divide-y divide-line">{members.map((member) => <tr key={member.id}><td className="py-2.5"><span className="block font-medium text-ink">{member.full_name || member.email}</span><span className="text-muted">{member.email}</span></td><td className="py-2.5"><select aria-label={`Role for ${member.email}`} className={`${inputClass} max-w-36 py-1`} value={member.role} onChange={(event) => void changeRole(member, event.target.value as CompanyMember["role"])} disabled={!canManageOrganization || member.role === "owner" || (organizationRole === "manager" && member.role === "manager")}><option value="owner">Owner</option>{organizationRole === "owner" ? <option value="manager">Manager</option> : null}<option value="developer">Developer</option><option value="viewer">Viewer</option></select></td><td className="py-2.5">{member.assigned_projects}</td><td className="py-2.5">{member.analyses}</td><td className="py-2.5">{member.last_activity ? new Date(member.last_activity).toLocaleDateString() : "—"}</td><td className="py-2.5"><button type="button" className={buttonDanger} onClick={() => void removeMember(member)} disabled={!canManageOrganization || member.role === "owner" || (organizationRole === "manager" && member.role === "manager")}>Remove</button></td></tr>)}</tbody></table> : <EmptyState title="No team members" message="Invite developers and viewers to collaborate on company projects." />}
          </Card>
          <Card className="overflow-x-auto">
            <h2 className="mb-3 text-sm font-semibold text-ink">Invitations</h2>
            {invitations.length ? <table className="w-full min-w-[520px] text-left text-xs"><thead className="text-muted"><tr><th className="pb-2">Email</th><th className="pb-2">Role</th><th className="pb-2">Status</th><th className="pb-2">Expires</th><th /></tr></thead><tbody className="divide-y divide-line">{invitations.map((invite) => <tr key={invite.id}><td className="py-2.5 text-ink">{invite.email}</td><td className="py-2.5 capitalize">{invite.role}</td><td className="py-2.5"><Badge>{invite.status}</Badge></td><td className="py-2.5">{new Date(invite.expires_at).toLocaleDateString()}</td><td className="py-2.5 text-right">{invite.status === "pending" ? <button className={buttonDanger} type="button" onClick={() => void revokeInvitation(invite)}>Revoke</button> : null}</td></tr>)}</tbody></table> : <p className="text-xs text-muted">No invitations yet.</p>}
          </Card>
        </>
      ) : null}

      {section === "settings" ? (
        <Card>
          {organization ? <form onSubmit={(event) => void saveOrganization(event)} className="space-y-4">
            <div className="grid gap-3 md:grid-cols-2">
              <Field label="Company name"><input className={inputClass} required maxLength={200} readOnly={!canManageOrganization} value={form.name} onChange={(event) => setForm({ ...form, name: event.target.value })} /></Field>
              <Field label="Contact email"><input className={inputClass} type="email" readOnly={!canManageOrganization} value={form.contact_email} onChange={(event) => setForm({ ...form, contact_email: event.target.value })} /></Field>
              <Field label="Contact phone"><input className={inputClass} readOnly={!canManageOrganization} value={form.contact_phone} onChange={(event) => setForm({ ...form, contact_phone: event.target.value })} /></Field>
              <Field label="Website"><input className={inputClass} type="url" readOnly={!canManageOrganization} value={form.website} onChange={(event) => setForm({ ...form, website: event.target.value })} /></Field>
              <Field label="Energy warning threshold (%)"><input className={inputClass} type="number" min={0} max={100} readOnly={!canManageOrganization} value={form.energy_warning_threshold} onChange={(event) => setForm({ ...form, energy_warning_threshold: Number(event.target.value) })} /></Field>
              <Field label="Energy failure threshold (%)"><input className={inputClass} type="number" min={0} max={100} readOnly={!canManageOrganization} value={form.energy_failure_threshold} onChange={(event) => setForm({ ...form, energy_failure_threshold: Number(event.target.value) })} /></Field>
            </div>
            <Field label="Description"><textarea className={`${inputClass} min-h-28`} maxLength={5000} readOnly={!canManageOrganization} value={form.description} onChange={(event) => setForm({ ...form, description: event.target.value })} /></Field>
            <div className="flex items-center justify-between gap-3"><p className="text-xs text-muted">Created {organization.created_at ? new Date(organization.created_at).toLocaleDateString() : "—"} · {organization.role}</p>{canManageOrganization ? <button className={buttonPrimary} disabled={saving}>{saving ? "Saving…" : "Save settings"}</button> : null}</div>
          </form> : null}
        </Card>
      ) : null}

      {section === "reports" ? (
        <div className="grid gap-3 md:grid-cols-2">
          <Card><h2 className="font-semibold text-ink">Organization activity report</h2><p className="my-2 text-xs text-muted">Projects, analysis counts, findings, decisions, and successful measured energy and carbon data.</p><button className={buttonPrimary} type="button" onClick={() => void report("/reports/organization.csv", "oasis-company-report.csv")}>Download organization CSV</button></Card>
          <Card><h2 className="font-semibold text-ink">Optimization report</h2><p className="my-2 text-xs text-muted">Optimization decisions and verified benchmark comparisons.</p><button className={buttonPrimary} type="button" onClick={() => void report("/reports/optimizations.csv", "oasis-company-optimizations.csv")}>Download optimization CSV</button></Card>
          <Card className="md:col-span-2"><h2 className="mb-3 font-semibold text-ink">Project reports</h2>{projects.length ? <div className="divide-y divide-line">{projects.map((project) => <div key={project.id} className="flex items-center justify-between gap-3 py-2.5"><span className="truncate text-sm text-ink">{project.name}</span><button className={buttonGhost} type="button" onClick={() => void report(`/reports/project/${encodeURIComponent(project.id)}.csv`, `oasis-project-${project.id}.csv`)}>Download CSV</button></div>)}</div> : <p className="text-xs text-muted">No projects available.</p>}</Card>
        </div>
      ) : null}

      {section === "analytics" ? <CompanyAnalytics data={analytics} /> : null}
      {section === "ci" ? (
        <div className="space-y-4">
          {canManageOrganization ? <Card>
            <h2 className="mb-1 text-sm font-semibold text-ink">Configure repository reporting</h2>
            <p className="mb-4 text-xs text-muted">OASIS records CI findings and policy results only; it does not commit, merge, or deploy code.</p>
            <form onSubmit={(event) => void saveCi(event)} className="grid gap-3 md:grid-cols-2">
              <Field label="Project"><select className={inputClass} required value={ciForm.project_id} onChange={(event) => setCiForm({ ...ciForm, project_id: event.target.value })}>{ciProjects.map((project) => <option key={project.id} value={project.id}>{project.name}</option>)}</select></Field>
              <Field label="GitHub repository URL"><input className={inputClass} required type="url" placeholder="https://github.com/org/repository" value={ciForm.repository_url} onChange={(event) => setCiForm({ ...ciForm, repository_url: event.target.value })} /></Field>
              <Field label="Branch"><input className={inputClass} required value={ciForm.branch_name} onChange={(event) => setCiForm({ ...ciForm, branch_name: event.target.value })} /></Field>
              <div className="grid grid-cols-2 gap-3">
                <Field label="Warning threshold"><input className={inputClass} type="number" min={0} value={ciForm.warning_threshold} onChange={(event) => setCiForm({ ...ciForm, warning_threshold: Number(event.target.value) })} /></Field>
                <Field label="Failure threshold"><input className={inputClass} type="number" min={1} value={ciForm.failure_threshold} onChange={(event) => setCiForm({ ...ciForm, failure_threshold: Number(event.target.value) })} /></Field>
              </div>
              <label className="flex items-center gap-2 text-xs text-ink"><input type="checkbox" checked={ciForm.is_enabled} onChange={(event) => setCiForm({ ...ciForm, is_enabled: event.target.checked })} />Enable integration</label>
              <div className="md:col-span-2 flex justify-end"><button className={buttonPrimary} disabled={saving || !ciForm.project_id}>{saving ? "Saving…" : "Save CI integration"}</button></div>
            </form>
            {ciSecret ? <div className="mt-4"><Alert tone="warn" title="Copy the one-time token now"><input className={`${inputClass} mt-2`} readOnly value={ciSecret} onFocus={(event) => event.target.select()} /></Alert></div> : null}
          </Card> : <Card><p className="text-xs text-muted">Your organization role is read-only for CI integration settings.</p></Card>}
          <Card>
            <h2 className="mb-3 text-sm font-semibold text-ink">Configured integrations</h2>
            {ciIntegrations.length ? <div className="divide-y divide-line">{ciIntegrations.map((item) => <div key={item.id} className="flex flex-wrap items-center justify-between gap-3 py-3 text-xs"><div><p className="font-medium text-ink">{item.project_name}</p><p className="mt-1 text-muted">{item.repository_url} · {item.branch_name} · {item.is_enabled ? "Enabled" : "Disabled"}</p></div>{canManageOrganization ? <button type="button" className={buttonGhost} onClick={() => void rotateToken(item.id)}>Rotate token</button> : null}</div>)}</div> : <p className="text-xs text-muted">No CI integrations configured yet.</p>}
          </Card>
          <Card className="overflow-x-auto">
            <h2 className="mb-3 text-sm font-semibold text-ink">Pipeline history</h2>
            {ciRuns.length ? <table className="w-full min-w-[700px] text-left text-xs"><thead className="text-muted"><tr><th className="pb-2">Project</th><th className="pb-2">Pipeline</th><th className="pb-2">Status / policy</th><th className="pb-2">New / existing</th><th className="pb-2">Resolved / modified</th><th className="pb-2">Date</th></tr></thead><tbody className="divide-y divide-line">{ciRuns.map((run) => <tr key={run.id}><td className="py-2.5">{run.project_name}</td><td className="py-2.5">{run.pipeline_name || "—"}</td><td className="py-2.5">{run.status} / {run.policy_result}</td><td className="py-2.5">{run.new_findings} / {run.existing_findings}</td><td className="py-2.5">{run.resolved_findings} / {run.modified_findings}</td><td className="py-2.5">{run.created_at ? new Date(run.created_at).toLocaleString() : "—"}</td></tr>)}</tbody></table> : <p className="text-xs text-muted">No CI pipeline runs recorded.</p>}
          </Card>
        </div>
      ) : null}
    </>
  );
}

type CiIntegration = { id: string; project_id: string; project_name: string; repository_url: string; branch_name: string; is_enabled: boolean; warning_threshold: number; failure_threshold: number };
type CiRun = { id: string; project_name: string; pipeline_name: string; status: string; policy_result: string; new_findings: number; existing_findings: number; resolved_findings: number; modified_findings: number; created_at: string | null };
type AnalyticsData = {
  stats: Record<string, number | null>;
  charts: {
    project_energy: { project_id: string; project_name: string; energy_kwh: number; carbon_kg: number; runs: number }[];
    project_findings: { project_id: string; project_name: string; findings: number; high_findings: number }[];
    analysis_activity: { date: string; count: number }[];
    issue_severity: Record<string, number>;
    benchmark_comparisons: { project_name: string; original_execution_time_ms: number | null; optimized_execution_time_ms: number | null; energy_saved_kwh: number | null; carbon_reduced_kg: number | null }[];
  };
};

function CompanyAnalytics({ data }: { data: AnalyticsData | null }) {
  if (!data) return <EmptyState title="Analytics unavailable" message="No analytics response was returned." />;
  const metric = (name: string) => {
    const value = data.stats[name];
    return value == null ? "—" : new Intl.NumberFormat(undefined, { maximumFractionDigits: 5 }).format(value);
  };
  return (
    <>
      <div className="mb-4 grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
        <Metric label="Measured energy saved" value={`${metric("energy_saved_kwh")} kWh`} />
        <Metric label="Measured carbon reduced" value={`${metric("carbon_reduced_kg")} kg CO₂`} />
        <Metric label="Average execution time" value={`${metric("average_execution_time_ms")} ms`} />
        <Metric label="Average CPU utilization" value={`${metric("average_cpu_usage_percent")}%`} />
        <Metric label="Average memory usage" value={`${metric("average_memory_usage_mb")} MB`} />
        <Metric label="Benchmark records" value={metric("benchmarks")} />
      </div>
      <div className="grid gap-3 lg:grid-cols-2">
        <Card><h2 className="mb-3 text-sm font-semibold text-ink">Project energy totals</h2>{data.charts.project_energy.length ? data.charts.project_energy.map((project) => <p key={project.project_id} className="border-b border-line py-2 text-xs text-ink">{project.project_name} <span className="float-right text-muted">{project.energy_kwh.toFixed(6)} kWh · {project.carbon_kg.toFixed(6)} kg CO₂</span></p>) : <p className="text-xs text-muted">No stored successful measurements.</p>}</Card>
        <Card><h2 className="mb-3 text-sm font-semibold text-ink">Issue severity</h2>{Object.keys(data.charts.issue_severity).length ? Object.entries(data.charts.issue_severity).map(([severity, count]) => <p key={severity} className="border-b border-line py-2 text-xs capitalize text-ink">{severity}<span className="float-right text-muted">{count}</span></p>) : <p className="text-xs text-muted">No findings recorded.</p>}</Card>
        <Card className="lg:col-span-2"><h2 className="mb-3 text-sm font-semibold text-ink">Paired benchmark comparisons</h2>{data.charts.benchmark_comparisons.length ? <div className="overflow-x-auto"><table className="w-full min-w-[600px] text-left text-xs"><thead className="text-muted"><tr><th className="pb-2">Project</th><th className="pb-2">Original time</th><th className="pb-2">Optimized time</th><th className="pb-2">Energy saved</th><th className="pb-2">Carbon reduced</th></tr></thead><tbody className="divide-y divide-line">{data.charts.benchmark_comparisons.map((row, index) => <tr key={`${row.project_name}-${index}`}><td className="py-2.5">{row.project_name}</td><td className="py-2.5">{row.original_execution_time_ms ?? "—"} ms</td><td className="py-2.5">{row.optimized_execution_time_ms ?? "—"} ms</td><td className="py-2.5">{row.energy_saved_kwh == null ? "—" : `${row.energy_saved_kwh.toFixed(6)} kWh`}</td><td className="py-2.5">{row.carbon_reduced_kg == null ? "—" : `${row.carbon_reduced_kg.toFixed(6)} kg`}</td></tr>)}</tbody></table></div> : <EmptyState title="No paired benchmark records" message="Only successful original/candidate pairs are used for measured savings." />}</Card>
      </div>
    </>
  );
}

function Metric({ label, value }: { label: string; value: string }) {
  return <Card><p className="overline">{label}</p><p className="mt-2 text-xl font-semibold text-ink">{value}</p></Card>;
}
