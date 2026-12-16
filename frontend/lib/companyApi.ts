import { API_BASE } from "@/lib/api";
import { readSession } from "@/lib/auth";

export type CompanyProject = {
  id: string;
  name: string;
  description: string | null;
  programming_language: string;
  created_at: string | null;
  updated_at: string | null;
  analysis_count: number;
  finding_count: number;
  latest_analysis_status: string | null;
  last_analysis: string | null;
  status: string;
  archived_at: string | null;
};

export type CompanyOrganization = { id: string; name: string; role: string };

export type CompanyDashboardData = {
  organization: { id: string; name: string; role: string };
  stats: {
    members: number;
    developers: number;
    projects: number;
    analyses: number;
    findings: number;
    candidates: number;
    accepted: number;
    benchmarks: number;
    energy_saved_kwh: number | null;
    carbon_reduced_kg: number | null;
  };
  charts: {
    project_energy: { project_id: string; project_name: string; energy_kwh: number; carbon_kg: number; runs: number }[];
    project_findings: { project_id: string; project_name: string; findings: number; high_findings: number; medium_findings: number; low_findings: number }[];
    project_activity: { date: string; count: number }[];
    analysis_activity: { date: string; count: number }[];
    energy_savings: { date: string; energy_saved_kwh: number | null; carbon_reduced_kg: number | null }[];
    optimization_performance: { date: string; accepted: number; rejected: number }[];
    team_project_activity: { user_id: string; full_name: string; email: string; analyses: number; last_activity: string | null }[];
    issue_severity: Record<string, number>;
    benchmark_comparisons: {
      candidate_id: string | null;
      project_name: string;
      original_execution_time_ms: number | null;
      optimized_execution_time_ms: number | null;
      original_energy_kwh: number | null;
      optimized_energy_kwh: number | null;
      energy_saved_kwh: number | null;
      carbon_reduced_kg: number | null;
      created_at: string | null;
    }[];
  };
  recent_activity: { id: string; action: string; target_type: string; actor_name: string | null; created_at: string | null }[];
  savings_basis: string;
};

export type CompanyMember = {
  id: string;
  full_name: string;
  email: string;
  role: "owner" | "manager" | "developer" | "viewer";
  is_active: boolean;
  joined_at: string | null;
  assigned_projects: number;
  analyses: number;
  last_activity: string | null;
};

export type CompanyInvitation = {
  id: string;
  email: string;
  role: "manager" | "developer" | "viewer";
  status: string;
  expires_at: string;
  created_at: string;
};

export type CompanyFile = {
  id: string;
  file_name: string;
  file_type: string | null;
  file_size: number | null;
  file_hash: string | null;
  uploaded_at: string | null;
};

export type CompanyFinding = {
  id: string;
  title: string;
  description: string | null;
  severity: string | null;
  file_name: string | null;
  line_start: number | null;
  code_snippet: string | null;
  category_name: string | null;
  subcategory_name: string | null;
};

export type CompanyCandidate = {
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
  decision: string | null;
};

export type CompanyProjectDetail = {
  project: CompanyProject;
  role: string;
  files: CompanyFile[];
  analyses: { id: string; status: string; created_at: string | null; total_findings: number }[];
  findings: CompanyFinding[];
  candidates: CompanyCandidate[];
  benchmarks: {
    id: string;
    run_type: string;
    execution_time_ms: number | null;
    cpu_usage_percent: number | null;
    memory_usage_mb: number | null;
    energy_consumption_kwh: number | null;
    carbon_emissions_kg: number | null;
    status: string | null;
    created_at: string | null;
  }[];
};

async function request<T>(path: string, init: RequestInit = {}): Promise<T> {
  const session = readSession();
  if (!session?.token) throw new Error("Your session has expired. Sign in again.");
  const headers = new Headers(init.headers);
  headers.set("Authorization", `Bearer ${session.token}`);
  const organizationId = selectedCompanyOrganizationId();
  if (organizationId) headers.set("X-Organization-ID", organizationId);
  if (init.body && !(init.body instanceof Blob) && !(init.body instanceof FormData) && !headers.has("Content-Type")) {
    headers.set("Content-Type", "application/json");
  }
  let response: Response;
  try {
    response = await fetch(`${API_BASE}${path}`, { ...init, headers, cache: "no-store" });
  } catch (error) {
    throw new Error(`Could not reach the OASIS backend at ${API_BASE}. ${error instanceof Error ? error.message : String(error)}`);
  }
  if (response.status === 204) return undefined as T;
  if (!response.ok) {
    const body = await response.text();
    let detail = body || `${response.status} ${response.statusText}`;
    try {
      const payload = JSON.parse(body) as { detail?: unknown };
      if (typeof payload.detail === "string") detail = payload.detail;
      else if (payload.detail !== undefined) detail = JSON.stringify(payload.detail);
    } catch {
      detail = body.slice(0, 500) || detail;
    }
    throw new Error(detail);
  }
  return response.json() as Promise<T>;
}

