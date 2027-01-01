import { describe, expect, it, vi } from "vitest";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

vi.mock("next/navigation", () => ({ usePathname: () => "/admin/matching" }));
vi.mock("@/features/auth/hooks", () => ({
  useCurrentUser: vi.fn(() => ({ data: null, isPending: false })),
  useLogout: () => ({ mutate: vi.fn(), isPending: false }),
}));

import { useCurrentUser } from "@/features/auth/hooks";
import { Header } from "@/components/layout/header";

describe("<Header>", () => {
  it("marks the section that is on screen", () => {
    vi.mocked(useCurrentUser).mockReturnValue({
      data: { email: "a@example.com", role: "admin" },
      isPending: false,
    } as ReturnType<typeof useCurrentUser>);
    render(<Header />);

    expect(screen.getByRole("link", { current: "page" })).toHaveTextContent(
      "Admin",
    );
  });

  it("names the phone menu for screen readers", async () => {
    render(<Header />);

    await userEvent.click(screen.getByRole("button", { name: "Open menu" }));

    expect(
      await screen.findByRole("dialog", { name: "Menu" }),
    ).toBeInTheDocument();
  });
});
