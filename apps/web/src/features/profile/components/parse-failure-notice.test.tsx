import { describe, expect, it } from "vitest";
import { render, screen } from "@testing-library/react";

import {
  ParseFailureNotice,
  parseFailureMessage,
} from "./parse-failure-notice";

describe("parseFailureMessage", () => {
  it("maps each known reason code to a distinct user-presentable message", () => {
    expect(parseFailureMessage("corrupt_file")).toMatch(/corrupted/i);
    expect(parseFailureMessage("encrypted_pdf")).toMatch(/password-protected/i);
    expect(parseFailureMessage("no_extractable_text")).toMatch(
      /no readable text/i,
    );
  });

  it("falls back to a generic message for an unrecognized or null reason", () => {
    expect(parseFailureMessage(null)).toMatch(/could not be parsed/i);
    expect(parseFailureMessage("something_new")).toMatch(
      /could not be parsed/i,
    );
  });
});

describe("<ParseFailureNotice>", () => {
  it("renders the mapped message for the reason it is given", () => {
    render(<ParseFailureNotice reason="encrypted_pdf" />);
    expect(screen.getByText(/password-protected/i)).toBeInTheDocument();
  });
});
