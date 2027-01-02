import { describe, expect, it } from "vitest";

import { ApiError } from "@/lib/api-client";
import { uploadErrorMessage } from "./upload-error";

describe("uploadErrorMessage", () => {
  it("blames the file only when the API rejected it", () => {
    expect(
      uploadErrorMessage(new ApiError(422, "422 Unprocessable Entity")),
    ).toContain("file type and size");
  });

  it("reports a service outage as temporary", () => {
    const message = uploadErrorMessage(
      new ApiError(503, "503 Service Unavailable"),
    );
    expect(message).toContain("temporarily unavailable");
    expect(message).not.toContain("file type");
  });

  it("explains that a finalized profile cannot be changed", () => {
    const message = uploadErrorMessage(new ApiError(409, "409 Conflict"));
    expect(message).toContain("finalized");
    expect(message).toContain("Duplicate");
  });

  it("falls back to a generic message for non-API failures", () => {
    const message = uploadErrorMessage(new TypeError("network down"));
    expect(message).toBe("Upload failed — please try again.");
  });
});
