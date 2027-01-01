import { afterEach, describe, expect, it, vi } from "vitest";
import { ApiError, apiFetch } from "@/lib/api-client";
import { me } from "@/features/auth/api";

const originalLocation = window.location;

function stubLocation(pathname: string, search = "") {
  const location = { pathname, search, href: "" };
  Object.defineProperty(window, "location", {
    configurable: true,
    writable: true,
    value: location,
  });
  return location;
}

function stubFetch(status: number) {
  const fetchMock = vi.fn().mockResolvedValue(new Response(null, { status }));
  vi.stubGlobal("fetch", fetchMock);
  return fetchMock;
}

afterEach(() => {
  vi.unstubAllGlobals();
  Object.defineProperty(window, "location", {
    configurable: true,
    writable: true,
    value: originalLocation,
  });
});

describe("apiFetch 401 handling", () => {
  it("sends the browser to sign-in with the current path as next", async () => {
    const location = stubLocation("/matches", "?profile=abc");
    stubFetch(401);

    const pending = apiFetch("/api/v1/matches");
    await vi.waitFor(() =>
      expect(location.href).toBe(
        "/auth/sign-in?next=%2Fmatches%3Fprofile%3Dabc",
      ),
    );

    await expect(
      Promise.race([pending, Promise.resolve("still pending")]),
    ).resolves.toBe("still pending");
  });

  it("does not redirect from /auth/* pages", async () => {
    const location = stubLocation("/auth/sign-in");
    stubFetch(401);

    await expect(apiFetch("/api/v1/auth/login")).rejects.toBeInstanceOf(
      ApiError,
    );
    expect(location.href).toBe("");
  });

  it("throws instead of redirecting when the caller opts out", async () => {
    const location = stubLocation("/about");
    stubFetch(401);

    await expect(
      apiFetch("/api/v1/auth/me", {}, { redirectOn401: false }),
    ).rejects.toBeInstanceOf(ApiError);
    expect(location.href).toBe("");
  });

  it("keeps anonymous visitors on public pages when the session probe 401s", async () => {
    const location = stubLocation("/about");
    stubFetch(401);

    await expect(me()).rejects.toBeInstanceOf(ApiError);
    expect(location.href).toBe("");
  });
});
