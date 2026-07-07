"use client";

import { SignUpForm } from "@/features/auth/components/sign-up-form";
import { Container } from "@/components/layout/container";

export default function Page() {
  return (
    <Container className="flex flex-col items-center justify-center min-h-screen py-20">
      <div className="w-full max-w-sm">
        <div className="mb-8 text-center">
          <h1 className="text-2xl font-bold">Create an account</h1>
          <p className="text-muted-foreground mt-2">
            Join jobfitengine to explore job opportunities
          </p>
        </div>
        <SignUpForm />
      </div>
    </Container>
  );
}
