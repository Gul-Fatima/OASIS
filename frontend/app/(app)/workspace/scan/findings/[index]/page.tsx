import { notFound } from "next/navigation";

import { FindingDetailView } from "@/components/workspace/ScanFindingsView";

export default async function FindingPage({ params }: { params: Promise<{ index: string }> }) {
  const { index } = await params;
  const parsed = Number(index);
  if (!Number.isInteger(parsed) || parsed < 0) notFound();
  return <FindingDetailView index={parsed} />;
}
