import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";

const replace = vi.fn();
let search = "";

vi.mock("next/navigation", () => ({
  useRouter: () => ({ replace }),
  useSearchParams: () => new URLSearchParams(search),
}));
vi.mock("@/features/profile/api", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/features/profile/api")>()),
  listProfiles: vi.fn(),
}));
vi.mock("@/features/matching/api", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/features/matching/api")>()),
  getMatchStats: vi.fn(),
  listMatches: vi.fn(),
  setMatchFeedback: vi.fn(),
}));

import {
  getMatchStats,
  listMatches,
  setMatchFeedback,
} from "@/features/matching/api";
import { MatchesView } from "@/features/matching/components/matches-view";
import { listProfiles } from "@/features/profile/api";
import { matchItem, matchList } from "./match-fixtures";

const KEPT = matchItem({ id: "kept", title: "Kept job" });
const DISMISSED = matchItem({
  id: "gone",
  title: "Dismissed job",
  score: "0.000",
  source: "feedback",
  feedback: "dismissed",
});

function renderView() {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  return render(
    <QueryClientProvider client={client}>
      <MatchesView />
    </QueryClientProvider>,
  );
}

describe("<MatchesView>", () => {
  beforeEach(() => {
    search = "";
    vi.mocked(listProfiles).mockResolvedValue({
      profiles: [
        {
          id: "p1",
          name: "Main",
          status: "finalized",
          version: 1,
          data: null,
          finalized_at: "2026-01-01T00:00:00Z",
          updated_at: "2026-01-01T00:00:00Z",
        },
      ],
    });
    vi.mocked(getMatchStats).mockResolvedValue({
      scored: 2,
      pending: 0,
      failed: 0,
      by_source: {},
    });
    vi.mocked(listMatches).mockImplementation(async (_id, params) =>
      matchList(params.includeDismissed ? [KEPT, DISMISSED] : [KEPT]),
    );
  });
  afterEach(() => vi.resetAllMocks());

  it("updates counts and list while jobs are being scored", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    vi.mocked(getMatchStats)
      .mockResolvedValueOnce({
        scored: 1,
        pending: 1,
        failed: 0,
        by_source: {},
      })
      .mockResolvedValue({ scored: 2, pending: 0, failed: 0, by_source: {} });
    vi.mocked(listMatches)
      .mockResolvedValueOnce(matchList([KEPT]))
      .mockResolvedValue(
        matchList([KEPT, matchItem({ id: "new", title: "New job" })]),
      );
    renderView();
    expect(await screen.findByText("Kept job")).toBeInTheDocument();

    await vi.advanceTimersByTimeAsync(5_000);

    expect(await screen.findByText("New job")).toBeInTheDocument();
    await vi.advanceTimersByTimeAsync(30_000);
    expect(getMatchStats).toHaveBeenCalledTimes(2);
    vi.useRealTimers();
  });

  it("pages through more matches than one page holds", async () => {
    vi.mocked(listMatches).mockResolvedValue(matchList([KEPT], { total: 108 }));
    renderView();

    await userEvent.click(await screen.findByRole("button", { name: "2" }));
    expect(replace).toHaveBeenCalledWith("/matches?page=2");
  });

  it("requests the page from the address and leaves one that no longer exists", async () => {
    search = "page=3";
    vi.mocked(listMatches).mockResolvedValue(matchList([], { total: 108 }));
    renderView();

    await waitFor(() =>
      expect(replace).toHaveBeenCalledWith("/matches?page=2"),
    );
    expect(listMatches).toHaveBeenCalledWith("p1", {
      includeDismissed: false,
      limit: 100,
      offset: 200,
    });
  });

  it("moves the next match onto the page after one is dismissed", async () => {
    vi.mocked(listMatches)
      .mockResolvedValueOnce(
        matchList([KEPT, matchItem({ id: "gone" })], { total: 101 }),
      )
      .mockResolvedValue(
        matchList([KEPT, matchItem({ id: "last", title: "Last job" })], {
          total: 100,
        }),
      );
    vi.mocked(setMatchFeedback).mockResolvedValue({
      profile_id: "p1",
      cluster_id: "gone",
      score: "0.000",
      source: "feedback",
      feedback: "dismissed",
      feedback_at: "2026-07-02T00:00:00Z",
      scored_at: "2026-07-01T00:00:00Z",
    });
    renderView();
    await screen.findByText("Kept job");

    await userEvent.click(
      screen.getAllByRole("button", { name: /dismiss/i })[1],
    );

    expect(setMatchFeedback).toHaveBeenCalledWith("p1", "gone", "dismissed");
    expect(await screen.findByText("Last job")).toBeInTheDocument();
  });

  it("tells how many of the scored jobs are listed", async () => {
    renderView();

    expect(await screen.findByText(/^1 match listed/)).toBeInTheDocument();
    expect(await screen.findByLabelText("Match statistics")).toHaveTextContent(
      "2 scored in total",
    );
  });

  it("lists dismissed matches on request and restores them", async () => {
    vi.mocked(setMatchFeedback).mockResolvedValue({
      profile_id: "p1",
      cluster_id: "gone",
      score: "0.700",
      source: "llm",
      feedback: null,
      feedback_at: null,
      scored_at: "2026-07-01T00:00:00Z",
    });
    renderView();

    expect(await screen.findByText("Kept job")).toBeInTheDocument();
    expect(screen.queryByText("Dismissed job")).not.toBeInTheDocument();

    await userEvent.click(screen.getByLabelText("Show dismissed matches"));
    expect(await screen.findByText("Dismissed job")).toBeInTheDocument();

    await userEvent.click(screen.getByRole("button", { name: "Restore" }));
    expect(setMatchFeedback).toHaveBeenCalledWith("p1", "gone", null);
    await waitFor(() =>
      expect(
        screen.queryByRole("button", { name: "Restore" }),
      ).not.toBeInTheDocument(),
    );
  });
});
