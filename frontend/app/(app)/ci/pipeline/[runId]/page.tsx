import { CiPipelineView } from "@/components/ci/CiPipelineView";

export default function CiPipelinePage({
  params,
}: {
  params: { runId: string };
}) {
  return <CiPipelineView runId={params.runId} />;
}
