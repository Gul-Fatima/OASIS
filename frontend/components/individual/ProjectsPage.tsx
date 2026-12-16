"use client";

import Link from "next/link";
import { useCallback, useEffect, useMemo, useState, type FormEvent } from "react";

import {
  Alert,
  Card,
  EmptyState,
  PageHeader,
  Spinner,
  buttonDanger,
  buttonGhost,
  buttonPrimary,
  inputClass,
} from "@/components/ui";
import {
  individualDelete,
  individualGet,
  individualPatch,
  individualPost,
  type ProjectSummary,
} from "@/lib/individualApi";

type ProjectForm = {
  name: string;
  description: string;
  programming_language: string;
};

const EMPTY_FORM: ProjectForm = {
  name: "",
  description: "",
  programming_language: "Python",
};

export function ProjectsPage() {
  const [projects, setProjects] = useState<ProjectSummary[]>([]);
  const [query, setQuery] = useState("");
  const [form, setForm] = useState<ProjectForm>(EMPTY_FORM);
  const [editingId, setEditingId] = useState<string | null>(null);
  const [editingForm, setEditingForm] = useState<ProjectForm>(EMPTY_FORM);
  const [showCreate, setShowCreate] = useState(false);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const result = await individualGet<{ projects: ProjectSummary[] }>("/api/user/projects");
      setProjects(result.projects);
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : String(caught));
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  const filtered = useMemo(() => {
    const needle = query.trim().toLowerCase();
    if (!needle) return projects;
    return projects.filter((project) =>
      `${project.name} ${project.description ?? ""} ${project.programming_language}`
        .toLowerCase()
        .includes(needle),
    );
  }, [projects, query]);

  async function createProject(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setSaving(true);
    setError(null);
    try {
      await individualPost("/api/user/projects", {
        ...form,
        name: form.name.trim(),
        description: form.description.trim() || null,
      });
      setForm(EMPTY_FORM);
      setShowCreate(false);
      await load();
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : String(caught));
    } finally {
      setSaving(false);
    }
  }

  function beginEdit(project: ProjectSummary) {
    setEditingId(project.id);
    setEditingForm({
      name: project.name,
      description: project.description ?? "",
      programming_language: project.programming_language,
    });
  }

  async function saveEdit(projectId: string) {
    setSaving(true);
    setError(null);
    try {
      await individualPatch(`/api/user/projects/${encodeURIComponent(projectId)}`, {
        ...editingForm,
        name: editingForm.name.trim(),
        description: editingForm.description.trim() || null,
        programming_language: editingForm.programming_language.trim(),
      });
      setEditingId(null);
      await load();
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : String(caught));
    } finally {
      setSaving(false);
    }
  }

  async function removeProject(project: ProjectSummary) {
    if (!window.confirm(`Permanently delete "${project.name}" and its stored analysis history?`)) return;
    setError(null);
    try {
      await individualDelete(`/api/user/projects/${encodeURIComponent(project.id)}`);
      setProjects((current) => current.filter((item) => item.id !== project.id));
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : String(caught));
    }
  }

  return (
    <>
      <PageHeader
        overline="Individual workspace"
        title="Projects"
        description="Create projects, keep source files together, and review their analysis history."
        actions={
          <>
            <button type="button" className={buttonGhost} onClick={() => void load()} disabled={loading}>
              Refresh
            </button>
            <button type="button" className={buttonPrimary} onClick={() => setShowCreate((value) => !value)}>
              {showCreate ? "Close form" : "New project"}
            </button>
          </>
        }
      />

      {error ? (
        <div className="mb-5">
          <Alert tone="danger" title="Project action failed">{error}</Alert>
        </div>
      ) : null}

      {showCreate ? (
        <Card className="mb-5">
          <form onSubmit={(event) => void createProject(event)}>
            <h2 className="mb-4 text-sm font-semibold text-ink">Create a project</h2>
            <div className="grid gap-3 md:grid-cols-3">
              <label className="text-xs text-muted">
                Project name
                <input className={`${inputClass} mt-1.5`} value={form.name} required maxLength={200}
                  onChange={(event) => setForm((value) => ({ ...value, name: event.target.value }))} />
              </label>
              <label className="text-xs text-muted">
                Programming language
                <input className={`${inputClass} mt-1.5`} value={form.programming_language} required maxLength={50}
                  onChange={(event) => setForm((value) => ({ ...value, programming_language: event.target.value }))} />
              </label>
              <label className="text-xs text-muted">
                Description
                <input className={`${inputClass} mt-1.5`} value={form.description} maxLength={5000}
                  onChange={(event) => setForm((value) => ({ ...value, description: event.target.value }))} />
              </label>
            </div>
            <div className="mt-4 flex justify-end">
              <button type="submit" className={buttonPrimary} disabled={saving || !form.name.trim()}>
                {saving ? "Creating…" : "Create project"}
              </button>
            </div>
          </form>
        </Card>
      ) : null}

      <div className="mb-4 flex flex-wrap items-center justify-between gap-3">
        <p className="text-xs text-muted">{projects.length} project{projects.length === 1 ? "" : "s"}</p>
        <input
          className={`${inputClass} max-w-sm`}
          type="search"
          placeholder="Search projects or languages"
          value={query}
          onChange={(event) => setQuery(event.target.value)}
          aria-label="Search projects"
        />
      </div>

      {loading ? (
        <div className="rounded-xl border border-line bg-surface px-5 py-8 text-center">
          <Spinner label="Loading your projects…" />
        </div>
      ) : null}
      {!loading && projects.length === 0 && !error ? (
        <EmptyState icon="▧" title="No projects yet" message="Create a project to upload source files and start recording analysis results." />
      ) : null}
      {!loading && projects.length > 0 && filtered.length === 0 ? (
        <EmptyState icon="⌕" title="No matching projects" message="Try a different search term." />
      ) : null}

      <div className="grid gap-3 lg:grid-cols-2">
        {filtered.map((project) => (
          <Card key={project.id}>
            {editingId === project.id ? (
              <div className="space-y-3">
                <label className="block text-xs text-muted">
                  Name
                  <input className={`${inputClass} mt-1.5`} value={editingForm.name}
                    onChange={(event) => setEditingForm((value) => ({ ...value, name: event.target.value }))} />
                </label>
                <label className="block text-xs text-muted">
                  Language
                  <input className={`${inputClass} mt-1.5`} value={editingForm.programming_language}
                    onChange={(event) => setEditingForm((value) => ({ ...value, programming_language: event.target.value }))} />
                </label>
                <label className="block text-xs text-muted">
                  Description
                  <textarea className={`${inputClass} mt-1.5 min-h-20`} value={editingForm.description}
                    onChange={(event) => setEditingForm((value) => ({ ...value, description: event.target.value }))} />
                </label>
                <div className="flex justify-end gap-2">
                  <button type="button" className={buttonGhost} onClick={() => setEditingId(null)}>Cancel</button>
                  <button type="button" className={buttonPrimary} disabled={saving || !editingForm.name.trim()}
                    onClick={() => void saveEdit(project.id)}>{saving ? "Saving…" : "Save changes"}</button>
                </div>
              </div>
            ) : (
              <>
                <div className="flex items-start justify-between gap-3">
                  <div className="min-w-0">
                    <Link href={`/projects/${encodeURIComponent(project.id)}`} className="text-base font-semibold text-ink hover:text-accent">
                      {project.name}
                    </Link>
                    <p className="mt-1 text-xs text-muted">{project.programming_language}</p>
                  </div>
                  <span className="rounded-full border border-line bg-surface-2 px-2.5 py-1 text-[10px] font-medium text-muted">
                    {project.latest_status ?? "NOT ANALYZED"}
                  </span>
                </div>
                <p className="mt-3 min-h-8 text-xs leading-relaxed text-muted">{project.description || "No description provided."}</p>
                <div className="mt-4 flex flex-wrap items-center gap-x-4 gap-y-2 border-t border-line pt-3 text-[11px] text-muted">
                  <span>{project.analysis_count ?? 0} analyses</span>
                  <span>{project.finding_count ?? 0} findings</span>
                  <span>{project.latest_analysis_at ? `Last analysis ${new Date(project.latest_analysis_at).toLocaleDateString()}` : "No analysis yet"}</span>
                </div>
                <div className="mt-4 flex justify-end gap-2">
                  <button type="button" className={buttonGhost} onClick={() => beginEdit(project)}>Edit</button>
                  <button type="button" className={buttonDanger} onClick={() => void removeProject(project)}>Delete</button>
                  <Link href={`/projects/${encodeURIComponent(project.id)}#source-analysis`} className={buttonPrimary}>Open scan</Link>
                </div>
              </>
            )}
          </Card>
        ))}
      </div>
    </>
  );
}
