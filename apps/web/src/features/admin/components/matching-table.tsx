import type { MatchLastTraining, MatchProfileOverview } from "../api";

function formatWhen(value: string | null): string {
  if (!value) return "—";
  return new Date(value).toLocaleString();
}

function formatMetric(value: string | null): string {
  if (value === null) return "—";
  const parsed = Number(value);
  return Number.isNaN(parsed) ? value : parsed.toFixed(3);
}

/** Outcome of the latest training; a rejection without a score is a failed run. */
function LastTraining({ training }: { training: MatchLastTraining | null }) {
  if (!training) return <span className="text-muted-foreground">—</span>;
  const { status, holdout_r2 } = training;
  const outcome =
    status === "rejected"
      ? holdout_r2 === null
        ? "failed"
        : `rejected (R² ${formatMetric(holdout_r2)})`
      : status === "candidate"
        ? "running"
        : "succeeded";
  return (
    <span className={status === "rejected" ? "text-destructive" : undefined}>
      {outcome} · {formatWhen(training.at)}
    </span>
  );
}

/**
 * One row per finalized profile answering "is the matching loop healthy?":
 * label supply by source, open-outbox depth, the active model's holdout
 * metrics, pending drift against the shared threshold, and the last trickle.
 */
export function MatchingTable({
  profiles,
  driftMinLabels,
}: {
  profiles: MatchProfileOverview[];
  driftMinLabels: number;
}) {
  if (profiles.length === 0) {
    return (
      <p className="py-8 text-center text-sm text-muted-foreground">
        No finalized profiles yet.
      </p>
    );
  }
  return (
    <div className="overflow-x-auto rounded-lg border">
      <table className="w-full text-sm">
        <thead>
          <tr className="border-b bg-muted/50 text-left text-xs text-muted-foreground">
            <th className="px-3 py-2 font-medium">Profile</th>
            <th className="px-3 py-2 text-right font-medium">
              Labels (llm / model / fb)
            </th>
            <th className="px-3 py-2 text-right font-medium">
              Outbox (q / prog / fail)
            </th>
            <th className="px-3 py-2 font-medium">Active model</th>
            <th className="px-3 py-2 text-right font-medium">
              Holdout MAE / R²
            </th>
            <th className="px-3 py-2 text-right font-medium">Model labels</th>
            <th className="px-3 py-2 font-medium">Last training</th>
            <th className="px-3 py-2 text-right font-medium">Pending drift</th>
            <th className="px-3 py-2 font-medium">Last trickle</th>
          </tr>
        </thead>
        <tbody>
          {profiles.map((row) => {
            const drifted = row.pending_drift_count >= driftMinLabels;
            return (
              <tr key={row.profile_id} className="border-b last:border-b-0">
                <td className="px-3 py-2 whitespace-nowrap font-medium">
                  {row.profile_name}
                </td>
                <td className="px-3 py-2 text-right tabular-nums">
                  {row.label_counts.llm} / {row.label_counts.model} /{" "}
                  {row.label_counts.feedback}
                </td>
                <td className="px-3 py-2 text-right tabular-nums">
                  {row.outbox_depth.queued} / {row.outbox_depth.in_progress} /{" "}
                  {row.outbox_depth.failed}
                </td>
                <td className="px-3 py-2">
                  {row.active_model ? (
                    <span
                      title={`Trained ${formatWhen(row.active_model.trained_at)}`}
                    >
                      {row.active_model.extractor}
                    </span>
                  ) : (
                    <span className="text-muted-foreground">none</span>
                  )}
                </td>
                <td className="px-3 py-2 text-right tabular-nums">
                  {row.active_model
                    ? `${formatMetric(row.active_model.holdout_mae)} / ${formatMetric(row.active_model.holdout_r2)}`
                    : "—"}
                </td>
                <td className="px-3 py-2 text-right tabular-nums">
                  {row.active_model ? row.active_model.label_count : "—"}
                </td>
                <td className="px-3 py-2 whitespace-nowrap">
                  <LastTraining training={row.last_training} />
                </td>
                <td
                  className={`px-3 py-2 text-right tabular-nums ${drifted ? "font-semibold text-destructive" : ""}`}
                >
                  {row.pending_drift_count} / {driftMinLabels}
                </td>
                <td className="px-3 py-2 whitespace-nowrap text-muted-foreground">
                  {formatWhen(row.last_trickle_run_at)}
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}
