import { afterEach, describe, expect, it, vi } from "vitest";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";

vi.mock("@/features/matching/api", () => ({
  getMatchFilter: vi.fn(),
  putMatchFilter: vi.fn(),
  deleteMatchFilter: vi.fn(),
}));

import { getMatchFilter, putMatchFilter } from "@/features/matching/api";
import { MatchFilterEditor } from "@/features/matching/components/match-filter-editor";
import { ApiError } from "@/lib/api-client";

const SAVED = {
  profile_id: "p1",
  filters: {},
  updated_at: "2026-01-01T00:00:00Z",
};

function renderEditor() {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  render(
    <QueryClientProvider client={client}>
      <MatchFilterEditor profileId="p1" />
    </QueryClientProvider>,
  );
  return client;
}

describe("<MatchFilterEditor>", () => {
  afterEach(() => vi.resetAllMocks());

  it("says nothing is scored without a filter and lets the user save an empty one", async () => {
    vi.mocked(getMatchFilter).mockRejectedValue(
      new ApiError(404, "404 Not Found"),
    );
    vi.mocked(putMatchFilter).mockResolvedValue(SAVED);
    renderEditor();

    expect(
      await screen.findByText(/no jobs are scored until you save a filter/i),
    ).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Save filter" }));

    expect(putMatchFilter).toHaveBeenCalledWith("p1", {});
    await waitFor(() =>
      expect(screen.queryByText(/no jobs are scored/i)).not.toBeInTheDocument(),
    );
  });

  it("reloads the matches and their counts after the filter was saved", async () => {
    vi.mocked(getMatchFilter).mockRejectedValue(
      new ApiError(404, "404 Not Found"),
    );
    vi.mocked(putMatchFilter).mockResolvedValue(SAVED);
    const client = renderEditor();
    const cached = [
      ["match-stats", "p1"],
      ["matches", "p1", false, 1],
    ];
    for (const key of cached) client.setQueryData(key, {});

    await userEvent.click(
      await screen.findByRole("button", { name: "Save filter" }),
    );

    for (const key of cached) {
      await waitFor(() =>
        expect(client.getQueryState(key)?.isInvalidated).toBe(true),
      );
    }
  });

  it("does not offer to save an unchanged saved filter", async () => {
    vi.mocked(getMatchFilter).mockResolvedValue(SAVED);
    renderEditor();

    expect(
      await screen.findByRole("button", { name: "Save filter" }),
    ).toBeDisabled();
  });
});
