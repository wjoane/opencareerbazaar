import { describe, expect, it } from "vitest";
import { render, screen, within } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";

import { MatchList } from "@/features/matching/components/match-list";
import { matchItem } from "./match-fixtures";

function renderList(
  items: Parameters<typeof MatchList>[0]["items"],
  threshold = 0.6,
) {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  return render(
    <QueryClientProvider client={client}>
      <MatchList profileId="p1" threshold={threshold} items={items} />
    </QueryClientProvider>,
  );
}

describe("<MatchList> threshold partition", () => {
  it("splits items into above- and below-threshold sections with a divider", () => {
    renderList([
      matchItem({ id: "hi", title: "Great fit", score: "0.900" }),
      matchItem({ id: "lo", title: "Weak fit", score: "0.400" }),
    ]);

    const above = screen.getByLabelText("Matches above threshold");
    expect(within(above).getByText("Great fit")).toBeInTheDocument();
    expect(within(above).queryByText("Weak fit")).not.toBeInTheDocument();

    const below = screen.getByLabelText("Matches below threshold");
    expect(within(below).getByText("Weak fit")).toBeInTheDocument();

    expect(screen.getByRole("separator")).toHaveTextContent(
      "Below threshold (0.60)",
    );
  });

  it("counts a score exactly at the threshold as above", () => {
    renderList([matchItem({ id: "edge", title: "Edge fit", score: "0.600" })]);

    const above = screen.getByLabelText("Matches above threshold");
    expect(within(above).getByText("Edge fit")).toBeInTheDocument();
    expect(screen.queryByRole("separator")).not.toBeInTheDocument();
  });

  it("omits the divider when everything scores above the threshold", () => {
    renderList([matchItem({ id: "hi", title: "Great fit", score: "0.900" })]);

    expect(screen.queryByRole("separator")).not.toBeInTheDocument();
    expect(
      screen.queryByLabelText("Matches below threshold"),
    ).not.toBeInTheDocument();
  });

  it("renders the empty state when there are no items", () => {
    renderList([]);
    expect(screen.getByText(/no scored matches yet/i)).toBeInTheDocument();
  });

  it("renders the 2-decimal score badge and source badge per row", () => {
    renderList([
      matchItem({
        id: "hi",
        title: "Great fit",
        score: "0.875",
        source: "llm",
      }),
    ]);

    expect(screen.getByLabelText("Match score 0.88")).toBeInTheDocument();
    expect(screen.getByText("LLM")).toBeInTheDocument();
  });
});
