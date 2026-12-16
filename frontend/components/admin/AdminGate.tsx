"use client";

import { useRouter } from "next/navigation";
import { useEffect, useState, type ReactNode } from "react";

import { Alert, Spinner } from "@/components/ui";
import { clearSession, readSession } from "@/lib/auth";
import { adminGet } from "@/lib/adminApi";
import { ApiError } from "@/lib/api";

type AdminSettings = {
  administrator: { full_name: string; email: string };
};

export function AdminGate({ children }: { children: ReactNode }) {
  const router = useRouter();
  const [allowed, setAllowed] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let active = true;
    if (!readSession()) {
      router.replace("/signin?next=%2Fadmin");
      return () => {
        active = false;
      };
    }

    void adminGet<AdminSettings>("/api/admin/settings")
      .then(() => {
        if (active) setAllowed(true);
      })
      .catch((cause: unknown) => {
        if (!active) return;
        if (cause instanceof ApiError && cause.status === 401) {
          clearSession();
          router.replace("/signin?next=%2Fadmin");
          return;
        }
        if (cause instanceof ApiError && cause.status === 403) {
          router.replace("/home");
          return;
        }
        setError(cause instanceof Error ? cause.message : "Could not verify administrator access.");
      });

    return () => {
      active = false;
    };
  }, [router]);

  if (error) {
    return (
      <main className="mx-auto flex min-h-screen max-w-3xl items-center px-6">
        <Alert tone="danger" title="Admin access unavailable">{error}</Alert>
      </main>
    );
  }
  if (!allowed) {
    return (
      <main className="flex min-h-screen items-center justify-center">
        <Spinner label="Verifying administrator access…" />
      </main>
    );
  }
  return children;
}
