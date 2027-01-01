"use client";
import { Button } from "@/components/ui/button";
import {
  ChevronFirst,
  ChevronLast,
  ChevronLeft,
  ChevronRight,
} from "lucide-react";
import { cn } from "@/lib/utils";

export function computePageItems(
  current: number,
  total: number,
): (number | "…")[] {
  if (total <= 7) return Array.from({ length: total }, (_, i) => i + 1);
  const items: (number | "…")[] = [];
  const nearStart = current < 4;
  const nearEnd = current > total - 3;
  items.push(1);
  if (nearStart) {
    for (let i = 2; i <= Math.min(current + 2, total - 1); i++) items.push(i);
    if (current + 2 < total - 1) items.push("…");
  } else if (nearEnd) {
    items.push("…");
    for (let i = Math.max(current - 2, 2); i <= total - 1; i++) items.push(i);
  } else {
    items.push("…");
    for (let i = current - 1; i <= current + 1; i++) items.push(i);
    items.push("…");
  }
  items.push(total);
  return items;
}

export function PaginationBar({
  current,
  total,
  onChange,
  compact,
}: {
  current: number;
  total: number;
  onChange: (p: number) => void;
  compact?: boolean;
}) {
  if (total <= 1) return null;
  if (compact) {
    return (
      <div className="flex items-center justify-center gap-3 py-4">
        <Button
          variant="outline"
          size="icon"
          aria-label="prev page"
          disabled={current === 1}
          onClick={() => onChange(current - 1)}
        >
          <ChevronLeft />
        </Button>
        <span className="text-sm">
          {current} / {total}
        </span>
        <Button
          variant="outline"
          size="icon"
          aria-label="next page"
          disabled={current === total}
          onClick={() => onChange(current + 1)}
        >
          <ChevronRight />
        </Button>
      </div>
    );
  }
  const items = computePageItems(current, total);
  return (
    <div className="flex items-center justify-center gap-1 py-6">
      <Button
        variant="outline"
        size="icon"
        aria-label="first"
        disabled={current === 1}
        onClick={() => onChange(1)}
      >
        <ChevronFirst />
      </Button>
      <Button
        variant="outline"
        size="icon"
        aria-label="prev"
        disabled={current === 1}
        onClick={() => onChange(current - 1)}
      >
        <ChevronLeft />
      </Button>
      {items.map((it, idx) =>
        it === "…" ? (
          <span key={`e-${idx}`} className="px-2 text-muted-foreground">
            …
          </span>
        ) : (
          <Button
            key={it}
            size="sm"
            variant={it === current ? "default" : "ghost"}
            aria-current={it === current ? "page" : undefined}
            onClick={() => onChange(it)}
            className={cn("min-w-9")}
          >
            {it}
          </Button>
        ),
      )}
      <Button
        variant="outline"
        size="icon"
        aria-label="next"
        disabled={current === total}
        onClick={() => onChange(current + 1)}
      >
        <ChevronRight />
      </Button>
      <Button
        variant="outline"
        size="icon"
        aria-label="last"
        disabled={current === total}
        onClick={() => onChange(total)}
      >
        <ChevronLast />
      </Button>
    </div>
  );
}
