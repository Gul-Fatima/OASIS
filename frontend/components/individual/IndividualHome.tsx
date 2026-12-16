"use client";

import { useEffect, useState } from "react";

import { IndividualDashboard } from "@/components/individual/IndividualDashboard";
import { LauncherView } from "@/components/workspace/LauncherView";
import { CompanyDashboard } from "@/components/company/CompanyDashboard";
import { readSession } from "@/lib/auth";

export function IndividualHome() {
  const [accountType, setAccountType] = useState<string | null>(null);

  useEffect(() => {
    setAccountType(readSession()?.user.account_type ?? "individual");
  }, []);

  if (!accountType) {
    return (
      <div className="rounded-xl border border-line bg-surface px-5 py-8 text-center text-sm text-muted">
        Loading your workspace…
      </div>
    );
  }

  if (accountType === "individual") return <IndividualDashboard />;
  if (accountType === "company") return <CompanyDashboard />;
  return <LauncherView />;
}
