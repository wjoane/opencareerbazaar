import { Header } from "@/components/layout/header";
import { Footer } from "@/components/layout/footer";
import { ClusterDetail } from "@/features/jobs/components/cluster-detail";

export default async function ClusterDetailPage({
  params,
}: {
  params: Promise<{ id: string }>;
}) {
  const { id } = await params;
  return (
    <>
      <Header />
      <main className="flex-1">
        <ClusterDetail id={id} withBack />
      </main>
      <Footer />
    </>
  );
}
