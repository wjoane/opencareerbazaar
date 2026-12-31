import Link from "next/link";

import { Container } from "@/components/layout/container";
import { Footer } from "@/components/layout/footer";
import { Header } from "@/components/layout/header";
import { Button } from "@/components/ui/button";

export default function NotFound() {
  return (
    <>
      <Header />
      <main className="flex-1">
        <Container className="py-20 text-center">
          <h1 className="text-2xl font-semibold">Page not found</h1>
          <p className="mt-2 text-muted-foreground">
            This page does not exist or has moved.
          </p>
          <Button asChild className="mt-6">
            <Link href="/">Go to the home page</Link>
          </Button>
        </Container>
      </main>
      <Footer />
    </>
  );
}
