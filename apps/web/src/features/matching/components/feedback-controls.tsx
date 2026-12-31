"use client";

import { ThumbsDown, ThumbsUp, X } from "lucide-react";

import { Button } from "@/components/ui/button";
import { cn } from "@/lib/utils";
import type { MatchFeedbackValue } from "../api";
import { useMatchFeedback } from "../hooks";

/**
 * 👍 / 👎 / dismiss controls for one match. Toggling the active 👍/👎 clears the
 * feedback (sends `null`); dismiss removes the row from the default list, and a
 * dismissed row, listed on request, only offers to restore it. The
 * underlying mutation applies the change optimistically and rolls back on error,
 * so on failure the surfaced error text is transient and the buttons revert.
 */
export function FeedbackControls({
  profileId,
  clusterId,
  feedback,
}: {
  profileId: string;
  clusterId: string;
  feedback: MatchFeedbackValue | null;
}) {
  const mutation = useMatchFeedback(profileId);

  const send = (next: MatchFeedbackValue | null) =>
    mutation.mutate({ clusterId, feedback: next });

  const toggle = (value: MatchFeedbackValue) =>
    send(feedback === value ? null : value);

  if (feedback === "dismissed") {
    return (
      <Button
        type="button"
        variant="outline"
        size="sm"
        disabled={mutation.isPending}
        onClick={() => send(null)}
      >
        Restore
      </Button>
    );
  }

  return (
    <div className="flex items-center gap-1">
      <Button
        type="button"
        variant="ghost"
        size="icon"
        aria-label="Good match"
        aria-pressed={feedback === "up"}
        disabled={mutation.isPending}
        className={cn("h-8 w-8", feedback === "up" && "text-primary")}
        onClick={() => toggle("up")}
      >
        <ThumbsUp className="h-4 w-4" />
      </Button>
      <Button
        type="button"
        variant="ghost"
        size="icon"
        aria-label="Poor match"
        aria-pressed={feedback === "down"}
        disabled={mutation.isPending}
        className={cn("h-8 w-8", feedback === "down" && "text-destructive")}
        onClick={() => toggle("down")}
      >
        <ThumbsDown className="h-4 w-4" />
      </Button>
      <Button
        type="button"
        variant="ghost"
        size="icon"
        aria-label="Dismiss match"
        disabled={mutation.isPending}
        className="h-8 w-8 text-muted-foreground"
        onClick={() => send("dismissed")}
      >
        <X className="h-4 w-4" />
      </Button>
      {mutation.isError ? (
        <span role="alert" className="ml-1 text-xs text-destructive">
          Couldn&apos;t save
        </span>
      ) : null}
    </div>
  );
}
