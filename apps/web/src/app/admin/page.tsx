import { Container } from "@/components/layout/container";
import { Header } from "@/components/layout/header";
import { PipelineDashboard } from "@/features/admin/components/pipeline-dashboard";

export const metadata = {
  title: "Pipeline dashboard · admin",
  robots: { index: false, follow: false },
};

export default function AdminPage() {
  return (
    <>
      <Header />
      <main className="flex-1">
        <Container className="py-6">
          <h1 className="mb-6 text-xl font-semibold">Pipeline dashboard</h1>
          <PipelineDashboard />
        </Container>
      </main>
    </>
  );
}
