import Link from "next/link";
import { Header } from "@/components/layout/header";
import { Footer } from "@/components/layout/footer";
import { Container } from "@/components/layout/container";
import { Button } from "@/components/ui/button";

export default function LandingPage() {
  return (
    <>
      <Header />
      <main className="flex-1">
        <Container className="py-20 max-w-2xl text-center">
          <h1 className="text-4xl font-semibold tracking-tight">
            Find the jobs that actually fit
          </h1>
          <p className="mt-4 text-muted-foreground">
            OpenCareerBazaar aggregates listings from multiple portals, removes the
            duplicates, and ranks what is left against your profile.
          </p>
          <div className="mt-8 flex flex-col sm:flex-row items-center justify-center gap-3">
            <Button asChild size="lg">
              <Link href="/auth/sign-up">Get started</Link>
            </Button>
            <Button asChild size="lg" variant="ghost">
              <Link href="/how-it-works">How it works</Link>
            </Button>
          </div>
        </Container>
      </main>
      <Footer />
    </>
  );
}
