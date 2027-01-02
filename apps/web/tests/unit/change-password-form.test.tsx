import { afterEach, describe, expect, it, vi } from "vitest";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";

vi.mock("@/features/auth/api", () => ({ changePassword: vi.fn() }));

import { changePassword } from "@/features/auth/api";
import { ChangePasswordForm } from "@/features/auth/components/change-password-form";
import { ApiError } from "@/lib/api-client";

async function submit() {
  render(
    <QueryClientProvider client={new QueryClient()}>
      <ChangePasswordForm />
    </QueryClientProvider>,
  );
  await userEvent.type(
    screen.getByLabelText("Current password"),
    "old-password-123",
  );
  await userEvent.type(
    screen.getByLabelText("New password"),
    "new-password-123",
  );
  await userEvent.click(
    screen.getByRole("button", { name: "Change password" }),
  );
}

describe("<ChangePasswordForm>", () => {
  afterEach(() => vi.resetAllMocks());

  it("submits both passwords and confirms", async () => {
    vi.mocked(changePassword).mockResolvedValue(undefined);
    await submit();
    expect(changePassword).toHaveBeenCalledWith({
      current_password: "old-password-123",
      new_password: "new-password-123",
    });
    expect(await screen.findByRole("status")).toHaveTextContent(
      "Password changed.",
    );
    expect(screen.getByLabelText("Current password")).toHaveValue("");
  });

  it("says when the current password is wrong", async () => {
    vi.mocked(changePassword).mockRejectedValue(
      new ApiError(403, "403 Forbidden"),
    );
    await submit();
    expect(await screen.findByRole("alert")).toHaveTextContent(
      /current password is incorrect/i,
    );
  });
});
