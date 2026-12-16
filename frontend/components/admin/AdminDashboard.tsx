"use client";

import { Fragment, type FormEvent, useEffect, useState } from "react";

import {
  Alert,
  Badge,
  buttonDanger,
  buttonGhost,
  buttonPrimary,
  Card,
  EmptyState,
  Field,
  Grid,
  inputClass,
  MetricCard,
  PageHeader,
  Spinner,
} from "@/components/ui";
import {
  adminDelete,
  adminDownload,
  adminGet,
  adminPatch,
  adminPost,
} from "@/lib/adminApi";
import { clearSession } from "@/lib/auth";

type Section =
  | "overview"
  | "users"
  | "companies"
  | "projects"
  | "monitoring"
  | "audit"
  | "reports"
  | "settings";

type SeriesPoint = { month: string; label: string; value: number };
type NamedValue = { name: string; value: number };
type Overview = {
  metrics: {
    users: number;
    individual_users: number;
    company_accounts: number;
    companies: number;
    projects: number;
    analyses: number;
    detected_issues: number;
    optimization_candidates: number;
    accepted_optimizations: number;
    benchmark_runs: number;
    energy_kwh: number;
    carbon_kg: number;
  };
  charts: {
    user_registrations: SeriesPoint[];
    project_activity: SeriesPoint[];
    analysis_activity: SeriesPoint[];
    user_types: NamedValue[];
    issue_severity: NamedValue[];
    energy_carbon: { month: string; energy_kwh: number; carbon_kg: number }[];
  };
};

type UserRow = {
  id: string;
  full_name: string;
  email: string;
  account_type: "individual" | "company" | "admin";
  company_name: string | null;
  created_at: string | null;
  is_active: boolean;
  projects: number;
  analyses: number;
};

type CompanyRow = {
  company_key: string;
  company_name: string;
  member_count: number;
  is_active: boolean;
  registered_at: string | null;
  company_accounts: number;
  project_count: number;
  analysis_count: number;
  last_activity: string | null;
};

type ProjectRow = {
  id: string;
  name: string;
  programming_language: string | null;
  created_at: string | null;
  updated_at: string | null;
  owner_name: string;
  owner_email: string;
  owner_account_type: string;
  company_name: string | null;
  analysis_runs: number;
  failed_analyses: number;
  last_activity: string | null;
  status: string;
};

type CategoryRow = {
  id: number;
  name: string;
  description: string | null;
  is_active: boolean;
  subcategory_count: number;
  finding_count: number;
};

type SubcategoryRow = {
  id: number;
  category_id: number;
  name: string;
  description: string | null;
  is_active: boolean;
  category_name: string;
  finding_count: number;
  strategy_count: number;
};

type Mapping = {
  subcategory_id: number;
  subcategory_name: string;
  category_id: number;
  category_name: string;
  relevance_score: number;
};

type StrategyRow = {
  id: string;
  name: string;
  description: string | null;
  original_example: string | null;
  optimized_example: string | null;
  expected_benefit: string | null;
  research_references: string | null;
  created_at: string | null;
  is_active: boolean;
  primary_subcategory_id: number;
  primary_subcategory_name: string;
  primary_category_id: number;
  primary_category_name: string;
  mappings: Mapping[];
};

type Monitoring = {
  metrics: {
    total_analysis_runs: number;
    successful_analysis_runs: number;
    failed_analysis_runs: number;
    llm_generation_failures: number;
    benchmark_failures: number;
    ci_pipeline_failures: number;
  };
  health: { database: string; llm_configured: boolean };
  recent_errors: {
    event_type: string;
    target_id: string;
    target_name: string;
    status: string;
    occurred_at: string | null;
  }[];
  recent_activity: {
    event_type: string;
    target_name: string;
    status: string;
    occurred_at: string | null;
  }[];
};

type AuditEntry = {
  id: string;
  admin_name: string;
  admin_email: string;
  action: string;
  target_type: string;
  target_id: string | null;
  details: Record<string, unknown>;
  created_at: string;
};

type AdminSettings = {
  administrator: { full_name: string; email: string };
  security: {
    auth_secret_configured: boolean;
    bootstrap_admin_registration_open: boolean;
    bootstrap_code_configured: boolean;
    database_access: string;
    rls_enabled: boolean;
  };
};

const SECTIONS: { id: Section; label: string; group: string }[] = [
  { id: "overview", label: "Platform overview", group: "Platform" },
  { id: "users", label: "Users", group: "Management" },
  { id: "companies", label: "Companies", group: "Management" },
  { id: "projects", label: "Projects", group: "Management" },
  { id: "monitoring", label: "System monitoring", group: "Operations" },
  { id: "audit", label: "Audit logs", group: "Operations" },
  { id: "reports", label: "Reports", group: "Operations" },
  { id: "settings", label: "Admin settings", group: "Operations" },
];

const REPORTS = [
  ["platform-usage", "Platform usage"],
  ["user-statistics", "User statistics"],
  ["company-activity", "Company activity"],
  ["project-analysis", "Project analysis"],
  ["optimization-statistics", "Optimization statistics"],
  ["energy-carbon", "Energy and carbon"],
] as const;

function formatDate(value: string | null | undefined): string {
  if (!value) return "—";
  const date = new Date(value);
  return Number.isNaN(date.getTime())
    ? value
    : date.toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" });
}

function ChartCard({
  title,
  points,
  empty = "No recorded data yet.",
}: {
  title: string;
  points: { label: string; value: number }[];
  empty?: string;
}) {
  const maximum = Math.max(1, ...points.map((point) => point.value));
  return (
    <Card>
      <h3 className="mb-4 text-sm font-semibold text-ink">{title}</h3>
      {points.length ? (
        <div className="space-y-3">
          {points.map((point, index) => (
            <div key={`${point.label}-${index}`} className="grid grid-cols-[76px_1fr_42px] items-center gap-3 text-xs">
              <span className="truncate text-muted">{point.label}</span>
              <div className="h-2 overflow-hidden rounded-full bg-surface-3">
                <div
                  className="h-full rounded-full bg-accent transition-[width]"
                  style={{ width: `${Math.max(point.value > 0 ? 2 : 0, (point.value / maximum) * 100)}%` }}
                />
              </div>
              <span className="text-right font-mono text-ink">{point.value.toLocaleString()}</span>
            </div>
          ))}
        </div>
      ) : (
        <p className="text-xs text-muted">{empty}</p>
      )}
    </Card>
  );
}

