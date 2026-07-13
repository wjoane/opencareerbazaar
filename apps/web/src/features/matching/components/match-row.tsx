"use client";

import { useState } from "react";
import { ChevronDown, ChevronUp } from "lucide-react";

import { Button } from "@/components/ui/button";
import { ClusterRow } from "@/features/jobs/components/cluster-row";
import type { MatchItem } from "../api";
import { FeedbackControls } from "./feedback-controls";
import { ScoreBadge } from "./score-badge";
import { ScoreBreakdown } from "./score-breakdown";
import { SourceBadge } from "./source-badge";

/**
 * One scored match: the shared jobs ClusterRow (which links into the cluster
 * detail overlay) composed with a match strip underneath carrying the score,
 * its source, the collapsible subscore breakdown, and the feedback controls.
 */
export function MatchRow({
  profileId,
  match,
}: {
  profileId: string;
  match: MatchItem;
}) {
  const [breakdownOpen, setBreakdownOpen] = useState(false);
  const hasBreakdown = match.subscores !== null || match.rationale !== null;

  return (
    <div className="space-y-1.5">
      <ClusterRow data={match} />
      <div className="flex flex-wrap items-center justify-between gap-2 px-1">
        <div className="flex items-center gap-2">
          <ScoreBadge score={match.score} />
          <SourceBadge source={match.source} />
          {hasBreakdown ? (
            <Button
              type="button"
              variant="ghost"
              size="sm"
              aria-expanded={breakdownOpen}
              onClick={() => setBreakdownOpen((open) => !open)}
            >
              Breakdown
              {breakdownOpen ? (
                <ChevronUp className="h-4 w-4" />
              ) : (
                <ChevronDown className="h-4 w-4" />
              )}
            </Button>
          ) : null}
        </div>
        <FeedbackControls
          profileId={profileId}
          clusterId={match.id}
          feedback={match.feedback}
        />
      </div>
      {breakdownOpen && hasBreakdown ? (
        <div className="rounded-md border bg-muted/30 p-3">
          <ScoreBreakdown
            subscores={match.subscores}
            rationale={match.rationale}
          />
        </div>
      ) : null}
    </div>
  );
}
