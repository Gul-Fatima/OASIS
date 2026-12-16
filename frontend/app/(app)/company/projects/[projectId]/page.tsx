"use client";

import { useParams } from "next/navigation";

import { CompanyProjectDetail } from "@/components/company/CompanyProjectDetail";

export default function CompanyProjectRoute() {
  const params = useParams<{ projectId: string }>();
  return <CompanyProjectDetail projectId={params.projectId} />;
}
