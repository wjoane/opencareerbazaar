import Link from "next/link";
import { Container } from "./container";

const PRODUCT = [
  ["About", "/about"],
  ["How it works", "/how-it-works"],
  ["FAQ", "/faq"],
  ["For employers", "/for-employers"],
] as const;
const LEGAL = [
  ["Privacy", "/privacy"],
  ["Terms", "/terms"],
  ["Cookies", "/cookies"],
  ["Contact", "/contact"],
] as const;

export function Footer() {
  return (
    <footer className="border-t mt-12 py-8 text-sm text-muted-foreground">
      <Container className="grid gap-8 sm:grid-cols-2 lg:grid-cols-3">
        <Column title="Product" links={PRODUCT} />
        <Column title="Legal" links={LEGAL} />
        <div>
          <h4 className="font-semibold text-foreground mb-3">
            OpenCareerBazaar
          </h4>
          <p>The open-source job market that finds the jobs that fit you.</p>
          <p className="mt-4">© {new Date().getFullYear()} OpenCareerBazaar</p>
        </div>
      </Container>
    </footer>
  );
}

function Column({
  title,
  links,
}: {
  title: string;
  links: readonly (readonly [string, string])[];
}) {
  return (
    <div>
      <h4 className="font-semibold text-foreground mb-3">{title}</h4>
      <ul className="space-y-2">
        {links.map(([label, href]) => (
          <li key={href}>
            <Link href={href} className="hover:text-foreground">
              {label}
            </Link>
          </li>
        ))}
      </ul>
    </div>
  );
}
