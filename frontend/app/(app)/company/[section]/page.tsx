"use client";

import { useParams } from "next/navigation";

import { CompanyWorkspace } from "@/components/company/CompanyWorkspace";

const SECTIONS = ["projects", "team", "analytics", "ci", "reports", "settings"] as const;

export default function CompanySectionRoute() {
  const params = useParams<{ section: string }>();
  const section = SECTIONS.find((item) => item === params.section);
  if (!section) return <p className="text-sm text-muted">Company workspace section not found.</p>;
  return <CompanyWorkspace section={section} />;
}
