import { ClusterDetailOverlay } from "@/features/jobs/components/cluster-detail-overlay";

export default async function InterceptedClusterDetail({
  params,
}: {
  params: Promise<{ id: string }>;
}) {
  const { id } = await params;
  return <ClusterDetailOverlay id={id} />;
}