export function companyGet<T>(path: string): Promise<T> {
  return request<T>(`/api/company${path}`);
}

const COMPANY_ORGANIZATION_KEY = "oasis-company-organization";

export function selectedCompanyOrganizationId(): string | null {
  if (typeof window === "undefined") return null;
  return window.localStorage.getItem(COMPANY_ORGANIZATION_KEY);
}

export function setCompanyOrganizationId(id: string): void {
  window.localStorage.setItem(COMPANY_ORGANIZATION_KEY, id);
}

export function chooseCompanyOrganization(organizations: CompanyOrganization[]): CompanyOrganization | null {
  if (!organizations.length) return null;
  const currentId = selectedCompanyOrganizationId();
  const selected = organizations.find((organization) => organization.id === currentId) ?? organizations[0];
  if (selected.id !== currentId) setCompanyOrganizationId(selected.id);
  return selected;
}

export function companyPost<T>(path: string, body: unknown = {}): Promise<T> {
  return request<T>(`/api/company${path}`, { method: "POST", body: JSON.stringify(body) });
}

export function companyPut<T>(path: string, body: unknown): Promise<T> {
  return request<T>(`/api/company${path}`, { method: "PUT", body: JSON.stringify(body) });
}

export function companyPatch<T>(path: string, body: unknown): Promise<T> {
  return request<T>(`/api/company${path}`, { method: "PATCH", body: JSON.stringify(body) });
}

export function companyDelete<T>(path: string): Promise<T> {
  return request<T>(`/api/company${path}`, { method: "DELETE" });
}

export function uploadCompanyFile(projectId: string, file: File): Promise<{ files: CompanyFile[]; count: number }> {
  return request(`/api/company/projects/${encodeURIComponent(projectId)}/files?filename=${encodeURIComponent(file.name)}`, {
    method: "POST",
    headers: { "Content-Type": file.type || "application/octet-stream" },
    body: file,
  });
}

export async function readCompanyFile(projectId: string, fileId: string): Promise<string> {
  const session = readSession();
  if (!session?.token) throw new Error("Your session has expired. Sign in again.");
  const response = await fetch(
    `${API_BASE}/api/company/projects/${encodeURIComponent(projectId)}/files/${encodeURIComponent(fileId)}/content`,
    { headers: { Authorization: `Bearer ${session.token}` }, cache: "no-store" },
  );
  if (!response.ok) {
    const body = await response.text();
    let detail = body || `Could not read source file (${response.status}).`;
    try {
      const payload = JSON.parse(body) as { detail?: unknown };
      if (typeof payload.detail === "string") detail = payload.detail;
    } catch {
      detail = body;
    }
    throw new Error(detail);
  }
  return response.text();
}

export async function downloadCompanyReport(path: string, filename: string): Promise<void> {
  const session = readSession();
  if (!session?.token) throw new Error("Your session has expired. Sign in again.");
  let response: Response;
  try {
    response = await fetch(`${API_BASE}/api/company${path}`, {
      headers: { Authorization: `Bearer ${session.token}`, Accept: "text/csv" },
      cache: "no-store",
    });
  } catch (error) {
    throw new Error(`Could not reach the OASIS backend at ${API_BASE}. ${error instanceof Error ? error.message : String(error)}`);
  }
  if (!response.ok) {
    const body = await response.text();
    let detail = body || `Could not download report (${response.status}).`;
    try {
      const payload = JSON.parse(body) as { detail?: unknown };
      if (typeof payload.detail === "string") detail = payload.detail;
    } catch {
      detail = body.slice(0, 500) || detail;
    }
    throw new Error(detail);
  }
  const url = URL.createObjectURL(await response.blob());
  const anchor = document.createElement("a");
  anchor.href = url;
  anchor.download = filename;
  document.body.appendChild(anchor);
  anchor.click();
  anchor.remove();
  window.setTimeout(() => URL.revokeObjectURL(url), 1000);
}
