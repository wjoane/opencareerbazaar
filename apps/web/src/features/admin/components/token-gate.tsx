"use client";
import { useState, type ReactNode } from "react";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";

const STORAGE_KEY = "jfe-admin-token";

export function useAdminToken(): [string | null, (token: string | null) => void] {
  const [token, setTokenState] = useState<string | null>(() => {
    if (typeof window === "undefined") return null;
    return window.sessionStorage.getItem(STORAGE_KEY);
  });
  const setToken = (next: string | null) => {
    if (next) window.sessionStorage.setItem(STORAGE_KEY, next);
    else window.sessionStorage.removeItem(STORAGE_KEY);
    setTokenState(next);
  };
  return [token, setToken];
}

export function TokenGate({
  token,
  onSubmit,
  children,
}: {
  token: string | null;
  onSubmit: (token: string) => void;
  children: ReactNode;
}) {
  const [draft, setDraft] = useState("");
  if (token) return <>{children}</>;
  return (
    <form
      className="mx-auto flex max-w-sm flex-col gap-3 py-16"
      onSubmit={(e) => {
        e.preventDefault();
        if (draft.trim()) onSubmit(draft.trim());
      }}
    >
      <h1 className="text-lg font-semibold">Admin access</h1>
      <p className="text-sm text-muted-foreground">
        Enter the admin API token to view the pipeline dashboard.
      </p>
      <Label htmlFor="admin-token">Admin token</Label>
      <Input
        id="admin-token"
        type="password"
        autoComplete="off"
        value={draft}
        onChange={(e) => setDraft(e.target.value)}
      />
      <Button type="submit" disabled={!draft.trim()}>
        Unlock
      </Button>
    </form>
  );
}
