import { afterEach, describe, expect, it, vi } from "vitest";
import { render, screen, waitFor } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";

vi.mock("@/features/admin/api", async (importOriginal) => {
  const actual = await importOriginal<typeof import("@/features/admin/api")>();
  return { ...actual, fetchMatchingOverview: vi.fn() };
});

import {
  fetchMatchingOverview,
  type MatchOverview,
} from "@/features/admin/api";
import { ApiError } from "@/lib/api-client";
import { MatchingOverview } from "./matching-overview";

const OVERVIEW: MatchOverview = {
  drift_min_labels: 25,
  profiles: [
    {
      profile_id: "p1",
      profile_name: "Alpha",
      label_counts: { llm: 3, model: 2, feedback: 1 },
      outbox_depth: { queued: 2, in_progress: 1, failed: 1 },
      active_model: {
        extractor: "tfidf_structured_v1",
        holdout_mae: "0.05",
        holdout_r2: "0.8",
        trained_at: "2026-07-01T00:00:00Z",
        label_count: 42,
      },
      last_training: {
        status: "active",
        at: "2026-07-01T00:00:00Z",
        holdout_r2: "0.8",
      },
      pending_drift_count: 30,
      last_trickle_run_at: "2026-07-10T00:00:00Z",
    },
    {
      profile_id: "p2",
      profile_name: "Zeta",
      label_counts: { llm: 0, model: 0, feedback: 0 },
      outbox_depth: { queued: 0, in_progress: 0, failed: 0 },
      active_model: null,
      last_training: {
        status: "rejected",
        at: "2026-07-02T00:00:00Z",
        holdout_r2: null,
      },
      pending_drift_count: 0,
      last_trickle_run_at: null,
    },
  ],
};

function renderOverview() {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  return render(
    <QueryClientProvider client={client}>
      <MatchingOverview />
    </QueryClientProvider>,
  );
}

describe("<MatchingOverview>", () => {
  afterEach(() => vi.restoreAllMocks());

  it("renders one row per profile with its active model and drift threshold", async () => {
    vi.mocked(fetchMatchingOverview).mockResolvedValue(OVERVIEW);
    renderOverview();

    await waitFor(() =>
      expect(screen.getByText("tfidf_structured_v1")).toBeInTheDocument(),
    );
    expect(screen.getByText("Alpha")).toBeInTheDocument();
    expect(screen.getByText("Zeta")).toBeInTheDocument();
    // Drift shown as "count / threshold"; the finalized empty profile has no model.
    expect(screen.getByText("30 / 25")).toBeInTheDocument();
    expect(screen.getByText("0 / 25")).toBeInTheDocument();
    expect(screen.getByText("none")).toBeInTheDocument();
    expect(screen.getByText(/^succeeded/)).toBeInTheDocument();
    expect(screen.getByText(/^failed/)).toBeInTheDocument();
  });

  it("tells a non-admin that access is denied", async () => {
    vi.mocked(fetchMatchingOverview).mockRejectedValue(
      new ApiError(403, "403 Forbidden"),
    );
    renderOverview();

    expect(await screen.findByRole("alert")).toHaveTextContent(
      /access denied/i,
    );
    expect(
      screen.queryByRole("button", { name: "Retry" }),
    ).not.toBeInTheDocument();
  });

  it("shows an error state when the overview request fails", async () => {
    vi.mocked(fetchMatchingOverview).mockRejectedValue(new Error("boom"));
    renderOverview();

    await waitFor(() =>
      expect(screen.getByRole("alert")).toHaveTextContent(
        /couldn't load matching data/i,
      ),
    );
  });
});
