import { Container } from "@/components/layout/container";
import { Footer } from "@/components/layout/footer";
import { Header } from "@/components/layout/header";
import { MatchesView } from "@/features/matching/components/matches-view";

export const dynamic = "force-dynamic";

export const metadata = {
  title: "Your matches · OpenCareerBazaar",
  robots: { index: false, follow: false },
};

export default function MatchesPage() {
  return (
    <>
      <Header />
      <main className="flex-1">
        <Container className="py-6">
          <h1 className="mb-6 text-2xl font-semibold">Your matches</h1>
          <MatchesView />
        </Container>
      </main>
      <Footer />
    </>
  );
}
