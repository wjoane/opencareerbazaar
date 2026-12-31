import { describe, expect, it, vi } from "vitest";
import { render, screen } from "@testing-library/react";

import { UploadCard } from "./upload-card";

describe("<UploadCard>", () => {
  it("discloses that the full resume goes to external providers", () => {
    render(<UploadCard onUpload={vi.fn()} uploading={false} />);
    expect(screen.getByText(/full text of your resume/i)).toHaveTextContent(
      /external LLM providers/i,
    );
  });
});
