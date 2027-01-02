import { describe, expect, it, vi } from "vitest";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import { FinalizeDialog } from "@/features/profile/components/finalize-dialog";

function renderDialog(
  overrides: Partial<Parameters<typeof FinalizeDialog>[0]> = {},
) {
  const onConfirm = vi.fn();
  const onOpenChange = vi.fn();
  render(
    <FinalizeDialog
      open
      profileName="Backend CV"
      pending={false}
      onOpenChange={onOpenChange}
      onConfirm={onConfirm}
      {...overrides}
    />,
  );
  return { onConfirm, onOpenChange };
}

describe("<FinalizeDialog>", () => {
  it("states that the profile content becomes immutable and duplication is the way to iterate", () => {
    renderDialog();
    expect(screen.getByText(/immutable/i)).toBeInTheDocument();
    expect(screen.getByText(/duplicate the profile/i)).toBeInTheDocument();
  });

  it("discloses that matching sends a redacted profile to external LLM providers", () => {
    renderDialog();
    const disclosure = screen.getByText(/external llm providers/i);
    expect(disclosure).toBeInTheDocument();
    expect(disclosure.textContent).toMatch(/redacted/i);
    expect(disclosure.textContent).toMatch(
      /name, email, phone number, and links/i,
    );
    expect(disclosure.textContent).toMatch(/free-llm pool/i);
  });

  it("confirms only via the finalize button and cancels via the cancel button", async () => {
    const { onConfirm, onOpenChange } = renderDialog();
    await userEvent.click(
      screen.getByRole("button", { name: /finalize profile/i }),
    );
    expect(onConfirm).toHaveBeenCalledTimes(1);
    await userEvent.click(screen.getByRole("button", { name: /cancel/i }));
    expect(onOpenChange).toHaveBeenCalledWith(false);
  });

  it("disables both actions while the finalize request is pending", () => {
    renderDialog({ pending: true });
    expect(screen.getByRole("button", { name: /finalizing/i })).toBeDisabled();
    expect(screen.getByRole("button", { name: /cancel/i })).toBeDisabled();
  });
});