function EnergyCarbonChart({
  points,
}: {
  points: { month: string; energy_kwh: number; carbon_kg: number }[];
}) {
  const maxEnergy = Math.max(1, ...points.map((point) => point.energy_kwh));
  const maxCarbon = Math.max(1, ...points.map((point) => point.carbon_kg));
  return (
    <Card>
      <div className="mb-4 flex flex-wrap items-center justify-between gap-2">
        <h3 className="text-sm font-semibold text-ink">Measured energy and carbon · monthly</h3>
        <div className="flex gap-3 text-[10px] text-muted">
          <span><span className="mr-1 inline-block h-2 w-2 rounded-full bg-accent" />kWh</span>
          <span><span className="mr-1 inline-block h-2 w-2 rounded-full bg-info" />kg CO₂e</span>
        </div>
      </div>
      {points.length && points.some((point) => point.energy_kwh !== 0 || point.carbon_kg !== 0) ? (
        <div className="space-y-3">
          {points.map((point) => (
            <div key={point.month} className="grid grid-cols-[68px_1fr] items-center gap-3 text-xs">
              <span className="font-mono text-muted">{point.month}</span>
              <div className="space-y-1">
                <div className="flex items-center gap-2">
                  <div className="h-1.5 flex-1 overflow-hidden rounded-full bg-surface-3">
                    <div className="h-full rounded-full bg-accent" style={{ width: `${Math.max(point.energy_kwh > 0 ? 2 : 0, point.energy_kwh / maxEnergy * 100)}%` }} />
                  </div>
                  <span className="w-28 text-right font-mono text-[10px] text-muted">{point.energy_kwh.toFixed(8)} kWh</span>
                </div>
                <div className="flex items-center gap-2">
                  <div className="h-1.5 flex-1 overflow-hidden rounded-full bg-surface-3">
                    <div className="h-full rounded-full bg-info" style={{ width: `${Math.max(point.carbon_kg > 0 ? 2 : 0, point.carbon_kg / maxCarbon * 100)}%` }} />
                  </div>
                  <span className="w-28 text-right font-mono text-[10px] text-muted">{point.carbon_kg.toFixed(8)} kg</span>
                </div>
              </div>
            </div>
          ))}
        </div>
      ) : (
        <p className="text-xs text-muted">No successful benchmark measurements recorded yet.</p>
      )}
      <p className="mt-3 text-[10px] text-muted">Each series is scaled independently; use the printed values for the actual units.</p>
    </Card>
  );
}

function SearchBox({
  value,
  onChange,
  placeholder = "Search…",
}: {
  value: string;
  onChange: (value: string) => void;
  placeholder?: string;
}) {
  return (
    <input
      className={`${inputClass} max-w-sm`}
      value={value}
      onChange={(event) => onChange(event.target.value)}
      placeholder={placeholder}
      aria-label={placeholder}
    />
  );
}

function StatusBadge({ active }: { active: boolean }) {
  return <Badge tone={active ? "accent" : "danger"}>{active ? "Active" : "Suspended"}</Badge>;
}

export function AdminDashboard() {
  const [section, setSection] = useState<Section>("overview");
  const [search, setSearch] = useState("");
  const [accountFilter, setAccountFilter] = useState("");
  const [userStatusFilter, setUserStatusFilter] = useState("");
  const [ownerFilter, setOwnerFilter] = useState("");
  const [companyFilter, setCompanyFilter] = useState("");
  const [projectStatusFilter, setProjectStatusFilter] = useState("");
  const [activeFilter, setActiveFilter] = useState("");
  const [refreshToken, setRefreshToken] = useState(0);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [operationBusy, setOperationBusy] = useState(false);

  const [overview, setOverview] = useState<Overview | null>(null);
  const [users, setUsers] = useState<UserRow[]>([]);
  const [companies, setCompanies] = useState<CompanyRow[]>([]);
  const [projects, setProjects] = useState<ProjectRow[]>([]);
  const [categories, setCategories] = useState<CategoryRow[]>([]);
  const [subcategories, setSubcategories] = useState<SubcategoryRow[]>([]);
  const [strategies, setStrategies] = useState<StrategyRow[]>([]);
  const [monitoring, setMonitoring] = useState<Monitoring | null>(null);
  const [auditEntries, setAuditEntries] = useState<AuditEntry[]>([]);
  const [settings, setSettings] = useState<AdminSettings | null>(null);
  const [total, setTotal] = useState(0);
  const [roleChanges, setRoleChanges] = useState<Record<string, string>>({});
  const [companyChanges, setCompanyChanges] = useState<Record<string, string>>({});

  useEffect(() => {
    let active = true;
    setLoading(true);
    setError(null);
    setNotice(null);

    async function load() {
      try {
        if (section === "overview") {
          setOverview(await adminGet<Overview>("/api/admin/overview"));
        } else if (section === "users") {
          const params = new URLSearchParams({ q: search, limit: "100" });
          if (accountFilter) params.set("account_type", accountFilter);
          if (userStatusFilter) params.set("is_active", userStatusFilter);
          const data = await adminGet<{ users: UserRow[]; total: number }>(`/api/admin/users?${params}`);
          if (active) {
            setUsers(data.users);
            setTotal(data.total);
          }
        } else if (section === "companies") {
          const params = new URLSearchParams({ q: search, limit: "100" });
          const data = await adminGet<{ companies: CompanyRow[]; total: number }>(`/api/admin/companies?${params}`);
          if (active) {
            setCompanies(data.companies);
            setTotal(data.total);
          }
        } else if (section === "projects") {
          const params = new URLSearchParams({ q: search, limit: "100" });
          if (ownerFilter) params.set("owner_type", ownerFilter);
          if (projectStatusFilter) params.set("status", projectStatusFilter);
          if (companyFilter) params.set("company", companyFilter);
          const [data, companyData] = await Promise.all([
            adminGet<{ projects: ProjectRow[]; total: number }>(`/api/admin/projects?${params}`),
            adminGet<{ companies: CompanyRow[] }>("/api/admin/companies?limit=200"),
          ]);
          if (active) {
            setProjects(data.projects);
            setTotal(data.total);
            setCompanies(companyData.companies);
          }
        } else if (section === "monitoring") {
          setMonitoring(await adminGet<Monitoring>("/api/admin/monitoring"));
        } else if (section === "audit") {
          const params = new URLSearchParams({ q: search, limit: "100" });
          const data = await adminGet<{ entries: AuditEntry[]; total: number }>(`/api/admin/audit?${params}`);
          if (active) {
            setAuditEntries(data.entries);
            setTotal(data.total);
          }
        } else if (section === "settings") {
          setSettings(await adminGet<AdminSettings>("/api/admin/settings"));
        }
      } catch (cause) {
        if (active) setError(cause instanceof Error ? cause.message : "Could not load administration data.");
      } finally {
        if (active) setLoading(false);
      }
    }

    void load();
    return () => {
      active = false;
    };
  }, [
    section,
    search,
    accountFilter,
    userStatusFilter,
    ownerFilter,
    companyFilter,
    projectStatusFilter,
    activeFilter,
    refreshToken,
    subcategories.length,
  ]);

  function refresh() {
    setRefreshToken((value) => value + 1);
  }

  async function perform(action: () => Promise<unknown>, successMessage?: string): Promise<boolean> {
    setOperationBusy(true);
    setError(null);
    setNotice(null);
    try {
      await action();
      if (successMessage) setNotice(successMessage);
      refresh();
      return true;
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "The requested action failed.");
      return false;
    } finally {
      setOperationBusy(false);
    }
  }

  const current = SECTIONS.find((item) => item.id === section) ?? SECTIONS[0];
  const groups = [...new Set(SECTIONS.map((item) => item.group))];
  const needsSearch = ["users", "companies", "projects", "audit"].includes(section);

  return (
    <div className="flex min-h-[calc(100vh-3rem)] flex-col gap-5 lg:flex-row">
      <aside className="w-full shrink-0 rounded-xl border border-line bg-surface p-3 lg:w-60">
        <div className="mb-4 rounded-lg bg-accent-soft/50 px-3 py-3">
          <p className="overline">OASIS platform</p>
          <h1 className="mt-1 text-base font-semibold text-ink">Administration</h1>
          <p className="mt-1 text-xs text-muted">Platform-wide controls and insights</p>
        </div>
        <nav className="space-y-4" aria-label="Administration">
          {groups.map((group) => (
            <div key={group}>
              <p className="overline mb-1 px-2">{group}</p>
              <div className="space-y-0.5">
                {SECTIONS.filter((item) => item.group === group).map((item) => (
                  <button
                    key={item.id}
                    type="button"
                    onClick={() => {
                      setSection(item.id);
                      setSearch("");
                    }}
                    aria-current={section === item.id ? "page" : undefined}
                    className={`w-full rounded-lg px-2.5 py-2 text-left text-sm transition ${
                      section === item.id
                        ? "bg-accent-soft/70 font-semibold text-ink"
                        : "text-muted hover:bg-surface-2 hover:text-ink"
                    }`}
                  >
                    {item.label}
                  </button>
                ))}
              </div>
            </div>
          ))}
        </nav>
        <button
          type="button"
          className="mt-5 w-full rounded-lg border border-line px-3 py-2 text-xs text-muted hover:text-ink"
          onClick={() => {
            clearSession();
            window.location.assign("/signin");
          }}
        >
          Sign out
        </button>
      </aside>

      <section className="min-w-0 flex-1">
        <PageHeader
          overline={current.group}
          title={current.label}
          description="Platform-level administration. Project source code is not exposed in these views."
          actions={
            <button type="button" className={buttonGhost} onClick={refresh} disabled={loading || operationBusy}>
              Refresh data
            </button>
          }
        />
        {error ? (
          <div className="mb-4">
            <Alert tone="danger" title="Request failed">{error}</Alert>
          </div>
        ) : null}
        {notice ? (
          <div className="mb-4">
            <Alert tone="accent">{notice}</Alert>
          </div>
        ) : null}
        {loading ? (
          <div className="mb-4"><Spinner label="Loading live platform data…" /></div>
        ) : null}

        {section === "overview" && overview ? <OverviewView data={overview} /> : null}

        {section === "users" ? (
          <UsersView
            users={users}
            total={total}
            search={search}
            onSearch={setSearch}
            accountFilter={accountFilter}
            onAccountFilter={setAccountFilter}
            statusFilter={userStatusFilter}
            onStatusFilter={setUserStatusFilter}
            roleChanges={roleChanges}
            onRoleChange={(id, value) => setRoleChanges((state) => ({ ...state, [id]: value }))}
            companyChanges={companyChanges}
            onCompanyChange={(id, value) => setCompanyChanges((state) => ({ ...state, [id]: value }))}
            busy={operationBusy}
            perform={perform}
          />
        ) : null}

        {section === "companies" ? (
          <CompaniesView
            companies={companies}
            total={total}
            search={search}
            onSearch={setSearch}
            busy={operationBusy}
            perform={perform}
          />
        ) : null}

        {section === "projects" ? (
          <ProjectsView
            projects={projects}
            total={total}
            search={search}
            onSearch={setSearch}
            ownerFilter={ownerFilter}
            onOwnerFilter={setOwnerFilter}
            companyFilter={companyFilter}
            onCompanyFilter={setCompanyFilter}
            companies={companies}
            statusFilter={projectStatusFilter}
            onStatusFilter={setProjectStatusFilter}
          />
        ) : null}

        {section === "monitoring" && monitoring ? <MonitoringView data={monitoring} /> : null}

        {section === "audit" ? (
          <AuditView entries={auditEntries} total={total} search={search} onSearch={setSearch} />
        ) : null}

        {section === "reports" ? <ReportsView busy={operationBusy} perform={perform} /> : null}

        {section === "settings" && settings ? <SettingsView data={settings} /> : null}

        {needsSearch ? (
          <p className="mt-4 text-[11px] text-muted">
            Showing up to 100 matching records from live database tables. {total ? `${total.toLocaleString()} total.` : ""}
          </p>
        ) : null}
      </section>
    </div>
  );
}

