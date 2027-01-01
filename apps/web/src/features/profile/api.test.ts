import { afterEach, describe, expect, it, vi } from "vitest";

import { patchProfile, uploadResume } from "./api";

describe("profile api", () => {
  afterEach(() => vi.restoreAllMocks());

  it("uploads resumes as multipart form data without a JSON content type", async () => {
    const fetchMock = vi.fn().mockResolvedValue(
      new Response(JSON.stringify({ resume: {}, profile: {} }), {
        status: 201,
      }),
    );
    vi.stubGlobal("fetch", fetchMock);

    const file = new File([new Uint8Array([1, 2, 3])], "cv.pdf", {
      type: "application/pdf",
    });
    await uploadResume(file);

    const [url, init] = fetchMock.mock.calls[0];
    expect(String(url)).toContain("/api/v1/resumes");
    expect(init.body).toBeInstanceOf(FormData);
    expect(init.headers["Content-Type"]).toBeUndefined();
  });

  it("wraps profile patches in a data envelope", async () => {
    const fetchMock = vi
      .fn()
      .mockResolvedValue(
        new Response(JSON.stringify({ id: "x" }), { status: 200 }),
      );
    vi.stubGlobal("fetch", fetchMock);

    await patchProfile("abc", { summary: "s" } as never);

    const [url, init] = fetchMock.mock.calls[0];
    expect(String(url)).toContain("/api/v1/profiles/abc");
    expect(init.method).toBe("PATCH");
    expect(JSON.parse(init.body as string)).toEqual({ data: { summary: "s" } });
  });
});
