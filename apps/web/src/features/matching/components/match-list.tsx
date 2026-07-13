import { Separator } from "@/components/ui/separator";
import type { MatchItem } from "../api";
import { MatchRow } from "./match-row";

/**
 * The scored matches partitioned around the display threshold: rows at or above
 * it first, then a labelled divider, then the below-threshold rows. The API
 * returns items ordered by score, so each section stays internally sorted.
 */
export function MatchList({
  profileId,
  threshold,
  items,
}: {
  profileId: string;
  threshold: number;
  items: MatchItem[];
}) {
  const above = items.filter((item) => Number(item.score) >= threshold);
  const below = items.filter((item) => Number(item.score) < threshold);

  if (items.length === 0) {
    return (
      <p className="py-16 text-center text-muted-foreground">
        No scored matches yet for this profile.
      </p>
    );
  }

  return (
    <div className="space-y-6">
      <section aria-label="Matches above threshold">
        {above.length === 0 ? (
          <p className="text-sm text-muted-foreground">
            No matches at or above {threshold.toFixed(2)}.
          </p>
        ) : (
          <MatchRows profileId={profileId} items={above} />
        )}
      </section>
      {below.length > 0 ? (
        <>
          <div className="flex items-center gap-3" role="separator">
            <Separator className="flex-1" />
            <span className="shrink-0 text-xs uppercase tracking-wide text-muted-foreground">
              Below threshold ({threshold.toFixed(2)})
            </span>
            <Separator className="flex-1" />
          </div>
          <section aria-label="Matches below threshold">
            <MatchRows profileId={profileId} items={below} />
          </section>
        </>
      ) : null}
    </div>
  );
}

function MatchRows({
  profileId,
  items,
}: {
  profileId: string;
  items: MatchItem[];
}) {
  return (
    <ul className="space-y-3 sm:space-y-4">
      {items.map((item) => (
        <li key={item.id}>
          <MatchRow profileId={profileId} match={item} />
        </li>
      ))}
    </ul>
  );
}
