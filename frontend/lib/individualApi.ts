import { API_BASE } from "@/lib/api";
import { readSession } from "@/lib/auth";

export type ProjectSummary = {
  id: string;
  name: string;
  description: string | null;
  programming_language: string;
  created_at: string | null;
  updated_at: string | null;
  analysis_count?: number;
  finding_count?: number;
  latest_status?: string | null;
  latest_analysis_at?: string | null;
};

export type DashboardData = {
  stats: {
    projects: number;
    analyses: number;
    findings: number;
    candidates: number;
    accepted_optimizations: number;
    benchmark_runs: number;
    energy_saved_kwh: number | null;
    carbon_reduced_kg: number | null;
  };
  analysis_activity: { date: string; count: number }[];
  optimization_history: { date: string; accepted?: number; rejected?: number }[];
  severity_distribution: Record<string, number>;
  energy_history: { date: string; energy_kwh: number | null; carbon_kg: number | null }[];
  benchmark_comparisons: {
    candidate_id: string;
    original_execution_time_ms: number | null;
    optimized_execution_time_ms: number | null;
    original_energy_kwh: number | null;
    optimized_energy_kwh: number | null;
    energy_saved_kwh: number | null;
    carbon_reduced_kg: number | null;
    created_at: string | null;
  }[];
};

export type ProjectFile = {
  id: string;
  file_name: string;
  file_type: string | null;
  file_size: number | null;
  file_hash: string | null;
  uploaded_at: string | null;
};

export type AnalysisRun = {
  id: string;
  status: string;
  started_at: string | null;
  completed_at: string | null;
  total_files: number;
  total_findings: number;
  summary: Record<string, unknown> | null;
  created_at: string | null;
};

export type ProjectFinding = {
  id: string;
  analysis_id: string;
  file_id: string | null;
  file_name: string | null;
  title: string;
  description: string | null;
  severity: string | null;
  line_start: number | null;
  line_end: number | null;
  code_snippet: string | null;
  fingerprint: string | null;
  category_name: string | null;
  subcategory_name: string | null;
  created_at: string | null;
};

export type OptimizationCandidate = {
  id: string;
  finding_id: string;
  original_code: string | null;
  optimized_code: string;
  ranking_score: number | null;
  verification_status: string | null;
  execution_status: string | null;
  strategy: string | null;
  explanation: string | null;
  predicted_impact: string | null;
  finding_title: string | null;
  file_name: string | null;
  decision: string | null;
  feedback: string | null;
  created_at: string | null;
};

export type BenchmarkRun = {
  id: string;
  candidate_id: string | null;
  run_type: string;
  execution_time_ms: number | null;
  cpu_usage_percent: number | null;
  memory_usage_mb: number | null;
  energy_consumption_kwh: number | null;
  carbon_emissions_kg: number | null;
  status: string | null;
  started_at: string | null;
  completed_at: string | null;
  created_at: string | null;
};

export type ProjectDetail = {
  project: ProjectSummary;
  files: ProjectFile[];
  analyses: AnalysisRun[];
  findings: ProjectFinding[];
  candidates: OptimizationCandidate[];
  benchmarks: BenchmarkRun[];
};

async function request<T>(path: string, init: RequestInit = {}): Promise<T> {
  const session = readSession();
  if (!session?.token) throw new Error("Your session has expired. Sign in again.");

  const headers = new Headers(init.headers);
  headers.set("Authorization", `Bearer ${session.token}`);
  if (init.body && !(init.body instanceof Blob) && !headers.has("Content-Type")) {
    headers.set("Content-Type", "application/json");
  }

  let response: Response;
  try {
    response = await fetch(`${API_BASE}${path}`, {
      ...init,
      headers,
      cache: "no-store",
    });
  } catch (error) {
    throw new Error(
      `Could not reach the OASIS backend at ${API_BASE}. ${
        error instanceof Error ? error.message : String(error)
      }`,
    );
  }

  if (response.status === 204) return undefined as T;
  if (!response.ok) {
    const text = await response.text();
    let detail = text || `${response.status} ${response.statusText}`;
    try {
      const payload = JSON.parse(text) as { detail?: unknown };
      if (typeof payload.detail === "string") detail = payload.detail;
      else if (payload.detail !== undefined) detail = JSON.stringify(payload.detail);
    } catch {
      detail = text.slice(0, 500) || detail;
    }
    throw new Error(detail);
  }
  return (await response.json()) as T;
}

export function individualGet<T>(path: string): Promise<T> {
  return request<T>(path);
}

export function individualPost<T>(path: string, body: unknown = {}): Promise<T> {
  return request<T>(path, { method: "POST", body: JSON.stringify(body) });
}

export function individualPatch<T>(path: string, body: unknown): Promise<T> {
  return request<T>(path, { method: "PATCH", body: JSON.stringify(body) });
}

export function individualDelete<T>(path: string): Promise<T> {
  return request<T>(path, { method: "DELETE" });
}

export function uploadProjectFile(projectId: string, file: File): Promise<{ files: ProjectFile[]; count: number }> {
  return request(`/api/user/projects/${encodeURIComponent(projectId)}/files?filename=${encodeURIComponent(file.name)}`, {
    method: "POST",
    headers: { "Content-Type": file.type || "application/octet-stream" },
    body: file,
  });
}

export async function readProjectFile(projectId: string, fileId: string): Promise<string> {
  const session = readSession();
  if (!session?.token) throw new Error("Your session has expired. Sign in again.");
  const response = await fetch(
    `${API_BASE}/api/user/projects/${encodeURIComponent(projectId)}/files/${encodeURIComponent(fileId)}/content`,
    { headers: { Authorization: `Bearer ${session.token}` }, cache: "no-store" },
  );
  if (!response.ok) {
    const body = await response.text();
    let detail = body;
    try {
      const payload = JSON.parse(body) as { detail?: unknown };
      if (typeof payload.detail === "string") detail = payload.detail;
    } catch {
      detail = body;
    }
    throw new Error(detail || `Could not open file (${response.status}).`);
  }
  return response.text();
}

export async function downloadProjectReport(projectId: string): Promise<void> {
  const session = readSession();
  if (!session?.token) throw new Error("Your session has expired. Sign in again.");
  const response = await fetch(
    `${API_BASE}/api/user/projects/${encodeURIComponent(projectId)}/report.csv`,
    { headers: { Authorization: `Bearer ${session.token}` }, cache: "no-store" },
  );
  if (!response.ok) {
    const text = await response.text();
    throw new Error(text || `Could not download report (${response.status}).`);
  }
  const url = URL.createObjectURL(await response.blob());
  const anchor = document.createElement("a");
  anchor.href = url;
  anchor.download = `oasis-project-${projectId}.csv`;
  document.body.appendChild(anchor);
  anchor.click();
  anchor.remove();
  window.setTimeout(() => URL.revokeObjectURL(url), 1000);
}
