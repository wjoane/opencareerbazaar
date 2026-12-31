import { Container } from "@/components/layout/container";
import { Footer } from "@/components/layout/footer";
import { Header } from "@/components/layout/header";
import { ChangePasswordForm } from "@/features/auth/components/change-password-form";

export const metadata = {
  title: "Your account · jobfitengine.com",
  robots: { index: false, follow: false },
};

export default function AccountPage() {
  return (
    <>
      <Header />
      <main className="flex-1">
        <Container className="py-6">
          <h1 className="mb-6 text-2xl font-semibold">Your account</h1>
          <ChangePasswordForm />
        </Container>
      </main>
      <Footer />
    </>
  );
}
