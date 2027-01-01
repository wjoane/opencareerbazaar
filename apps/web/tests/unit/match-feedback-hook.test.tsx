import { afterEach, describe, expect, it, vi } from "vitest";
import { renderHook, waitFor } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";

import type { MatchListResponse } from "@/features/matching/api";
import { useMatchFeedback } from "@/features/matching/hooks";
import { matchItem, matchList } from "./match-fixtures";

const DEFAULT_KEY = ["matches", "p1", false] as const;
const DISMISSED_KEY = ["matches", "p1", true] as const;

function jsonResponse(body: unknown, status = 200) {
  return new Response(JSON.stringify(body), { status });
}

function feedbackResponse(overrides: Record<string, unknown> = {}) {
  return {
    profile_id: "p1",
    cluster_id: "cluster-1",
    score: "0.000",
    source: "feedback",
    feedback: "down",
    feedback_at: "2026-07-13T00:00:00Z",
    scored_at: "2026-07-01T00:00:00Z",
    ...overrides,
  };
}

function setup(seed: MatchListResponse) {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
  client.setQueryData(DEFAULT_KEY, seed);
  const wrapper = ({ children }: { children: React.ReactNode }) => (
    <QueryClientProvider client={client}>{children}</QueryClientProvider>
  );
  const hook = renderHook(() => useMatchFeedback("p1"), { wrapper });
  return { client, hook };
}

describe("useMatchFeedback optimistic updates", () => {
  afterEach(() => vi.restoreAllMocks());

  it("applies 👎 to the cached row before the API responds", async () => {
    let resolveFetch!: (response: Response) => void;
    vi.stubGlobal(
      "fetch",
      vi.fn(() => new Promise<Response>((resolve) => (resolveFetch = resolve))),
    );
    const { client, hook } = setup(matchList([matchItem({ score: "0.800" })]));

    hook.result.current.mutate({ clusterId: "cluster-1", feedback: "down" });

    await waitFor(() => {
      const list = client.getQueryData<MatchListResponse>(DEFAULT_KEY);
      expect(list?.items[0]).toMatchObject({
        feedback: "down",
        source: "feedback",
        score: "0.000",
      });
    });

    resolveFetch(jsonResponse(feedbackResponse()));
    await waitFor(() => expect(hook.result.current.isSuccess).toBe(true));
  });

  it("rolls the cache back when the API rejects the feedback", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue(jsonResponse({ detail: "boom" }, 409)),
    );
    const original = matchList([matchItem({ score: "0.800" })]);
    const { client, hook } = setup(original);

    hook.result.current.mutate({ clusterId: "cluster-1", feedback: "down" });
    await waitFor(() => expect(hook.result.current.isError).toBe(true));

    expect(client.getQueryData<MatchListResponse>(DEFAULT_KEY)).toEqual(
      original,
    );
  });

  it("dismiss removes the row from the default view but keeps it in the include-dismissed view", async () => {
    vi.stubGlobal(
      "fetch",
      vi
        .fn()
        .mockResolvedValue(
          jsonResponse(feedbackResponse({ feedback: "dismissed" })),
        ),
    );
    const seed = matchList([
      matchItem({ id: "cluster-1", title: "Dismiss me" }),
      matchItem({ id: "cluster-2", title: "Keep me" }),
    ]);
    const { client, hook } = setup(seed);
    client.setQueryData(DISMISSED_KEY, seed);

    hook.result.current.mutate({
      clusterId: "cluster-1",
      feedback: "dismissed",
    });
    await waitFor(() => expect(hook.result.current.isSuccess).toBe(true));

    const defaultList = client.getQueryData<MatchListResponse>(DEFAULT_KEY);
    expect(defaultList?.items.map((item) => item.id)).toEqual(["cluster-2"]);
    expect(defaultList?.total).toBe(1);

    const dismissedList = client.getQueryData<MatchListResponse>(DISMISSED_KEY);
    expect(dismissedList?.items.map((item) => item.id)).toEqual([
      "cluster-1",
      "cluster-2",
    ]);
    expect(dismissedList?.items[0]).toMatchObject({
      feedback: "dismissed",
      score: "0.000",
    });
  });

  it("reconciles a cleared feedback with the score the API recomputed", async () => {
    vi.stubGlobal(
      "fetch",
      vi
        .fn()
        .mockResolvedValue(
          jsonResponse(
            feedbackResponse({ score: "0.850", source: "llm", feedback: null }),
          ),
        ),
    );
    const { client, hook } = setup(
      matchList([
        matchItem({ score: "0.000", source: "feedback", feedback: "down" }),
      ]),
    );

    hook.result.current.mutate({ clusterId: "cluster-1", feedback: null });
    await waitFor(() => expect(hook.result.current.isSuccess).toBe(true));

    expect(
      client.getQueryData<MatchListResponse>(DEFAULT_KEY)?.items[0],
    ).toMatchObject({ score: "0.850", source: "llm", feedback: null });
  });
});
