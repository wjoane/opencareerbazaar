"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { Button } from "@/components/ui/button";
import {
  Sheet,
  SheetContent,
  SheetTitle,
  SheetTrigger,
} from "@/components/ui/sheet";
import { Container } from "./container";
import { Menu } from "lucide-react";
import { useCurrentUser } from "@/features/auth/hooks";
import { HeaderUserMenu } from "./header-user-menu";

const NAV = [
  { href: "/about", label: "About" },
  { href: "/how-it-works", label: "How it works" },
  { href: "/faq", label: "FAQ" },
];

/** Navigation link that marks itself when its section is on screen. */
function NavLink({
  href,
  label,
  className,
}: {
  href: string;
  label: string;
  className: string;
}) {
  const pathname = usePathname();
  const active = pathname === href || pathname?.startsWith(`${href}/`);
  return (
    <Link
      href={href}
      aria-current={active ? "page" : undefined}
      className={className}
    >
      {label}
    </Link>
  );
}

export function Header() {
  const { data: user, isPending } = useCurrentUser();

  const navWithAuth = user
    ? [
        { href: "/jobs", label: "Jobs" },
        { href: "/profile", label: "Profile" },
        { href: "/matches", label: "Matches" },
        ...NAV,
        ...(user.role === "admin" ? [{ href: "/admin", label: "Admin" }] : []),
      ]
    : NAV;

  return (
    <header className="sticky top-0 z-40 border-b bg-background/95 backdrop-blur supports-[backdrop-filter]:bg-background/80">
      <Container className="flex h-14 items-center justify-between gap-4">
        <Link href="/" className="font-semibold text-base">
          OpenCareer<span className="text-primary">Bazaar</span>
        </Link>
        <nav className="hidden md:flex items-center gap-6 text-sm">
          {navWithAuth.map((n) => (
            <NavLink
              key={n.href}
              {...n}
              className="text-muted-foreground hover:text-foreground aria-[current]:font-medium aria-[current]:text-foreground"
            />
          ))}
        </nav>
        <div className="hidden md:flex items-center gap-2">
          {!user && !isPending && (
            <>
              <Button asChild variant="ghost" size="sm">
                <Link href="/auth/sign-in">Sign in</Link>
              </Button>
              <Button asChild size="sm">
                <Link href="/auth/sign-up">Sign up</Link>
              </Button>
            </>
          )}
          {user && <HeaderUserMenu user={user} />}
        </div>
        <Sheet>
          <SheetTrigger asChild className="md:hidden">
            <Button variant="ghost" size="icon" aria-label="Open menu">
              <Menu className="h-5 w-5" />
            </Button>
          </SheetTrigger>
          <SheetContent side="right" aria-describedby={undefined}>
            <SheetTitle className="sr-only">Menu</SheetTitle>
            <nav className="flex flex-col gap-3 mt-6 text-base">
              {navWithAuth.map((n) => (
                <NavLink
                  key={n.href}
                  {...n}
                  className="aria-[current]:font-semibold"
                />
              ))}
              {!user && !isPending && (
                <>
                  <hr className="my-2" />
                  <Link href="/auth/sign-in">Sign in</Link>
                  <Link href="/auth/sign-up">Sign up</Link>
                </>
              )}
              {user && (
                <>
                  <hr className="my-2" />
                  <HeaderUserMenu user={user} />
                </>
              )}
            </nav>
          </SheetContent>
        </Sheet>
      </Container>
    </header>
  );
}
