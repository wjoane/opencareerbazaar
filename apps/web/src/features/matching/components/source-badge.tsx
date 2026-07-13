import { Badge } from "@/components/ui/badge";
import type { MatchSource } from "../api";

const SOURCE_LABELS: Record<MatchSource, string> = {
  llm: "LLM",
  model: "Model",
  feedback: "Feedback",
};

/** Names the origin of a score: an LLM pass, a trained model, or user feedback. */
export function SourceBadge({ source }: { source: MatchSource }) {
  return (
    <Badge variant="outline" className="text-xs font-normal">
      {SOURCE_LABELS[source]}
    </Badge>
  );
}
