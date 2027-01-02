"use client";

import { Suspense } from "react";
import { SignInForm } from "@/features/auth/components/sign-in-form";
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
              <h1 className="text-2xl font-bold">Sign in</h1>
              <p className="text-muted-foreground mt-2">
                Enter your credentials to access OpenCareerBazaar
              </p>
            </div>
            <Suspense>
              <SignInForm />
            </Suspense>
          </div>
        </Container>
      </main>
    </>
  );
}
