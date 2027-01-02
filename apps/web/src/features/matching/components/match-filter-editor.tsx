"use client";

import { useState } from "react";

import { Button } from "@/components/ui/button";
import type { ClusterFilters } from "@/features/jobs/api";
import { FilterFields } from "@/features/jobs/components/filter-form";
import { validateFilters } from "@/features/jobs/filter-schema";

import {
  useDeleteMatchFilter,
  useMatchFilter,
  usePutMatchFilter,
} from "../hooks";

/**
 * Editor for a finalized profile's persisted match filter. Loads the saved
 * filter, lets the user edit a local draft with the shared browse filter
 * controls, and saves (PUT) or clears (DELETE) it. Scoring starts with the first
 * save, so an untouched, empty filter can be saved too.
 */
export function MatchFilterEditor({ profileId }: { profileId: string }) {
  const filterQuery = useMatchFilter(profileId);
  const saveMutation = usePutMatchFilter(profileId);
  const clearMutation = useDeleteMatchFilter(profileId);
  const [draft, setDraft] = useState<ClusterFilters | null>(null);

  if (filterQuery.isPending) {
    return (
      <p className="text-sm text-muted-foreground">Loading match filter…</p>
    );
  }
  if (filterQuery.isError) {
    return (
      <p className="text-sm text-destructive">
        Could not load the match filter. Reload the page to try again.
      </p>
    );
  }

  const saved = filterQuery.data;
  const filters = draft ?? saved?.filters ?? {};
  const errors = validateFilters(filters);
  const isValid = !errors.salary && !errors.skills;
  const busy = saveMutation.isPending || clearMutation.isPending;

  return (
    <section
      aria-label="Match filter"
      className="space-y-4 rounded-md border p-4"
    >
      <div>
        <h3 className="font-semibold">Match filter</h3>
        <p className="text-sm text-muted-foreground">
          Only jobs matching this filter are scored against this profile.
          {saved === null
            ? " No jobs are scored until you save a filter. Save it empty to consider all jobs."
            : ""}
        </p>
      </div>
      <div className="space-y-6">
        <FilterFields filters={filters} errors={errors} onChange={setDraft} />
      </div>
      <div className="flex items-center gap-2">
        <Button
          disabled={!isValid || busy || (saved !== null && draft === null)}
          onClick={() =>
            saveMutation.mutate(filters, { onSuccess: () => setDraft(null) })
          }
        >
          {saveMutation.isPending ? "Saving…" : "Save filter"}
        </Button>
        <Button
          variant="outline"
          disabled={busy || (saved === null && draft === null)}
          onClick={() => {
            if (saved === null) setDraft(null);
            else
              clearMutation.mutate(undefined, {
                onSuccess: () => setDraft(null),
              });
          }}
        >
          {clearMutation.isPending ? "Clearing…" : "Clear filter"}
        </Button>
      </div>
      {(saveMutation.isError || clearMutation.isError) && (
        <p role="alert" className="text-sm text-destructive">
          Saving the match filter failed — please try again.
        </p>
      )}
    </section>
  );
}
