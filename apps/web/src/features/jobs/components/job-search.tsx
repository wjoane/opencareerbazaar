"use client";
import { useQuery } from "@tanstack/react-query";
import { Search } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { listClusterPortals, type ClusterFilters } from "../api";
import { MultiSelect } from "./primary-filter-bar";

const MAX_QUERY_LENGTH = 200;

/** Keyword search and portal filter above the job list. */
export function JobSearch({
  filters,
  onChange,
}: {
  filters: ClusterFilters;
  onChange: (next: ClusterFilters) => void;
}) {
  const portals = useQuery({
    queryKey: ["cluster-portals"],
    queryFn: listClusterPortals,
  });

  return (
    <div className="mb-4 flex flex-wrap items-center gap-2">
      <form
        role="search"
        className="flex w-full items-center gap-2 sm:max-w-md"
        onSubmit={(event) => {
          event.preventDefault();
          const q = String(new FormData(event.currentTarget).get("q")).trim();
          onChange({ ...filters, q: q || undefined });
        }}
      >
        <Input
          key={filters.q}
          name="q"
          type="search"
          aria-label="Search jobs"
          placeholder="Search title and description"
          maxLength={MAX_QUERY_LENGTH}
          defaultValue={filters.q}
        />
        <Button type="submit" variant="outline" size="icon" aria-label="Search">
          <Search className="h-4 w-4" />
        </Button>
      </form>
      <MultiSelect
        label="Portal"
        options={(portals.data?.portals ?? []).map((p) => ({
          value: p.portal_id,
          label: p.portal_name,
        }))}
        value={filters.portal_ids ?? []}
        onChange={(ids) =>
          onChange({ ...filters, portal_ids: ids.length ? ids : undefined })
        }
      />
    </div>
  );
}
