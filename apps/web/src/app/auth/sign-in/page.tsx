"use client";

import { SignInForm } from "@/features/auth/components/sign-in-form";
import { Container } from "@/components/layout/container";

export default function Page() {
  return (
    <Container className="flex flex-col items-center justify-center min-h-screen py-20">
      <div className="w-full max-w-sm">
        <div className="mb-8 text-center">
          <h1 className="text-2xl font-bold">Sign in</h1>
          <p className="text-muted-foreground mt-2">
            Enter your credentials to access jobfitengine
          </p>
        </div>
        <SignInForm />
      </div>
    </Container>
  );
}
