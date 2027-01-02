import { SUBSCORE_DIMENSIONS, type MatchSubscores } from "../api";

const DIMENSION_LABELS: Record<(typeof SUBSCORE_DIMENSIONS)[number], string> = {
  skills: "Skills",
  experience: "Experience",
  languages: "Languages",
  location_remote: "Location / remote",
  education: "Education",
  salary_fit: "Salary fit",
};

/**
 * The six per-dimension subscores as labelled bars, with the model's rationale
 * beneath. A dimension the scorer left unset renders "n/a" instead of a bar;
 * when the whole `subscores` object is null only the rationale (if any) shows.
 */
export function ScoreBreakdown({
  subscores,
  rationale,
}: {
  subscores: MatchSubscores | null;
  rationale: string | null;
}) {
  return (
    <div className="space-y-3">
      {subscores ? (
        <dl className="grid grid-cols-1 gap-x-6 gap-y-2 sm:grid-cols-2">
          {SUBSCORE_DIMENSIONS.map((dimension) => (
            <SubscoreBar
              key={dimension}
              label={DIMENSION_LABELS[dimension]}
              value={subscores[dimension] ?? null}
            />
          ))}
        </dl>
      ) : null}
      {rationale ? (
        <p className="text-sm text-muted-foreground">{rationale}</p>
      ) : null}
    </div>
  );
}

function SubscoreBar({
  label,
  value,
}: {
  label: string;
  value: number | null;
}) {
  const pct = value === null ? 0 : Math.round(value * 100);
  return (
    <div className="flex items-center gap-2 text-xs">
      <dt className="w-28 shrink-0 text-muted-foreground">{label}</dt>
      <dd className="flex flex-1 items-center gap-2">
        <div
          className="h-1.5 flex-1 overflow-hidden rounded-full bg-muted"
          role="presentation"
        >
          {value !== null ? (
            <div
              className="h-full rounded-full bg-primary"
              style={{ width: `${pct}%` }}
            />
          ) : null}
        </div>
        <span className="w-8 shrink-0 text-right tabular-nums text-muted-foreground">
          {value === null ? "n/a" : value.toFixed(2)}
        </span>
      </dd>
    </div>
  );
}
