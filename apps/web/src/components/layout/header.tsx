import Link from "next/link";
import { Button } from "@/components/ui/button";
import { Sheet, SheetContent, SheetTrigger } from "@/components/ui/sheet";
import { Container } from "./container";
import { Menu } from "lucide-react";

const NAV = [
  { href: "/profile", label: "Profile" },
  { href: "/about", label: "About" },
  { href: "/how-it-works", label: "How it works" },
  { href: "/faq", label: "FAQ" },
];

export function Header() {
  return (
    <header className="sticky top-0 z-40 border-b bg-background/95 backdrop-blur supports-[backdrop-filter]:bg-background/80">
      <Container className="flex h-14 items-center justify-between gap-4">
        <Link href="/" className="font-semibold text-base">
          jobfit<span className="text-primary">engine</span>
        </Link>
        <nav className="hidden md:flex items-center gap-6 text-sm">
          {NAV.map((n) => (
            <Link key={n.href} href={n.href} className="text-muted-foreground hover:text-foreground">
              {n.label}
            </Link>
          ))}
        </nav>
        <div className="hidden md:flex items-center gap-2">
          <Button asChild variant="ghost" size="sm"><Link href="/auth/sign-in">Sign in</Link></Button>
          <Button asChild size="sm"><Link href="/auth/sign-up">Sign up</Link></Button>
        </div>
        <Sheet>
          <SheetTrigger asChild className="md:hidden">
            <Button variant="ghost" size="icon" aria-label="Open menu"><Menu className="h-5 w-5" /></Button>
          </SheetTrigger>
          <SheetContent side="right">
            <nav className="flex flex-col gap-3 mt-6 text-base">
              {NAV.map((n) => <Link key={n.href} href={n.href}>{n.label}</Link>)}
              <hr className="my-2" />
              <Link href="/auth/sign-in">Sign in</Link>
              <Link href="/auth/sign-up">Sign up</Link>
            </nav>
          </SheetContent>
        </Sheet>
      </Container>
    </header>
  );
}
