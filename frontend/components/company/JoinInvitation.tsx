"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { useRouter } from "next/navigation";

import { Alert, Spinner } from "@/components/ui";
import { companyPost, setCompanyOrganizationId } from "@/lib/companyApi";
import { readSession } from "@/lib/auth";

export function JoinInvitation() {
  const router = useRouter();
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    const token = new URLSearchParams(window.location.search).get("token");
    if (!token) {
      setError("This invitation link is missing its token.");
      return;
    }
    if (!readSession()?.token) {
      const signup = new URL("/signup", window.location.origin);
      signup.searchParams.set("invitation_token", token);
      router.replace(`${signup.pathname}${signup.search}`);
      return;
    }
    let active = true;
    void companyPost<{ organization_id: string; organization_name: string }>("/invitations/accept?token=" + encodeURIComponent(token))
      .then((result) => {
        if (active) {
          setCompanyOrganizationId(result.organization_id);
          router.replace(`/home?joined=${encodeURIComponent(result.organization_name)}`);
        }
      })
      .catch((caught: unknown) => {
        if (active) setError(caught instanceof Error ? caught.message : String(caught));
      });
    return () => { active = false; };
  }, [router]);

  return (
    <div className="mx-auto max-w-xl rounded-2xl border border-line bg-surface p-6">
      {error ? <><Alert tone="danger" title="Could not accept invitation">{error}</Alert><Link className="mt-4 inline-block text-sm text-accent hover:underline" href="/signin">Sign in and try again</Link></> : <div className="py-6 text-center"><Spinner label="Checking your invitation…" /></div>}
    </div>
  );
}
