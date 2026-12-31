import Link from "next/link";
import { Container } from "@/components/layout/container";
import { Footer } from "@/components/layout/footer";
import { Header } from "@/components/layout/header";
import { MatchingOverview } from "@/features/admin/components/matching-overview";

export const metadata = {
  title: "Matching health · admin",
  robots: { index: false, follow: false },
};

export default function AdminMatchingPage() {
  return (
    <>
      <Header />
      <main className="flex-1">
        <Container className="py-6">
          <div className="mb-6 flex items-center justify-between gap-4">
            <h1 className="text-2xl font-semibold">Matching health</h1>
            <Link
              href="/admin"
              className="text-sm text-muted-foreground hover:text-foreground"
            >
              Pipeline dashboard
            </Link>
          </div>
          <MatchingOverview />
        </Container>
      </main>
      <Footer />
    </>
  );
}
