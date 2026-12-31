"use client";

import Link from "next/link";

import { useLogout } from "@/features/auth/hooks";
import type { MeResponse } from "@/features/auth/api";
import { Button } from "@/components/ui/button";

export function HeaderUserMenu({ user }: { user: MeResponse }) {
  const logout = useLogout();

  const displayText = user.display_name || user.email;

  return (
    <div className="flex items-center gap-3">
      <Link
        href="/account"
        title="Account settings"
        className="text-sm text-muted-foreground hover:text-foreground"
      >
        {displayText}
      </Link>
      <Button
        variant="ghost"
        size="sm"
        onClick={() => logout.mutate()}
        disabled={logout.isPending}
      >
        {logout.isPending ? "Signing out..." : "Sign out"}
      </Button>
    </div>
  );
}
