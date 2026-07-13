import { Badge } from "@/components/ui/badge";
import { cn } from "@/lib/utils";

/**
 * The overall match score rendered to two decimals. The API serializes the
 * `NUMERIC(4,3)` as a decimal string, so it is parsed here at the render edge.
 */
export function ScoreBadge({
  score,
  className,
}: {
  score: string;
  className?: string;
}) {
  const value = Number(score);
  const label = Number.isNaN(value) ? "—" : value.toFixed(2);
  return (
    <Badge
      className={cn("tabular-nums font-semibold", className)}
      aria-label={`Match score ${label}`}
    >
      {label}
    </Badge>
  );
}