function OverviewView({ data }: { data: Overview }) {
  const { metrics, charts } = data;
  const values = [
    ["Registered users", metrics.users],
    ["Individual users", metrics.individual_users],
    ["Companies", metrics.companies],
    ["Projects", metrics.projects],
    ["Code analyses", metrics.analyses],
    ["Detected issues", metrics.detected_issues],
    ["Optimization candidates", metrics.optimization_candidates],
    ["Accepted optimizations", metrics.accepted_optimizations],
    ["Benchmark runs", metrics.benchmark_runs],
  ] as const;
  return (
    <div className="space-y-5">
      <Grid columns={3}>
        {values.map(([label, value]) => (
          <MetricCard key={label} label={label} value={value.toLocaleString()} />
        ))}
        <MetricCard label="Measured energy" value={metrics.energy_kwh.toFixed(6)} unit="kWh" tone="info" />
        <MetricCard label="Measured carbon" value={metrics.carbon_kg.toFixed(6)} unit="kg CO₂e" tone="accent" />
      </Grid>
      <div className="grid gap-4 xl:grid-cols-2">
        <ChartCard title="User registration trend · last 12 months" points={charts.user_registrations.map((item) => ({ label: item.label, value: item.value }))} />
        <ChartCard title="Individual vs company accounts" points={charts.user_types.map((item) => ({ label: item.name, value: item.value }))} />
        <ChartCard title="Project activity · last 12 months" points={charts.project_activity.map((item) => ({ label: item.label, value: item.value }))} />
        <ChartCard title="Analysis activity · last 12 months" points={charts.analysis_activity.map((item) => ({ label: item.label, value: item.value }))} />
        <ChartCard title="Detected issue severity" points={charts.issue_severity.map((item) => ({ label: item.name, value: item.value }))} />
        <EnergyCarbonChart points={charts.energy_carbon} />
      </div>
      <p className="text-xs text-muted">Energy and carbon totals include successful benchmark runs only.</p>
    </div>
  );
}

