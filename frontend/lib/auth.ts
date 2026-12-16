import { API_BASE, ApiError } from "@/lib/api";

export type AccountType = "individual" | "company" | "admin";

export type AuthUser = {
  id: string;
  full_name: string;
  email: string;
  account_type: AccountType;
  company_name: string | null;
  is_active?: boolean;
};

export type AuthSession = {
  token: string;
  user: AuthUser;
};

const SESSION_KEY = "oasis-session";

export const ACCOUNT_OPTIONS: {
  id: AccountType;
  label: string;
  description: string;
}[] = [
  {
    id: "individual",
    label: "Individual",
    description: "A personal workspace for your own projects.",
  },
  {
    id: "company",
    label: "Company",
    description: "An organization account with a company name.",
  },
  {
    id: "admin",
    label: "Admin",
    description: "Platform administration. Requires an access code.",
  },
];

export function accountLabel(type: AccountType | string | undefined): string {
  return ACCOUNT_OPTIONS.find((option) => option.id === type)?.label ?? "Account";
}

export function readSession(): AuthSession | null {
  if (typeof window === "undefined") return null;
  try {
    const raw = window.localStorage.getItem(SESSION_KEY);
    if (!raw) return null;
    const parsed = JSON.parse(raw) as AuthSession;
    if (!parsed?.token || !parsed.user?.email || !parsed.user.account_type) return null;
    return parsed;
  } catch {
    return null;
  }
}

export function writeSession(session: AuthSession): void {
  window.localStorage.setItem(SESSION_KEY, JSON.stringify(session));
}

export function clearSession(): void {
  window.localStorage.removeItem(SESSION_KEY);
}

/** Only same-origin app paths are allowed as a post-login redirect. */
export function safeNextPath(value: string | null): string {
  if (!value || !value.startsWith("/") || value.startsWith("//")) return "/home";
  if (value.startsWith("/signin") || value.startsWith("/signup")) return "/home";
  return value;
}

async function authPost(path: string, body: unknown): Promise<AuthSession> {
  let response: Response;
  try {
    response = await fetch(`${API_BASE}${path}`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    });
  } catch (error) {
    throw new ApiError(
      0,
      `Cannot reach the OASIS backend at ${API_BASE}. Start it with uvicorn from the OASIS directory. (${
        error instanceof Error ? error.message : String(error)
      })`,
    );
  }

  const text = await response.text();
  let parsed: { detail?: unknown; token?: string; user?: AuthUser } = {};
  if (text) {
    try {
      parsed = JSON.parse(text);
    } catch {
      parsed = { detail: text.slice(0, 300) };
    }
  }

  if (!response.ok) {
    const detail = parsed.detail;
    throw new ApiError(
      response.status,
      typeof detail === "string" ? detail : "Could not complete that request.",
    );
  }

  if (!parsed.token || !parsed.user) {
    throw new ApiError(500, "The server did not return a session.");
  }

  const session: AuthSession = { token: parsed.token, user: parsed.user };
  writeSession(session);
  return session;
}

export function signUp(body: {
  full_name: string;
  email: string;
  password: string;
  account_type: AccountType;
  company_name?: string;
  admin_code?: string;
  invitation_token?: string;
}): Promise<AuthSession> {
  return authPost("/api/auth/signup", body);
}

export function signIn(body: { email: string; password: string }): Promise<AuthSession> {
  return authPost("/api/auth/signin", body);
}
