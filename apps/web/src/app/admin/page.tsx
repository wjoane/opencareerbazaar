import Link from "next/link";
import { Container } from "@/components/layout/container";
import { Footer } from "@/components/layout/footer";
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
          <div className="mb-6 flex items-center justify-between gap-4">
            <h1 className="text-2xl font-semibold">Pipeline dashboard</h1>
            <Link
              href="/admin/matching"
              className="text-sm text-muted-foreground hover:text-foreground"
            >
              Matching health
            </Link>
          </div>
          <PipelineDashboard />
        </Container>
      </main>
      <Footer />
    </>
  );
}
