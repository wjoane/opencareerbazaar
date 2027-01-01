import { describe, it, expect, vi, afterEach } from "vitest";
import { renderHook, waitFor } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import type { ReactNode } from "react";
import { ApiError } from "@/lib/api-client";

vi.mock("@/features/auth/api", () => ({
  me: vi.fn(),
}));
import { me } from "@/features/auth/api";
import { useCurrentUser } from "@/features/auth/hooks";

function wrapper({ children }: { children: ReactNode }) {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  return (
    <QueryClientProvider client={queryClient}>{children}</QueryClientProvider>
  );
}

afterEach(() => {
  vi.resetAllMocks();
});

describe("useCurrentUser", () => {
  it("returns the user on success", async () => {
    vi.mocked(me).mockResolvedValue({
      id: "u1",
      email: "a@example.com",
      display_name: null,
      role: "user",
    });

    const { result } = renderHook(() => useCurrentUser(), { wrapper });

    await waitFor(() => expect(result.current.isSuccess).toBe(true));
    expect(result.current.data?.email).toBe("a@example.com");
  });

  it("treats a 401 as signed-out (null), not an error", async () => {
    vi.mocked(me).mockRejectedValue(new ApiError(401, "Unauthorized"));

    const { result } = renderHook(() => useCurrentUser(), { wrapper });

    await waitFor(() => expect(result.current.isSuccess).toBe(true));
    expect(result.current.data).toBeNull();
    expect(result.current.isError).toBe(false);
  });

  it("propagates a non-401 error instead of masking it", async () => {
    vi.mocked(me).mockRejectedValue(new ApiError(500, "Server error"));

    const { result } = renderHook(() => useCurrentUser(), { wrapper });

    await waitFor(() => expect(result.current.isError).toBe(true));
    expect(result.current.data).toBeUndefined();
  });
});
