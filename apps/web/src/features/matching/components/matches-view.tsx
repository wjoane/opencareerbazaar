"use client";

import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { useEffect, useState } from "react";

import { Skeleton } from "@/components/ui/skeleton";
import { PaginationBar } from "@/features/jobs/components/pagination-bar";
import { listProfiles } from "@/features/profile/api";
import { ApiError } from "@/lib/api-client";
import { useIsMobile } from "@/lib/use-is-mobile";

import { MATCHES_PAGE_SIZE, useMatches, useMatchStats } from "../hooks";
import { MatchList } from "./match-list";
import { ProfileSelect } from "./profile-select";

/**
 * The /matches page body. The selected profile and an optional threshold
 * override and the page live in the URL (`?profile=<id>&threshold=<n>&page=<n>`); the threshold
 * falls back to the server default carried on the list response.
 */
export function MatchesView() {
  const router = useRouter();
  const searchParams = useSearchParams();

  const profilesQuery = useQuery({
    queryKey: ["profiles"],
    queryFn: listProfiles,
  });
  const finalized = (profilesQuery.data?.profiles ?? []).filter(
    (profile) => profile.status === "finalized",
  );

  const profileParam = searchParams.get("profile");
  const profileId = profileParam ?? finalized[0]?.id ?? null;

  const selectProfile = (id: string) => {
    const params = new URLSearchParams(searchParams.toString());
    params.set("profile", id);
    params.delete("page");
    router.replace(`/matches?${params.toString()}`, { scroll: false });
  };

  const selectPage = (page: number) => {
    const params = new URLSearchParams(searchParams.toString());
    params.set("page", String(page));
    router.replace(`/matches?${params.toString()}`);
  };

  if (profilesQuery.isPending) {
    return <MatchesSkeleton />;
  }
  if (profilesQuery.isError) {
    return (
      <p role="alert" className="text-sm text-destructive">
        Couldn&apos;t load your profiles. Reload the page to try again.
      </p>
    );
  }
  if (finalized.length === 0) {
    return (
      <p className="py-16 text-center text-muted-foreground">
        Matches are computed for finalized profiles.{" "}
        <Link
          href="/profile"
          className="text-primary underline-offset-4 hover:underline"
        >
          Finalize a profile
        </Link>{" "}
        to get started.
      </p>
    );
  }

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <ProfileSelect
          profiles={finalized}
          value={profileId}
          onChange={selectProfile}
        />
        {profileId ? (
          <StatsBanner key={profileId} profileId={profileId} />
        ) : null}
      </div>
      <p className="text-xs text-muted-foreground">
        Scores are computed by sending a redacted version of your profile —
        name, email, phone number, and links removed — to external LLM providers
        via the free-LLM pool.
      </p>
      {profileId ? (
        <ProfileMatches
          profileId={profileId}
          thresholdParam={searchParams.get("threshold")}
          page={parsePage(searchParams.get("page"))}
          onPageChange={selectPage}
        />
      ) : null}
    </div>
  );
}

function ProfileMatches({
  profileId,
  thresholdParam,
  page,
  onPageChange,
}: {
  profileId: string;
  thresholdParam: string | null;
  page: number;
  onPageChange: (page: number) => void;
}) {
  const isMobile = useIsMobile();
  const [includeDismissed, setIncludeDismissed] = useState(false);
  const matchesQuery = useMatches(profileId, includeDismissed, page);
  const pageCount = matchesQuery.data
    ? Math.max(1, Math.ceil(matchesQuery.data.total / MATCHES_PAGE_SIZE))
    : null;

  useEffect(() => {
    if (pageCount !== null && page > pageCount) onPageChange(pageCount);
  });

  if (matchesQuery.isPending) {
    return <MatchesSkeleton />;
  }
  if (matchesQuery.isError) {
    const error = matchesQuery.error;
    if (error instanceof ApiError && error.status === 422) {
      return (
        <p role="alert" className="text-sm text-destructive">
          The saved match filter for this profile is no longer valid — re-save
          it on the{" "}
          <Link href="/profile" className="underline">
            profile page
          </Link>
          .
        </p>
      );
    }
    return (
      <p role="alert" className="text-sm text-destructive">
        Couldn&apos;t load matches. Reload the page to try again.
      </p>
    );
  }

  const data = matchesQuery.data;
  const threshold = parseThreshold(thresholdParam) ?? data.threshold;
  return (
    <div className="space-y-4">
      <label className="flex items-center gap-2 text-sm">
        <input
          type="checkbox"
          checked={includeDismissed}
          onChange={(event) => setIncludeDismissed(event.target.checked)}
        />
        Show dismissed matches
      </label>
      <p className="text-sm text-muted-foreground">
        {data.total} match{data.total === 1 ? "" : "es"} listed. Jobs outside
        your current filter{includeDismissed ? "" : " and dismissed matches"}{" "}
        are not shown.
      </p>
      <MatchList
        profileId={profileId}
        threshold={threshold}
        items={data.items}
      />
      <PaginationBar
        current={page}
        total={pageCount ?? 1}
        onChange={onPageChange}
        compact={isMobile}
      />
    </div>
  );
}

function StatsBanner({ profileId }: { profileId: string }) {
  const statsQuery = useMatchStats(profileId);
  const stats = statsQuery.data;
  if (!stats) return null;
  return (
    <p className="text-sm text-muted-foreground" aria-label="Match statistics">
      {stats.scored} scored in total · {stats.pending} pending
      {stats.failed > 0 ? ` · ${stats.failed} failed` : ""}
    </p>
  );
}

function parsePage(raw: string | null): number {
  const value = Number(raw);
  return Number.isInteger(value) && value >= 1 ? value : 1;
}

function parseThreshold(raw: string | null): number | null {
  if (raw === null) return null;
  const value = Number(raw);
  return Number.isFinite(value) && value >= 0 && value <= 1 ? value : null;
}

function MatchesSkeleton() {
  return (
    <div className="space-y-3">
      {Array.from({ length: 6 }).map((_, i) => (
        <Skeleton key={i} className="h-24 rounded-lg" />
      ))}
    </div>
  );
}
