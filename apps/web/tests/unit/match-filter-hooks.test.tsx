import { afterEach, describe, expect, it, vi } from "vitest";
import { renderHook, waitFor } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";

import type { ClusterFilters } from "@/features/jobs/api";
import { deleteMatchFilter, putMatchFilter } from "@/features/matching/api";
import { useMatchFilter, usePutMatchFilter } from "@/features/matching/hooks";

const SAVED_FILTERS: ClusterFilters = {
  skills: ["python"],
  languages: [{ language_iso639_1: "de", level: "b2" }],
  include_unknown: ["language"],
};

function jsonResponse(body: unknown, status = 200) {
  return new Response(JSON.stringify(body), { status });
}

function createWrapper() {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  const wrapper = ({ children }: { children: React.ReactNode }) => (
    <QueryClientProvider client={client}>{children}</QueryClientProvider>
  );
  return { client, wrapper };
}

describe("match-filter api client", () => {
  afterEach(() => vi.restoreAllMocks());

  it("PUT sends the filters as the raw request body", async () => {
    const fetchMock = vi.fn().mockResolvedValue(
      jsonResponse({
        profile_id: "p1",
        filters: SAVED_FILTERS,
        updated_at: "2026-02-01T00:00:00Z",
      }),
    );
    vi.stubGlobal("fetch", fetchMock);

    await putMatchFilter("p1", SAVED_FILTERS);

    const [url, init] = fetchMock.mock.calls[0];
    expect(String(url)).toContain("/api/v1/profiles/p1/match-filter");
    expect(init.method).toBe("PUT");
    expect(JSON.parse(init.body as string)).toEqual(SAVED_FILTERS);
  });

  it("DELETE resolves on a 204 response with an empty body", async () => {
    const fetchMock = vi
      .fn()
      .mockResolvedValue(new Response(null, { status: 204 }));
    vi.stubGlobal("fetch", fetchMock);

    await expect(deleteMatchFilter("p1")).resolves.toBeUndefined();

    const [url, init] = fetchMock.mock.calls[0];
    expect(String(url)).toContain("/api/v1/profiles/p1/match-filter");
    expect(init.method).toBe("DELETE");
  });
});

describe("match-filter hooks", () => {
  afterEach(() => vi.restoreAllMocks());

  it("round-trips GET → edit → PUT and updates the cached filter", async () => {
    const fetchMock = vi.fn((_url: unknown, init?: RequestInit) => {
      if (init?.method === "PUT") {
        return Promise.resolve(
          jsonResponse({
            profile_id: "p1",
            filters: JSON.parse(init.body as string),
            updated_at: "2026-02-02T00:00:00Z",
          }),
        );
      }
      return Promise.resolve(
        jsonResponse({
          profile_id: "p1",
          filters: SAVED_FILTERS,
          updated_at: "2026-02-01T00:00:00Z",
        }),
      );
    });
    vi.stubGlobal("fetch", fetchMock);
    const { client, wrapper } = createWrapper();

    const query = renderHook(() => useMatchFilter("p1"), { wrapper });
    await waitFor(() => expect(query.result.current.data).not.toBeUndefined());
    expect(query.result.current.data?.filters).toEqual(SAVED_FILTERS);

    const edited: ClusterFilters = {
      ...query.result.current.data!.filters,
      remote_policy: ["remote"],
    };
    const mutation = renderHook(() => usePutMatchFilter("p1"), { wrapper });
    mutation.result.current.mutate(edited);
    await waitFor(() => expect(mutation.result.current.isSuccess).toBe(true));

    const putCall = fetchMock.mock.calls.find(
      ([, init]) => init?.method === "PUT",
    );
    expect(putCall).toBeDefined();
    expect(JSON.parse(putCall![1]!.body as string)).toEqual(edited);
    expect(client.getQueryData(["match-filter", "p1"])).toMatchObject({
      filters: edited,
    });
  });

  it("treats a 404 as no saved filter and resolves to null", async () => {
    const fetchMock = vi
      .fn()
      .mockResolvedValue(
        jsonResponse({ detail: "Match filter not found" }, 404),
      );
    vi.stubGlobal("fetch", fetchMock);
    const { wrapper } = createWrapper();

    const query = renderHook(() => useMatchFilter("p1"), { wrapper });
    await waitFor(() => expect(query.result.current.isSuccess).toBe(true));
    expect(query.result.current.data).toBeNull();
  });
});
