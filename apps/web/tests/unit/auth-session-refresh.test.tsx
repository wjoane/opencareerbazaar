import { describe, it, expect, vi, afterEach } from "vitest";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { ApiError } from "@/lib/api-client";

vi.mock("next/navigation", () => ({
  usePathname: () => "/",
  useRouter: () => ({ push: vi.fn() }),
  useSearchParams: () => new URLSearchParams(),
}));

vi.mock("@/features/auth/api", () => ({
  login: vi.fn(),
  me: vi.fn(),
}));

import { login, me } from "@/features/auth/api";
import { Header } from "@/components/layout/header";
import { SignInForm } from "@/features/auth/components/sign-in-form";

afterEach(() => {
  vi.resetAllMocks();
});

describe("header session state after signing in", () => {
  it("swaps the sign-in/up links for the user menu without a reload", async () => {
    vi.mocked(me).mockRejectedValue(new ApiError(401, "Unauthorized"));
    vi.mocked(login).mockResolvedValue({
      id: "u1",
      email: "a@example.com",
      display_name: "Ada",
      role: "user",
    });

    const queryClient = new QueryClient({
      defaultOptions: {
        queries: { retry: false },
        mutations: { retry: false },
      },
    });
    render(
      <QueryClientProvider client={queryClient}>
        <Header />
        <SignInForm />
      </QueryClientProvider>,
    );

    expect(
      await screen.findByRole("link", { name: /sign in/i }),
    ).toBeInTheDocument();

    const user = userEvent.setup();
    await user.type(screen.getByLabelText(/email/i), "a@example.com");
    await user.type(screen.getByLabelText(/password/i), "correct-password-1");
    await user.click(screen.getByRole("button", { name: /sign in/i }));

    await waitFor(() => expect(screen.getByText("Ada")).toBeInTheDocument());
    expect(
      screen.getByRole("button", { name: /sign out/i }),
    ).toBeInTheDocument();
    expect(
      screen.queryByRole("link", { name: /sign in/i }),
    ).not.toBeInTheDocument();
  });
});
