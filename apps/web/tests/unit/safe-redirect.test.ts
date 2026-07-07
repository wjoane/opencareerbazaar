import { describe, it, expect } from "vitest";
import { safeRedirectPath } from "@/lib/safe-redirect";

describe("safeRedirectPath", () => {
  it("accepts a same-origin absolute path", () => {
    expect(safeRedirectPath("/jobs/123")).toBe("/jobs/123");
  });

  it("falls back to /jobs when next is null", () => {
    expect(safeRedirectPath(null)).toBe("/jobs");
  });

  it("falls back when next is empty", () => {
    expect(safeRedirectPath("")).toBe("/jobs");
  });

  it("rejects a protocol-relative URL (open redirect)", () => {
    expect(safeRedirectPath("//evil.com")).toBe("/jobs");
  });

  it("rejects an absolute external URL", () => {
    expect(safeRedirectPath("https://evil.com")).toBe("/jobs");
  });

  it("rejects a path with no leading slash", () => {
    expect(safeRedirectPath("evil.com")).toBe("/jobs");
  });

  it("honors a custom fallback", () => {
    expect(safeRedirectPath(null, "/profile")).toBe("/profile");
    expect(safeRedirectPath("//evil.com", "/profile")).toBe("/profile");
  });
});
