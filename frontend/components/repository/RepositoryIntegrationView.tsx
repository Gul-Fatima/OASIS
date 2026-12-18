"use client";

import { useCallback, useEffect, useState } from "react";

import {
  Alert,
  Badge,
  Card,
  EmptyState,
  Field,
  Grid,
  MetricCard,
  PageHeader,
  SectionHeader,
  Spinner,
  buttonGhost,
  buttonPrimary,
  inputClass,
} from "@/components/ui";
import { apiGet, apiPost } from "@/lib/api";

type RepositoryRecord = {
  repository_id: string;
  repository_name: string;
  owner: string;
  full_name: string;
  url: string;
  default_branch: string;
  main_language: string;
  languages: Record<string, number>;
  framework: string;
  dependency_manager: string;
  testing_framework: string;
  existing_workflows: string[];
  source_directories: string[];
  relevant_config_files: string[];
  project_type: string;
  ci_installation_status: string;
  workflow_id?: string;
};

type WorkflowRecord = {
  workflow_id: string;
  repository_id: string;
  filename: string;
  yaml: string;
};

export function RepositoryIntegrationView() {
  const [repoUrl, setRepoUrl] = useState("");
  const [repositories, setRepositories] = useState<RepositoryRecord[]>([]);
  const [repository, setRepository] = useState<RepositoryRecord | null>(null);
  const [workflow, setWorkflow] = useState<WorkflowRecord | null>(null);
  const [busy, setBusy] = useState<"connect" | "generate" | "regenerate" | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [copied, setCopied] = useState(false);

  const loadRepositories = useCallback(async () => {
    try {
      const result = await apiGet<{ repositories: RepositoryRecord[] }>("/api/repositories");
      setRepositories(result.repositories ?? []);
    } catch {
      // The connection form remains usable if the list cannot be loaded.
    }
  }, []);

  useEffect(() => {
    void loadRepositories();
  }, [loadRepositories]);

  async function connectRepository() {
    if (!repoUrl.trim()) {
      setError("Enter a GitHub repository URL.");
      return;
    }
    setBusy("connect");
    setError(null);
    setRepository(null);
    setWorkflow(null);
    try {
      const result = await apiPost<RepositoryRecord>("/api/repositories/connect", {
        repo_url: repoUrl.trim(),
      });
      setRepository(result);
      await loadRepositories();
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : String(caught));
    } finally {
      setBusy(null);
    }
  }

  async function generateWorkflow(regenerate = false) {
    if (!repository) return;
    setBusy(regenerate ? "regenerate" : "generate");
    setError(null);
    try {
      const result = regenerate && workflow
        ? await apiPost<WorkflowRecord>(
            `/api/workflows/${workflow.workflow_id}/regenerate`,
            { configuration: "auto" },
          )
        : await apiPost<WorkflowRecord>("/api/workflows/generate", {
            repository_id: repository.repository_id,
            configuration: "auto",
          });
      setWorkflow(result);
      setCopied(false);
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : String(caught));
    } finally {
      setBusy(null);
    }
  }

  async function copyWorkflow() {
    if (!workflow) return;
    await navigator.clipboard.writeText(workflow.yaml);
    setCopied(true);
  }

  function downloadWorkflow() {
    if (!workflow) return;
    window.open(
      `${process.env.NEXT_PUBLIC_API_BASE_URL ?? "http://127.0.0.1:8000"}/api/workflows/${workflow.workflow_id}/download`,
      "_blank",
    );
  }

  return (
    <div className="space-y-6">
      <PageHeader
        overline="GitHub integration"
        title="Connect repository"
        description="Analyze a public GitHub repository and generate a repository-specific OASIS Actions workflow."
      />

      {error && <Alert tone="danger" title="Could not complete the request">{error}</Alert>}

      <Card>
        <SectionHeader
          title="Repository URL"
          description="OASIS uses GitHub's public API and never modifies the repository during analysis."
        />
        <div className="mt-4 flex flex-col gap-3 sm:flex-row">
          <div className="flex-1">
          <Field label="GitHub repository">
            <input
              className={inputClass}
              value={repoUrl}
              onChange={(event) => setRepoUrl(event.target.value)}
              onKeyDown={(event) => event.key === "Enter" && void connectRepository()}
              placeholder="https://github.com/owner/repository"
              disabled={busy === "connect"}
            />
          </Field>
          </div>
          <button
            type="button"
            className={`${buttonPrimary} mt-0 self-end sm:mt-[22px]`}
            onClick={() => void connectRepository()}
            disabled={busy !== null}
          >
            {busy === "connect" ? <Spinner /> : null}
            {busy === "connect" ? "Analyzing" : "Connect repository"}
          </button>
        </div>
      </Card>

      {repository ? (
        <>
          <Grid className="grid-cols-1 sm:grid-cols-2 xl:grid-cols-4">
            <MetricCard label="Language" value={repository.main_language} />
            <MetricCard label="Framework" value={repository.framework} />
            <MetricCard label="Dependency manager" value={repository.dependency_manager} />
            <MetricCard label="Testing" value={repository.testing_framework} />
          </Grid>

          <Card>
            <div className="flex flex-wrap items-start justify-between gap-4">
              <div>
                <p className="overline">Repository analysis</p>
                <h2 className="mt-1 text-lg font-semibold text-ink">{repository.full_name}</h2>
                <a
                  href={repository.url}
                  target="_blank"
                  rel="noreferrer"
                  className="mt-1 block text-sm text-accent hover:underline"
                >
                  {repository.url}
                </a>
              </div>
              <Badge tone={repository.ci_installation_status === "workflow detected" ? "accent" : "muted"}>
                {repository.ci_installation_status}
              </Badge>
            </div>
            <dl className="mt-5 grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
              {[
                ["Owner", repository.owner],
                ["Default branch", repository.default_branch],
                ["Project type", repository.project_type],
                ["Source directories", repository.source_directories.join(", ") || "Not detected"],
                ["Relevant config", repository.relevant_config_files.join(", ") || "Not detected"],
                ["Existing workflows", repository.existing_workflows.join(", ") || "None detected"],
              ].map(([label, value]) => (
                <div key={label}>
                  <dt className="text-[11px] uppercase tracking-wide text-muted">{label}</dt>
                  <dd className="mt-1 text-sm text-ink">{value}</dd>
                </div>
              ))}
            </dl>
            <div className="mt-5">
              <button
                type="button"
                className={buttonPrimary}
                onClick={() => void generateWorkflow(false)}
                disabled={busy !== null}
              >
                {busy === "generate" ? <Spinner /> : null}
                Generate CI/CD workflow
              </button>
            </div>
          </Card>
        </>
      ) : repositories.length > 0 ? (
        <Card>
          <SectionHeader title="Connected repositories" description="Previously analyzed GitHub repositories in this session." />
          <div className="mt-4 space-y-2">
            {repositories.map((item) => (
              <button
                type="button"
                key={item.repository_id}
                onClick={() => {
                  setRepository(item);
                  setRepoUrl(item.url);
                  setWorkflow(null);
                }}
                className="flex w-full items-center justify-between rounded-lg border border-line px-4 py-3 text-left transition hover:border-accent/50"
              >
                <span>
                  <span className="block text-sm font-medium text-ink">{item.full_name}</span>
                  <span className="block text-xs text-muted">{item.main_language} · {item.framework}</span>
                </span>
                <span className="text-xs text-accent">Open</span>
              </button>
            ))}
          </div>
        </Card>
      ) : null}

      {workflow ? (
        <Card>
          <div className="flex flex-wrap items-start justify-between gap-3">
            <div>
              <p className="overline">Generated CI/CD Workflow</p>
              <h2 className="mt-1 text-lg font-semibold text-ink">{workflow.filename}</h2>
              <p className="mt-1 text-sm text-muted">
                Customized for {repository?.main_language}, {repository?.framework}, and {repository?.testing_framework}.
              </p>
            </div>
            <div className="flex flex-wrap gap-2">
              <button type="button" className={buttonGhost} onClick={() => void generateWorkflow(true)} disabled={busy !== null}>
                {busy === "regenerate" ? "Regenerating..." : "Regenerate"}
              </button>
              <button type="button" className={buttonGhost} onClick={() => void copyWorkflow()}>
                {copied ? "Copied" : "Copy YAML"}
              </button>
              <button type="button" className={buttonPrimary} onClick={downloadWorkflow}>Download YAML</button>
            </div>
          </div>

          <div className="mt-5 grid gap-5 lg:grid-cols-[minmax(0,1fr)_280px]">
            <div>
              <SectionHeader title="YAML preview" description="This preview is identical to the downloadable file." />
              <pre className="mt-3 max-h-[520px] overflow-auto rounded-xl border border-line bg-[#0b1018] p-4 text-xs leading-6 text-[#d7e2f1]">
                <code>{workflow.yaml}</code>
              </pre>
            </div>
            <div className="space-y-4">
              <Card className="border-accent/20">
                <h3 className="text-sm font-semibold text-ink">Installation instructions</h3>
                <ol className="mt-3 list-decimal space-y-2 pl-5 text-xs leading-5 text-muted">
                  <li>Create <code>.github/workflows</code> in the repository.</li>
                  <li>Add this file as <code>oasis-ci.yml</code>.</li>
                  <li>Add <code>OASIS_API_URL</code> and <code>OASIS_API_TOKEN</code> under GitHub Secrets.</li>
                  <li>Commit and push the workflow file.</li>
                  <li>Verify the first run in GitHub Actions and in the OASIS dashboard.</li>
                </ol>
              </Card>
              <Card>
                <h3 className="text-sm font-semibold text-ink">Required secrets</h3>
                <div className="mt-3 space-y-3 text-xs">
                  <div><code className="text-accent">OASIS_API_URL</code><p className="mt-1 text-muted">Public or private HTTPS base URL of this OASIS backend.</p></div>
                  <div><code className="text-accent">OASIS_API_TOKEN</code><p className="mt-1 text-muted">Workflow authentication token. Never add it to the YAML.</p></div>
                </div>
              </Card>
            </div>
          </div>
        </Card>
      ) : repository ? (
        <EmptyState
          title="Workflow not generated"
          message="Generate the Actions workflow after reviewing the repository analysis."
        />
      ) : null}
    </div>
  );
}
