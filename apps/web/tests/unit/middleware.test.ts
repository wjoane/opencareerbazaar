import { describe, it, expect } from "vitest";
import { NextRequest } from "next/server";
import { middleware } from "@/middleware";

function makeRequest(path: string, sessionToken?: string): NextRequest {
  const headers = new Headers();
  if (sessionToken) {
    headers.set("cookie", `ocb_session=${sessionToken}`);
  }
  return new NextRequest(new URL(path, "https://example.com"), { headers });
}

describe("middleware", () => {
  it.each(["/jobs", "/profile", "/matches", "/admin"])(
    "redirects %s to sign-in with next= when there is no session cookie",
    (path) => {
      const response = middleware(makeRequest(path));

      expect(response.status).toBe(307);
      const location = new URL(response.headers.get("location") ?? "");
      expect(location.pathname).toBe("/auth/sign-in");
      expect(location.searchParams.get("next")).toBe(path);
    },
  );

  it.each(["/jobs", "/profile", "/matches", "/admin"])(
    "passes %s through when a session cookie is present",
    (path) => {
      const response = middleware(makeRequest(path, "some-token"));

      expect(response.headers.get("location")).toBeNull();
    },
  );

  it("passes through nested protected paths, preserving the full next path", () => {
    const response = middleware(makeRequest("/jobs/abc-123"));

    const location = new URL(response.headers.get("location") ?? "");
    expect(location.searchParams.get("next")).toBe("/jobs/abc-123");
  });

  it.each(["/", "/about", "/auth/sign-in"])(
    "does not gate public route %s",
    (path) => {
      const response = middleware(makeRequest(path));

      expect(response.headers.get("location")).toBeNull();
    },
  );
});
