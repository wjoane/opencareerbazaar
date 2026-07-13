"use client";

import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";

import { Skeleton } from "@/components/ui/skeleton";
import { listProfiles } from "@/features/profile/api";
import { ApiError } from "@/lib/api-client";

import { useMatches, useMatchStats } from "../hooks";
import { MatchList } from "./match-list";
import { ProfileSelect } from "./profile-select";

/**
 * The /matches page body. The selected profile and an optional threshold
 * override live in the URL (`?profile=<id>&threshold=<n>`); the threshold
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
    router.replace(`/matches?${params.toString()}`, { scroll: false });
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
        <Link href="/profile" className="text-primary underline-offset-4 hover:underline">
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
        {profileId ? <StatsBanner profileId={profileId} /> : null}
      </div>
      <p className="text-xs text-muted-foreground">
        Scores are computed by sending a redacted version of your profile —
        name, email, phone number, and links removed — to external LLM
        providers via the free-LLM pool.
      </p>
      {profileId ? (
        <ProfileMatches
          profileId={profileId}
          thresholdParam={searchParams.get("threshold")}
        />
      ) : null}
    </div>
  );
}

function ProfileMatches({
  profileId,
  thresholdParam,
}: {
  profileId: string;
  thresholdParam: string | null;
}) {
  const matchesQuery = useMatches(profileId);

  if (matchesQuery.isPending) {
    return <MatchesSkeleton />;
  }
  if (matchesQuery.isError) {
    const error = matchesQuery.error;
    if (error instanceof ApiError && error.status === 422) {
      return (
        <p role="alert" className="text-sm text-destructive">
          The saved match filter for this profile is no longer valid — re-save
          it on the <Link href="/profile" className="underline">profile page</Link>.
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
    <MatchList
      profileId={profileId}
      threshold={threshold}
      items={data.items}
    />
  );
}

function StatsBanner({ profileId }: { profileId: string }) {
  const statsQuery = useMatchStats(profileId);
  const stats = statsQuery.data;
  if (!stats) return null;
  return (
    <p className="text-sm text-muted-foreground" aria-label="Match statistics">
      {stats.scored} scored · {stats.pending} pending
      {stats.failed > 0 ? ` · ${stats.failed} failed` : ""}
    </p>
  );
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