function UsersView({
  users,
  total,
  search,
  onSearch,
  accountFilter,
  onAccountFilter,
  statusFilter,
  onStatusFilter,
  roleChanges,
  onRoleChange,
  companyChanges,
  onCompanyChange,
  busy,
  perform,
}: {
  users: UserRow[];
  total: number;
  search: string;
  onSearch: (value: string) => void;
  accountFilter: string;
  onAccountFilter: (value: string) => void;
  statusFilter: string;
  onStatusFilter: (value: string) => void;
  roleChanges: Record<string, string>;
  onRoleChange: (id: string, value: string) => void;
  companyChanges: Record<string, string>;
  onCompanyChange: (id: string, value: string) => void;
  busy: boolean;
  perform: (action: () => Promise<unknown>, message?: string) => Promise<boolean>;
}) {
  return (
    <div className="space-y-4">
      <div className="flex flex-wrap gap-2">
        <SearchBox value={search} onChange={onSearch} placeholder="Search name or email" />
        <select className={`${inputClass} max-w-48`} value={accountFilter} onChange={(event) => onAccountFilter(event.target.value)}>
          <option value="">All account types</option>
          <option value="individual">Individual</option>
          <option value="company">Company</option>
          <option value="admin">Admin</option>
        </select>
        <select className={`${inputClass} max-w-40`} value={statusFilter} onChange={(event) => onStatusFilter(event.target.value)}>
          <option value="">All statuses</option>
          <option value="true">Active</option>
          <option value="false">Suspended</option>
        </select>
      </div>
      <Card className="overflow-x-auto p-0">
        <table className="w-full min-w-245 text-left text-xs">
          <thead className="border-b border-line bg-surface-2 text-muted">
            <tr>{["User", "Account", "Registered", "Status", "Activity", "Actions"].map((item) => <th key={item} className="px-4 py-3 font-medium">{item}</th>)}</tr>
          </thead>
          <tbody className="divide-y divide-line">
            {users.map((user) => {
              const role = roleChanges[user.id] ?? user.account_type;
              return (
                <tr key={user.id} className="align-top">
                  <td className="px-4 py-3">
                    <p className="font-medium text-ink">{user.full_name}</p>
                    <p className="mt-1 text-muted">{user.email}</p>
                    {user.company_name ? <p className="mt-1 text-muted">{user.company_name}</p> : null}
                    {role === "company" && !user.company_name ? (
                      <input
                        className={`${inputClass} mt-2 max-w-52`}
                        placeholder="Company name"
                        aria-label={`Company name for ${user.full_name}`}
                        value={companyChanges[user.id] ?? ""}
                        onChange={(event) => onCompanyChange(user.id, event.target.value)}
                      />
                    ) : null}
                  </td>
                  <td className="px-4 py-3 capitalize text-ink">{user.account_type}</td>
                  <td className="px-4 py-3 text-muted">{formatDate(user.created_at)}</td>
                  <td className="px-4 py-3"><StatusBadge active={user.is_active} /></td>
                  <td className="px-4 py-3 text-muted">{user.projects} projects · {user.analyses} analyses</td>
                  <td className="px-4 py-3">
                    <div className="flex flex-wrap items-center gap-2">
                      <select className={`${inputClass} w-32`} value={role} onChange={(event) => onRoleChange(user.id, event.target.value)}>
                        <option value="individual">Individual</option>
                        <option value="company">Company</option>
                        <option value="admin">Admin</option>
                      </select>
                      <button
                        type="button"
                        className={buttonGhost}
                        disabled={busy || role === user.account_type}
                        onClick={() => {
                          if (!window.confirm(`Change ${user.full_name}'s account type to ${role}?`)) return;
                          const company_name = companyChanges[user.id] ?? user.company_name;
                          if (role === "company" && !company_name?.trim()) {
                            window.alert("Enter a company name before assigning the Company account type.");
                            return;
                          }
                          void perform(
                            () => adminPatch(`/api/admin/users/${user.id}`, {
                              account_type: role,
                              ...(role === "company" ? { company_name } : {}),
                            }),
                            "Account role updated and recorded in the audit log.",
                          );
                        }}
                      >
                        Save role
                      </button>
                      <button
                        type="button"
                        className={user.is_active ? buttonDanger : buttonGhost}
                        disabled={busy}
                        onClick={() => {
                          const is_active = !user.is_active;
                          if (!window.confirm(`${is_active ? "Activate" : "Suspend"} ${user.full_name}'s account?`)) return;
                          void perform(
                            () => adminPatch(`/api/admin/users/${user.id}`, { is_active }),
                            `Account ${is_active ? "activated" : "suspended"} and recorded in the audit log.`,
                          );
                        }}
                      >
                        {user.is_active ? "Suspend" : "Activate"}
                      </button>
                    </div>
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
        {!users.length && !busy ? <div className="p-5"><EmptyState title="No users found" message={`No records match your filters. ${total ? "" : "New registrations will appear here."}`} /></div> : null}
      </Card>
    </div>
  );
}

function CompaniesView({
  companies,
  total,
  search,
  onSearch,
  busy,
  perform,
}: {
  companies: CompanyRow[];
  total: number;
  search: string;
  onSearch: (value: string) => void;
  busy: boolean;
  perform: (action: () => Promise<unknown>, message?: string) => Promise<boolean>;
}) {
  const [selectedCompany, setSelectedCompany] = useState<string | null>(null);
  const [members, setMembers] = useState<UserRow[]>([]);
  const [profileLoading, setProfileLoading] = useState(false);
  const [profileError, setProfileError] = useState<string | null>(null);

  async function toggleProfile(company: CompanyRow) {
    if (selectedCompany === company.company_key) {
      setSelectedCompany(null);
      setMembers([]);
      return;
    }
    setSelectedCompany(company.company_key);
    setProfileLoading(true);
    setProfileError(null);
    try {
      const params = new URLSearchParams({ q: company.company_name, limit: "200" });
      const result = await adminGet<{ users: UserRow[] }>(`/api/admin/users?${params}`);
      setMembers(result.users.filter((user) => (user.company_name ?? "").trim().toLowerCase() === company.company_key));
    } catch (cause) {
      setProfileError(cause instanceof Error ? cause.message : "Could not load company profile.");
    } finally {
      setProfileLoading(false);
    }
  }

  return (
    <div className="space-y-4">
      <SearchBox value={search} onChange={onSearch} placeholder="Search company name" />
      <Card className="overflow-x-auto p-0">
        <table className="w-full min-w-225 text-left text-xs">
          <thead className="border-b border-line bg-surface-2 text-muted">
            <tr>{["Company", "Members", "Projects", "Analyses", "Registered", "Last activity", "Status", "Action"].map((item) => <th key={item} className="px-4 py-3 font-medium">{item}</th>)}</tr>
          </thead>
          <tbody className="divide-y divide-line">
            {companies.map((company) => (
              <Fragment key={company.company_key}>
              <tr>
                <td className="px-4 py-3 font-medium text-ink">{company.company_name}</td>
                <td className="px-4 py-3 text-muted">{company.member_count}</td>
                <td className="px-4 py-3 text-muted">{company.project_count}</td>
                <td className="px-4 py-3 text-muted">{company.analysis_count}</td>
                <td className="px-4 py-3 text-muted">{formatDate(company.registered_at)}</td>
                <td className="px-4 py-3 text-muted">{formatDate(company.last_activity)}</td>
                <td className="px-4 py-3"><StatusBadge active={company.is_active} /></td>
                <td className="px-4 py-3">
                  <button type="button" className={`${buttonGhost} mr-2`} onClick={() => void toggleProfile(company)}>
                    {selectedCompany === company.company_key ? "Hide profile" : "View profile"}
                  </button>
                  <button
                    type="button"
                    disabled={busy}
                    className={company.is_active ? buttonDanger : buttonGhost}
                    onClick={() => {
                      const is_active = !company.is_active;
                      if (!window.confirm(`${is_active ? "Activate" : "Suspend"} ${company.company_name} and all its associated accounts?`)) return;
                      void perform(
                        () => adminPatch(`/api/admin/companies/${encodeURIComponent(company.company_key)}/status`, { is_active }),
                        `Company ${is_active ? "activated" : "suspended"} and recorded in the audit log.`,
                      );
                    }}
                  >
                    {company.is_active ? "Suspend" : "Activate"}
                  </button>
                </td>
              </tr>
              {selectedCompany === company.company_key ? (
                <tr>
                  <td colSpan={8} className="px-4 py-4">
                    {profileError ? <Alert tone="danger" title="Company profile failed">{profileError}</Alert> : null}
                    {profileLoading ? <Spinner label="Loading company members…" /> : null}
                    {!profileLoading && !profileError ? (
                      <div className="rounded-lg border border-line bg-surface-2 p-3">
                        <p className="mb-3 text-xs font-semibold text-ink">{company.company_name} · {company.member_count} members · {company.project_count} projects · {company.analysis_count} analyses</p>
                        <div className="grid gap-2 sm:grid-cols-2 xl:grid-cols-3">
                          {members.map((member) => (
                            <div key={member.id} className="rounded-md border border-line bg-surface px-3 py-2 text-xs">
                              <p className="font-medium text-ink">{member.full_name}</p>
                              <p className="mt-1 text-muted">{member.email}</p>
                              <p className="mt-1 text-muted">{member.account_type} · {member.projects} projects · {member.analyses} analyses</p>
                              <StatusBadge active={member.is_active} />
                            </div>
                          ))}
                          {!members.length ? <p className="text-xs text-muted">No matching company members were returned.</p> : null}
                        </div>
                      </div>
                    ) : null}
                  </td>
                </tr>
              ) : null}
              </Fragment>
            ))}
          </tbody>
        </table>
        {!companies.length && !busy ? <div className="p-5"><EmptyState title="No companies found" message={total ? "No companies match your search." : "Companies appear when a registered account has a company name."} /></div> : null}
      </Card>
    </div>
  );
}

function ProjectsView({
  projects,
  total,
  search,
  onSearch,
  ownerFilter,
  onOwnerFilter,
  companyFilter,
  onCompanyFilter,
  companies,
  statusFilter,
  onStatusFilter,
}: {
  projects: ProjectRow[];
  total: number;
  search: string;
  onSearch: (value: string) => void;
  ownerFilter: string;
  onOwnerFilter: (value: string) => void;
  companyFilter: string;
  onCompanyFilter: (value: string) => void;
  companies: CompanyRow[];
  statusFilter: string;
  onStatusFilter: (value: string) => void;
}) {
  return (
    <div className="space-y-4">
      <div className="flex flex-wrap gap-2">
        <SearchBox value={search} onChange={onSearch} placeholder="Search project or owner" />
        <select className={`${inputClass} max-w-48`} value={ownerFilter} onChange={(event) => onOwnerFilter(event.target.value)}>
          <option value="">All project owners</option>
          <option value="individual">Individual</option>
          <option value="company">Company</option>
        </select>
        <select className={`${inputClass} max-w-56`} value={companyFilter} onChange={(event) => onCompanyFilter(event.target.value)}>
          <option value="">All companies</option>
          {companies.map((company) => <option key={company.company_key} value={company.company_key}>{company.company_name}</option>)}
        </select>
        <select className={`${inputClass} max-w-44`} value={statusFilter} onChange={(event) => onStatusFilter(event.target.value)}>
          <option value="">All project statuses</option>
          <option value="active">No analysis runs</option>
          <option value="failed">Failed</option>
          <option value="completed">Completed</option>
          <option value="success">Success</option>
        </select>
      </div>
      <Card className="overflow-x-auto p-0">
        <table className="w-full min-w-237.5 text-left text-xs">
          <thead className="border-b border-line bg-surface-2 text-muted">
            <tr>{["Project", "Owner", "Language", "Status", "Analysis activity", "Last activity"].map((item) => <th key={item} className="px-4 py-3 font-medium">{item}</th>)}</tr>
          </thead>
          <tbody className="divide-y divide-line">
            {projects.map((project) => (
              <tr key={project.id} className="align-top">
                <td className="max-w-64 px-4 py-3">
                  <p className="truncate font-medium text-ink" title={project.name}>{project.name}</p>
                  <p className="mt-1 font-mono text-[10px] text-muted">{project.id.slice(0, 8)}</p>
                </td>
                <td className="px-4 py-3">
                  <p className="text-ink">{project.owner_name}</p>
                  <p className="mt-1 text-muted">{project.company_name || project.owner_email}</p>
                  <Badge className="mt-1">{project.company_name ? "Company" : "Individual"}</Badge>
                </td>
                <td className="px-4 py-3 text-muted">{project.programming_language || "—"}</td>
                <td className="px-4 py-3"><Badge tone={project.status.toLowerCase().includes("fail") ? "danger" : "muted"}>{project.status}</Badge></td>
                <td className="px-4 py-3 text-muted">{project.analysis_runs} runs · {project.failed_analyses} failed</td>
                <td className="px-4 py-3 text-muted">{formatDate(project.last_activity || project.updated_at)}</td>
              </tr>
            ))}
          </tbody>
        </table>
        {!projects.length && !total ? <div className="p-5"><EmptyState title="No projects recorded" message="Projects and analysis activity are read from the platform database. Private source files and snippets are not returned." /></div> : null}
      </Card>
      <Alert tone="info" title="Source privacy">
        This project monitor returns project metadata, ownership, language, and run status only. It never requests project file contents, source paths, or finding snippets.
      </Alert>
    </div>
  );
}

function TaxonomyView({
  categories,
  subcategories,
  busy,
  perform,
}: {
  categories: CategoryRow[];
  subcategories: SubcategoryRow[];
  busy: boolean;
  perform: (action: () => Promise<unknown>, message?: string) => Promise<boolean>;
}) {
  const [categoryName, setCategoryName] = useState("");
  const [categoryDescription, setCategoryDescription] = useState("");
  const [editingCategory, setEditingCategory] = useState<number | null>(null);
  const [subcategoryName, setSubcategoryName] = useState("");
  const [subcategoryDescription, setSubcategoryDescription] = useState("");
  const [subcategoryCategory, setSubcategoryCategory] = useState("");
  const [editingSubcategory, setEditingSubcategory] = useState<number | null>(null);

  async function saveCategory(event: FormEvent) {
    event.preventDefault();
    const body = { name: categoryName, description: categoryDescription };
    const saved = await perform(
      () => editingCategory
        ? adminPatch(`/api/admin/taxonomy/categories/${editingCategory}`, body)
        : adminPost("/api/admin/taxonomy/categories", body),
      editingCategory ? "Category updated." : "Category created.",
    );
    if (!saved) return;
    setCategoryName("");
    setCategoryDescription("");
    setEditingCategory(null);
  }

  async function saveSubcategory(event: FormEvent) {
    event.preventDefault();
    const body = { category_id: Number(subcategoryCategory), name: subcategoryName, description: subcategoryDescription };
    const saved = await perform(
      () => editingSubcategory
        ? adminPatch(`/api/admin/taxonomy/subcategories/${editingSubcategory}`, body)
        : adminPost("/api/admin/taxonomy/subcategories", body),
      editingSubcategory ? "Subcategory updated." : "Subcategory created.",
    );
    if (!saved) return;
    setSubcategoryName("");
    setSubcategoryDescription("");
    setSubcategoryCategory("");
    setEditingSubcategory(null);
  }

  return (
    <div className="space-y-5">
      <div className="grid gap-4 xl:grid-cols-2">
        <Card>
          <h3 className="mb-4 text-sm font-semibold text-ink">{editingCategory ? "Edit category" : "Add category"}</h3>
          <form onSubmit={saveCategory} className="space-y-3">
            <Field label="Name"><input className={inputClass} value={categoryName} onChange={(event) => setCategoryName(event.target.value)} required maxLength={150} /></Field>
            <Field label="Description"><textarea className={inputClass} rows={3} value={categoryDescription} onChange={(event) => setCategoryDescription(event.target.value)} /></Field>
            <div className="flex gap-2">
              <button className={buttonPrimary} disabled={busy}>{editingCategory ? "Save category" : "Create category"}</button>
              {editingCategory ? <button type="button" className={buttonGhost} onClick={() => { setEditingCategory(null); setCategoryName(""); setCategoryDescription(""); }}>Cancel</button> : null}
            </div>
          </form>
        </Card>
        <Card>
          <h3 className="mb-4 text-sm font-semibold text-ink">{editingSubcategory ? "Edit subcategory" : "Add subcategory"}</h3>
          <form onSubmit={saveSubcategory} className="space-y-3">
            <Field label="Category">
              <select className={inputClass} value={subcategoryCategory} onChange={(event) => setSubcategoryCategory(event.target.value)} required>
                <option value="">Select category</option>
                {categories.filter((category) => category.is_active).map((category) => <option key={category.id} value={category.id}>{category.name}</option>)}
              </select>
            </Field>
            <Field label="Name"><input className={inputClass} value={subcategoryName} onChange={(event) => setSubcategoryName(event.target.value)} required maxLength={150} /></Field>
            <Field label="Description"><textarea className={inputClass} rows={2} value={subcategoryDescription} onChange={(event) => setSubcategoryDescription(event.target.value)} /></Field>
            <div className="flex gap-2">
              <button className={buttonPrimary} disabled={busy}>{editingSubcategory ? "Save subcategory" : "Create subcategory"}</button>
              {editingSubcategory ? <button type="button" className={buttonGhost} onClick={() => { setEditingSubcategory(null); setSubcategoryName(""); setSubcategoryDescription(""); setSubcategoryCategory(""); }}>Cancel</button> : null}
            </div>
          </form>
        </Card>
      </div>

      <Card className="overflow-x-auto p-0">
        <table className="w-full min-w-[850px] text-left text-xs">
          <thead className="border-b border-line bg-surface-2 text-muted">
            <tr>{["Category / subcategory", "Detections", "Strategies", "Status", "Actions"].map((item) => <th key={item} className="px-4 py-3 font-medium">{item}</th>)}</tr>
          </thead>
          <tbody className="divide-y divide-line">
            {categories.map((category) => (
              <Fragment key={`category-block-${category.id}`}>
                <tr key={`category-${category.id}`} className="bg-surface-2/50">
                  <td className="px-4 py-3 font-semibold text-ink">{category.name}<p className="mt-1 font-normal text-muted">{category.description || "No description"}</p></td>
                  <td className="px-4 py-3 text-muted">{category.finding_count}</td>
                  <td className="px-4 py-3 text-muted">{category.subcategory_count} subcategories</td>
                  <td className="px-4 py-3"><StatusBadge active={category.is_active} /></td>
                  <td className="px-4 py-3">
                    <div className="flex gap-2">
                      <button type="button" className={buttonGhost} onClick={() => { setEditingCategory(category.id); setCategoryName(category.name); setCategoryDescription(category.description ?? ""); }}>Edit</button>
                      {!category.is_active ? (
                        <button
                          type="button"
                          className={buttonGhost}
                          disabled={busy}
                          onClick={() => void perform(
                            () => adminPatch(`/api/admin/taxonomy/categories/${category.id}`, { is_active: true }),
                            "Category reactivated.",
                          )}
                        >
                          Reactivate
                        </button>
                      ) : null}
                      <button
                        type="button"
                        disabled={busy}
                        className={buttonDanger}
                        onClick={() => {
                          if (!window.confirm(`Delete or deactivate "${category.name}"? Referenced categories are safely deactivated.`)) return;
                          void perform(() => adminDelete(`/api/admin/taxonomy/categories/${category.id}`));
                        }}
                      >
                        Delete / deactivate
                      </button>
                    </div>
                  </td>
                </tr>
                {subcategories.filter((subcategory) => subcategory.category_id === category.id).map((subcategory) => (
                  <tr key={`subcategory-${subcategory.id}`}>
                    <td className="px-4 py-3 pl-8 text-ink">↳ {subcategory.name}<p className="mt-1 text-muted">{subcategory.description || "No description"}</p></td>
                    <td className="px-4 py-3 text-muted">{subcategory.finding_count}</td>
                    <td className="px-4 py-3 text-muted">{subcategory.strategy_count}</td>
                    <td className="px-4 py-3"><StatusBadge active={subcategory.is_active} /></td>
                    <td className="px-4 py-3">
                      <div className="flex gap-2">
                        <button type="button" className={buttonGhost} onClick={() => { setEditingSubcategory(subcategory.id); setSubcategoryCategory(String(subcategory.category_id)); setSubcategoryName(subcategory.name); setSubcategoryDescription(subcategory.description ?? ""); }}>Edit</button>
                        {!subcategory.is_active ? (
                          <button
                            type="button"
                            className={buttonGhost}
                            disabled={busy}
                            onClick={() => void perform(
                              () => adminPatch(`/api/admin/taxonomy/subcategories/${subcategory.id}`, { is_active: true }),
                              "Subcategory reactivated.",
                            )}
                          >
                            Reactivate
                          </button>
                        ) : null}
                        <button
                          type="button"
                          className={buttonDanger}
                          disabled={busy}
                          onClick={() => {
                            if (!window.confirm(`Delete or deactivate "${subcategory.name}"? Referenced subcategories are safely deactivated.`)) return;
                            void perform(() => adminDelete(`/api/admin/taxonomy/subcategories/${subcategory.id}`));
                          }}
                        >
                          Delete / deactivate
                        </button>
                      </div>
                    </td>
                  </tr>
                ))}
              </Fragment>
            ))}
          </tbody>
        </table>
        {!categories.length ? <div className="p-5"><EmptyState title="No issue categories yet" message="Create the platform taxonomy here. Existing detections and mappings are counted from the database." /></div> : null}
      </Card>
    </div>
  );
}

function KnowledgeView({
  categories,
  subcategories,
  strategies,
  search,
  onSearch,
  activeFilter,
  onActiveFilter,
  busy,
  perform,
}: {
  categories: CategoryRow[];
  subcategories: SubcategoryRow[];
  strategies: StrategyRow[];
  search: string;
  onSearch: (value: string) => void;
  activeFilter: string;
  onActiveFilter: (value: string) => void;
  busy: boolean;
  perform: (action: () => Promise<unknown>, message?: string) => Promise<boolean>;
}) {
  const [editingId, setEditingId] = useState<string | null>(null);
  const [name, setName] = useState("");
  const [description, setDescription] = useState("");
  const [originalExample, setOriginalExample] = useState("");
  const [optimizedExample, setOptimizedExample] = useState("");
  const [expectedBenefit, setExpectedBenefit] = useState("");
  const [researchReferences, setResearchReferences] = useState("");
  const [selectedSubcategories, setSelectedSubcategories] = useState<number[]>([]);

  function resetForm() {
    setEditingId(null);
    setName("");
    setDescription("");
    setOriginalExample("");
    setOptimizedExample("");
    setExpectedBenefit("");
    setResearchReferences("");
    setSelectedSubcategories([]);
  }

  async function saveStrategy(event: FormEvent) {
    event.preventDefault();
    const body = {
      name,
      description,
      original_example: originalExample,
      optimized_example: optimizedExample,
      expected_benefit: expectedBenefit,
      research_references: researchReferences,
      subcategory_ids: selectedSubcategories,
    };
    const saved = await perform(
      () => editingId
        ? adminPatch(`/api/admin/strategies/${editingId}`, body)
        : adminPost("/api/admin/strategies", body),
      editingId ? "Optimization strategy updated." : "Optimization strategy added.",
    );
    if (!saved) return;
    resetForm();
  }

  function editStrategy(strategy: StrategyRow) {
    setEditingId(strategy.id);
    setName(strategy.name);
    setDescription(strategy.description ?? "");
    setOriginalExample(strategy.original_example ?? "");
    setOptimizedExample(strategy.optimized_example ?? "");
    setExpectedBenefit(strategy.expected_benefit ?? "");
    setResearchReferences(strategy.research_references ?? "");
    setSelectedSubcategories(strategy.mappings.map((mapping) => mapping.subcategory_id));
    if (!strategy.mappings.length) setSelectedSubcategories([strategy.primary_subcategory_id]);
  }

  return (
    <div className="space-y-5">
      <Alert tone="info" title="Knowledge base">
        Strategies are stored in the existing optimization_strategies and issue_strategy_mapping tables. Inactive entries remain available for historical traceability.
      </Alert>
      <Card>
        <h3 className="mb-4 text-sm font-semibold text-ink">{editingId ? "Edit optimization strategy" : "Add optimization strategy"}</h3>
        <form onSubmit={saveStrategy} className="grid gap-4 md:grid-cols-2">
          <Field label="Strategy name"><input className={inputClass} value={name} onChange={(event) => setName(event.target.value)} required maxLength={200} /></Field>
          <Field label="Issue subcategories" hint="Use Ctrl/Cmd to select more than one. Inactive taxonomy entries cannot be assigned.">
            <select
              className={`${inputClass} min-h-28`}
              multiple
              value={selectedSubcategories.map(String)}
              onChange={(event) => setSelectedSubcategories(Array.from(event.target.selectedOptions, (option) => Number(option.value)))}
              required
            >
              {categories.filter((category) => category.is_active).map((category) => (
                <optgroup key={category.id} label={category.name}>
                  {subcategories.filter((subcategory) => subcategory.category_id === category.id && subcategory.is_active).map((subcategory) => (
                    <option key={subcategory.id} value={subcategory.id}>{subcategory.name}</option>
                  ))}
                </optgroup>
              ))}
            </select>
          </Field>
          <Field label="Description"><textarea className={inputClass} rows={3} value={description} onChange={(event) => setDescription(event.target.value)} /></Field>
          <Field label="Expected performance benefit"><textarea className={inputClass} rows={3} value={expectedBenefit} onChange={(event) => setExpectedBenefit(event.target.value)} /></Field>
          <Field label="Original code example"><textarea className={`${inputClass} font-mono`} rows={6} value={originalExample} onChange={(event) => setOriginalExample(event.target.value)} /></Field>
          <Field label="Optimized code example"><textarea className={`${inputClass} font-mono`} rows={6} value={optimizedExample} onChange={(event) => setOptimizedExample(event.target.value)} /></Field>
          <Field label="Research references and evidence" hint="Citations, URLs, or evidence notes; keep sensitive source code out of references.">
            <textarea className={inputClass} rows={3} value={researchReferences} onChange={(event) => setResearchReferences(event.target.value)} />
          </Field>
          <div className="flex items-end gap-2">
            <button className={buttonPrimary} disabled={busy}>{editingId ? "Save strategy" : "Add strategy"}</button>
            {editingId ? <button type="button" className={buttonGhost} onClick={resetForm}>Cancel</button> : null}
          </div>
        </form>
      </Card>
      <div className="flex flex-wrap gap-2">
        <SearchBox value={search} onChange={onSearch} placeholder="Search strategies" />
        <select className={`${inputClass} max-w-44`} value={activeFilter} onChange={(event) => onActiveFilter(event.target.value)}>
          <option value="">All strategies</option><option value="true">Active</option><option value="false">Inactive</option>
        </select>
      </div>
      <div className="space-y-3">
        {strategies.map((strategy) => (
          <Card key={strategy.id}>
            <div className="flex flex-wrap items-start justify-between gap-3">
              <div>
                <div className="flex flex-wrap items-center gap-2">
                  <h3 className="font-semibold text-ink">{strategy.name}</h3>
                  <StatusBadge active={strategy.is_active} />
                </div>
                <p className="mt-1 text-xs text-muted">{strategy.mappings.map((mapping) => `${mapping.category_name} / ${mapping.subcategory_name}`).join(" · ") || `${strategy.primary_category_name} / ${strategy.primary_subcategory_name}`}</p>
                {strategy.description ? <p className="mt-3 max-w-4xl whitespace-pre-wrap text-sm text-muted">{strategy.description}</p> : null}
              </div>
              <div className="flex gap-2">
                <button type="button" className={buttonGhost} onClick={() => editStrategy(strategy)}>Edit</button>
                {strategy.is_active ? (
                  <button
                    type="button"
                    className={buttonDanger}
                    disabled={busy}
                    onClick={() => {
                      if (!window.confirm(`Deactivate "${strategy.name}"? Existing mappings will be preserved.`)) return;
                      void perform(() => adminDelete(`/api/admin/strategies/${strategy.id}`), "Strategy deactivated.");
                    }}
                  >
                    Deactivate
                  </button>
                ) : (
                  <button
                    type="button"
                    className={buttonGhost}
                    disabled={busy}
                    onClick={() => void perform(
                      () => adminPatch(`/api/admin/strategies/${strategy.id}`, { is_active: true }),
                      "Strategy reactivated.",
                    )}
                  >
                    Reactivate
                  </button>
                )}
              </div>
            </div>
            <div className="mt-4 grid gap-3 md:grid-cols-2">
              <div><p className="overline mb-1">Expected benefit</p><p className="whitespace-pre-wrap text-xs text-ink">{strategy.expected_benefit || "Not specified"}</p></div>
              <div><p className="overline mb-1">Research evidence</p><p className="whitespace-pre-wrap text-xs text-ink">{strategy.research_references || "No references recorded"}</p></div>
            </div>
            {strategy.original_example || strategy.optimized_example ? (
              <div className="mt-4 grid gap-3 xl:grid-cols-2">
                {strategy.original_example ? <pre className="max-h-56 overflow-auto rounded-lg border border-line bg-canvas p-3 text-[11px] text-muted"><code>{strategy.original_example}</code></pre> : null}
                {strategy.optimized_example ? <pre className="max-h-56 overflow-auto rounded-lg border border-line bg-canvas p-3 text-[11px] text-ink"><code>{strategy.optimized_example}</code></pre> : null}
              </div>
            ) : null}
          </Card>
        ))}
        {!strategies.length && !busy ? <EmptyState title="No strategies found" message="Add the first optimization strategy above or adjust the filters." /> : null}
      </div>
    </div>
  );
}

function MonitoringView({ data }: { data: Monitoring }) {
  const { metrics, health } = data;
  return (
    <div className="space-y-5">
      <div className="flex flex-wrap gap-2">
        <Badge tone={health.database === "online" ? "accent" : "danger"}>Database {health.database}</Badge>
        <Badge tone={health.llm_configured ? "accent" : "warn"}>LLM {health.llm_configured ? "configured" : "not configured"}</Badge>
      </div>
      <Grid columns={3}>
        <MetricCard label="Analysis runs" value={metrics.total_analysis_runs} />
        <MetricCard label="Successful analyses" value={metrics.successful_analysis_runs} tone="accent" />
        <MetricCard label="Failed analyses" value={metrics.failed_analysis_runs} tone="danger" />
        <MetricCard label="LLM generation failures" value={metrics.llm_generation_failures} tone="warn" />
        <MetricCard label="Benchmark failures" value={metrics.benchmark_failures} tone="warn" />
        <MetricCard label="CI/CD failures" value={metrics.ci_pipeline_failures} tone="danger" />
      </Grid>
      <Card className="overflow-x-auto p-0">
        <div className="border-b border-line px-4 py-3"><h3 className="text-sm font-semibold text-ink">Recent platform errors</h3></div>
        <table className="w-full min-w-[600px] text-left text-xs">
          <thead className="border-b border-line text-muted"><tr>{["Type", "Project", "Status", "Occurred"].map((name) => <th key={name} className="px-4 py-3 font-medium">{name}</th>)}</tr></thead>
          <tbody className="divide-y divide-line">
            {data.recent_errors.map((event) => <tr key={`${event.event_type}-${event.target_id}`}><td className="px-4 py-3 text-ink">{event.event_type}</td><td className="px-4 py-3 text-muted">{event.target_name}</td><td className="px-4 py-3"><Badge tone="danger">{event.status}</Badge></td><td className="px-4 py-3 text-muted">{formatDate(event.occurred_at)}</td></tr>)}
          </tbody>
        </table>
        {!data.recent_errors.length ? <div className="p-4"><EmptyState title="No recorded platform errors" message="Failed analysis, LLM, benchmark, and CI runs will appear here." /></div> : null}
      </Card>
      <Card className="overflow-x-auto p-0">
        <div className="border-b border-line px-4 py-3"><h3 className="text-sm font-semibold text-ink">Recent activity</h3></div>
        <table className="w-full min-w-[600px] text-left text-xs">
          <thead className="border-b border-line text-muted"><tr>{["Type", "Project", "Status", "Occurred"].map((name) => <th key={name} className="px-4 py-3 font-medium">{name}</th>)}</tr></thead>
          <tbody className="divide-y divide-line">
            {data.recent_activity.map((event, index) => <tr key={`${event.event_type}-${event.target_name}-${index}`}><td className="px-4 py-3 text-ink">{event.event_type}</td><td className="px-4 py-3 text-muted">{event.target_name}</td><td className="px-4 py-3 text-muted">{event.status}</td><td className="px-4 py-3 text-muted">{formatDate(event.occurred_at)}</td></tr>)}
          </tbody>
        </table>
        {!data.recent_activity.length ? <div className="p-4"><EmptyState title="No recent activity" message="Analysis and CI activity will appear when recorded." /></div> : null}
      </Card>
    </div>
  );
}

function AuditView({
  entries,
  total,
  search,
  onSearch,
}: {
  entries: AuditEntry[];
  total: number;
  search: string;
  onSearch: (value: string) => void;
}) {
  return (
    <div className="space-y-4">
      <Alert tone="info" title="Administrative audit trail">User and company status changes, role changes, taxonomy edits, and knowledge-base updates are recorded with the acting administrator and timestamp.</Alert>
      <SearchBox value={search} onChange={onSearch} placeholder="Search admin, action, or target" />
      <Card className="overflow-x-auto p-0">
        <table className="w-full min-w-[900px] text-left text-xs">
          <thead className="border-b border-line bg-surface-2 text-muted"><tr>{["Administrator", "Action", "Target", "Timestamp", "Details"].map((name) => <th key={name} className="px-4 py-3 font-medium">{name}</th>)}</tr></thead>
          <tbody className="divide-y divide-line">
            {entries.map((entry) => (
              <tr key={entry.id} className="align-top">
                <td className="px-4 py-3 text-ink">{entry.admin_name}<p className="mt-1 text-muted">{entry.admin_email}</p></td>
                <td className="px-4 py-3 text-ink">{entry.action}</td>
                <td className="px-4 py-3 text-muted">{entry.target_type}{entry.target_id ? ` · ${entry.target_id}` : ""}</td>
                <td className="px-4 py-3 text-muted">{formatDate(entry.created_at)}</td>
                <td className="max-w-80 px-4 py-3"><pre className="whitespace-pre-wrap break-words text-[10px] text-muted">{JSON.stringify(entry.details, null, 2)}</pre></td>
              </tr>
            ))}
          </tbody>
        </table>
        {!entries.length ? <div className="p-5"><EmptyState title="No audit events" message={total ? "No events match this search." : "Administrative changes will be recorded here."} /></div> : null}
      </Card>
    </div>
  );
}

function ReportsView({
  busy,
  perform,
}: {
  busy: boolean;
  perform: (action: () => Promise<unknown>, message?: string) => Promise<boolean>;
}) {
  return (
    <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-3">
      {REPORTS.map(([id, label]) => (
        <Card key={id}>
          <p className="overline">CSV report</p>
          <h3 className="mt-1 font-semibold text-ink">{label}</h3>
          <p className="mt-2 min-h-10 text-xs leading-relaxed text-muted">Generated from current platform database records. No source code or code snippets are included.</p>
          <button
            type="button"
            className={`${buttonPrimary} mt-4`}
            disabled={busy}
            onClick={() => void perform(() => adminDownload(`/api/admin/reports/${id}`, `oasis-${id}.csv`), `${label} report downloaded.`)}
          >
            Download report
          </button>
        </Card>
      ))}
    </div>
  );
}

function SettingsView({ data }: { data: AdminSettings }) {
  const items = [
    ["Admin account", data.administrator.full_name],
    ["Admin email", data.administrator.email],
    ["Strong AUTH_SECRET configured", data.security.auth_secret_configured ? "Yes" : "No"],
    ["One-time admin registration", data.security.bootstrap_admin_registration_open ? "Open (first admin only)" : "Closed"],
    ["Bootstrap code configured", data.security.bootstrap_code_configured ? "Yes" : "No"],
    ["Database access", data.security.database_access],
    ["Supabase RLS enabled", data.security.rls_enabled ? "Yes — direct client access denied by default" : "No"],
  ];
  return (
    <div className="space-y-4">
      <Card>
        <h3 className="mb-4 text-sm font-semibold text-ink">Account and security status</h3>
        <dl className="grid gap-4 sm:grid-cols-2">
          {items.map(([label, value]) => <div key={label}><dt className="overline">{label}</dt><dd className="mt-1 text-sm text-ink">{value}</dd></div>)}
        </dl>
      </Card>
      {data.security.bootstrap_admin_registration_open ? (
        <Alert tone="warn" title="First administrator setup">
          Configure a strong AUTH_SECRET (at least 32 characters) and OASIS_ADMIN_CODE in the backend environment, then create the first administrator through the existing sign-up page. Bootstrap registration closes once an administrator exists.
        </Alert>
      ) : null}
      <Alert tone="info" title="Secret handling">
        Authentication and database credentials remain server-side. This page reports configuration state only and never returns secret values.
      </Alert>
    </div>
  );
}
