"use client";

import { useParams } from "next/navigation";

import { ProjectDetail } from "@/components/individual/ProjectDetail";

export default function ProjectRoute() {
  const params = useParams<{ projectId: string }>();
  return <ProjectDetail projectId={params.projectId} />;
}
