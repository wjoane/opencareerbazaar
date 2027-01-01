"use client";
import { useQuery, keepPreviousData } from "@tanstack/react-query";
import { useRouter, useSearchParams } from "next/navigation";
import { useMemo, useState } from "react";
import { Skeleton } from "@/components/ui/skeleton";
import { Button } from "@/components/ui/button";
import { Container } from "@/components/layout/container";
import { ClusterRow } from "./cluster-row";
import { JobSearch } from "./job-search";
import { PaginationBar } from "./pagination-bar";
import { PrimaryFilterBar } from "./primary-filter-bar";
import { AdvancedFiltersSheet } from "./advanced-filters-sheet";
import { ActiveFilters } from "./active-filters";
import { searchClusters } from "../api";
import { useIsMobile } from "@/lib/use-is-mobile";
import {
  parseSearchParams,
  toSearchParams,
  toApiRequest,
  type FilterState,
} from "../filter-schema";

const PAGE_SIZE = 20;

export function ClusterList() {
  const router = useRouter();
  const sp = useSearchParams();
  const state = useMemo(() => {
    try {
      return parseSearchParams(
        sp ? new URLSearchParams(sp.toString()) : new URLSearchParams(),
      );
    } catch {
      return {
        filters: {},
        sort: { field: "posted_at" as const, direction: "desc" as const },
        page: 1,
      };
    }
  }, [sp]);

  const [advancedOpen, setAdvancedOpen] = useState(false);
  const isMobile = useIsMobile();

  const { data, isFetching, isError, refetch } = useQuery({
    queryKey: ["clusters", state],
    queryFn: () => searchClusters(toApiRequest(state, PAGE_SIZE)),
    placeholderData: keepPreviousData,
  });

  const totalPages = data ? Math.max(1, Math.ceil(data.total / PAGE_SIZE)) : 1;
  const advancedCount = Object.keys(state.filters).filter(
    (k) =>
      ![
        "q",
        "portal_ids",
        "employment_type",
        "remote_policy",
        "country_iso2",
        "seniority",
      ].includes(k),
  ).length;

  const navigate = (next: FilterState) => {
    const params = toSearchParams(next).toString();
    router.replace(params ? `/jobs?${params}` : "/jobs", { scroll: false });
  };

  return (
    <>
      <PrimaryFilterBar
        state={state}
        advancedCount={advancedCount}
        onChange={navigate}
        onOpenAdvanced={() => setAdvancedOpen(true)}
      />
      <AdvancedFiltersSheet
        open={advancedOpen}
        state={state}
        onOpenChange={setAdvancedOpen}
        onApply={(s) => {
          setAdvancedOpen(false);
          navigate(s);
        }}
      />
      <Container className="py-6">
        <JobSearch
          filters={state.filters}
          onChange={(filters) => navigate({ ...state, filters, page: 1 })}
        />
        <div className="mb-4 flex flex-col gap-2 sm:flex-row sm:items-start sm:justify-between">
          <p className="text-sm text-muted-foreground">
            {data
              ? `${data.total} job${data.total === 1 ? "" : "s"}`
              : "Loading…"}
          </p>
          <ActiveFilters state={state} onChange={navigate} />
        </div>
        {isError && (
          <div
            role="alert"
            className="rounded border border-destructive/60 bg-destructive/10 p-4"
          >
            Couldn&apos;t load jobs.{" "}
            <Button variant="link" onClick={() => refetch()}>
              Retry
            </Button>
          </div>
        )}
        {isFetching && !data && (
          <div className="space-y-3">
            {Array.from({ length: 8 }).map((_, i) => (
              <Skeleton key={i} className="h-24 rounded-lg" />
            ))}
          </div>
        )}
        {data && data.items.length === 0 && (
          <div className="text-center py-16 text-muted-foreground">
            <p>No jobs match these filters.</p>
            <Button
              variant="link"
              onClick={() =>
                navigate({ filters: {}, sort: state.sort, page: 1 })
              }
            >
              Clear all filters
            </Button>
          </div>
        )}
        {data && data.items.length > 0 && (
          <ul className="space-y-3 sm:space-y-4">
            {data.items.map((item) => (
              <li key={item.id}>
                <ClusterRow data={item} />
              </li>
            ))}
          </ul>
        )}
        <PaginationBar
          current={state.page}
          total={totalPages}
          onChange={(p) => navigate({ ...state, page: p })}
          compact={isMobile}
        />
      </Container>
    </>
  );
}
