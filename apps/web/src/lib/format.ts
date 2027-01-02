export function formatSalary(
  min: string | number | null,
  max: string | number | null,
  currency: string | null,
  period: string | null,
): string | null {
  if (min == null && max == null) return null;
  const sym = currencySymbol(currency);
  const lo = min != null ? `${sym}${compact(Number(min))}` : "";
  const hi = max != null ? `${sym}${compact(Number(max))}` : "";
  const range = lo && hi ? `${lo} – ${hi}` : lo || hi;
  return period ? `${range} / ${periodShort(period)}` : range;
}

function compact(n: number): string {
  if (n >= 1_000_000)
    return `${(n / 1_000_000).toFixed(1).replace(/\.0$/, "")}M`;
  if (n >= 1_000) return `${Math.round(n / 1_000)}k`;
  return n.toString();
}

function currencySymbol(c: string | null): string {
  if (!c) return "";
  return (
    ({ EUR: "€", USD: "$", GBP: "£", CAD: "CA$", CHF: "CHF " } as const)[
      c.toUpperCase() as "EUR" | "USD" | "GBP" | "CAD" | "CHF"
    ] ?? `${c} `
  );
}

function periodShort(p: string): string {
  return (
    (
      {
        yearly: "yr",
        monthly: "mo",
        weekly: "wk",
        daily: "d",
        hourly: "h",
      } as Record<string, string>
    )[p] ?? p
  );
}

export function absoluteDate(iso: string | null): string | null {
  if (!iso) return null;
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return null;
  return date.toLocaleDateString("en-US", {
    year: "numeric",
    month: "short",
    day: "numeric",
  });
}

export function relativeTime(iso: string | null): string | null {
  if (!iso) return null;
  const then = new Date(iso).getTime();
  const diff = Date.now() - then;
  const sec = Math.round(diff / 1000);
  if (sec < 60) return `${sec}s ago`;
  const min = Math.round(sec / 60);
  if (min < 60) return `${min}m ago`;
  const hr = Math.round(min / 60);
  if (hr < 24) return `${hr}h ago`;
  const days = Math.round(hr / 24);
  if (days < 30) return `${days}d ago`;
  const months = Math.round(days / 30);
  if (months < 12) return `${months}mo ago`;
  const years = Math.round(months / 12);
  return `${years}y ago`;
}
