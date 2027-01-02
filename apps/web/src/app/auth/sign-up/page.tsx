"use client";

import { Suspense } from "react";
import { SignUpForm } from "@/features/auth/components/sign-up-form";
import { Container } from "@/components/layout/container";
import { Header } from "@/components/layout/header";

export default function Page() {
  return (
    <>
      <Header />
      <main className="flex-1">
        <Container className="flex flex-col items-center py-20">
          <div className="w-full max-w-sm">
            <div className="mb-8 text-center">
              <h1 className="text-2xl font-bold">Create an account</h1>
              <p className="text-muted-foreground mt-2">
                Join OpenCareerBazaar to explore job opportunities
              </p>
            </div>
            <Suspense>
              <SignUpForm />
            </Suspense>
          </div>
        </Container>
      </main>
    </>
  );
}
