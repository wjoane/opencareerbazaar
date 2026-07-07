import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { TokenGate } from "@/features/admin/components/token-gate";

describe("TokenGate", () => {
  it("renders the form and withholds children without a token", () => {
    render(
      <TokenGate token={null} onSubmit={() => {}}>
        <p>secret dashboard</p>
      </TokenGate>,
    );
    expect(screen.queryByText("secret dashboard")).toBeNull();
    expect(screen.getByLabelText("Admin token")).toBeInTheDocument();
  });

  it("submits the trimmed token", () => {
    const onSubmit = vi.fn();
    render(
      <TokenGate token={null} onSubmit={onSubmit}>
        <p>secret dashboard</p>
      </TokenGate>,
    );
    fireEvent.change(screen.getByLabelText("Admin token"), {
      target: { value: "  sekrit  " },
    });
    fireEvent.click(screen.getByRole("button", { name: "Unlock" }));
    expect(onSubmit).toHaveBeenCalledWith("sekrit");
  });

  it("renders children once a token is set", () => {
    render(
      <TokenGate token="sekrit" onSubmit={() => {}}>
        <p>secret dashboard</p>
      </TokenGate>,
    );
    expect(screen.getByText("secret dashboard")).toBeInTheDocument();
  });
});
