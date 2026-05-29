import { Container } from "./layout/container";
import { Header } from "./layout/header";
import { Footer } from "./layout/footer";

export function StubContent({ title, body }: { title: string; body: string }) {
  return (
    <>
      <Header />
      <main className="flex-1">
        <Container className="py-12 max-w-2xl">
          <h1 className="text-2xl font-semibold mb-4">{title}</h1>
          <p className="text-muted-foreground">{body}</p>
        </Container>
      </main>
      <Footer />
    </>
  );
}
