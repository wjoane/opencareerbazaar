import { describe, it, expect, vi, afterEach } from "vitest";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { ApiError } from "@/lib/api-client";

const push = vi.fn();

vi.mock("next/navigation", () => ({
  useRouter: () => ({ push }),
  useSearchParams: () => new URLSearchParams(currentSearch),
}));

vi.mock("@/features/auth/api", () => ({
  login: vi.fn(),
}));

let currentSearch = "";

import { login } from "@/features/auth/api";
import { SignInForm } from "@/features/auth/components/sign-in-form";

function renderForm() {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
  return render(
    <QueryClientProvider client={queryClient}>
      <SignInForm />
    </QueryClientProvider>,
  );
}

async function submit(email: string, password: string) {
  const user = userEvent.setup();
  await user.type(screen.getByLabelText(/email/i), email);
  await user.type(screen.getByLabelText(/password/i), password);
  await user.click(screen.getByRole("button", { name: /sign in/i }));
}

afterEach(() => {
  vi.resetAllMocks();
  currentSearch = "";
});

describe("<SignInForm>", () => {
  it("redirects to /jobs by default after a successful login", async () => {
    vi.mocked(login).mockResolvedValue({
      id: "u1",
      email: "a@example.com",
      display_name: null,
      role: "user",
    });

    renderForm();
    await submit("a@example.com", "correct-password-1");

    await waitFor(() => expect(push).toHaveBeenCalledWith("/jobs"));
  });

  it("redirects to a same-origin ?next= path after login", async () => {
    currentSearch = "next=/profile";
    vi.mocked(login).mockResolvedValue({
      id: "u1",
      email: "a@example.com",
      display_name: null,
      role: "user",
    });

    renderForm();
    await submit("a@example.com", "correct-password-1");

    await waitFor(() => expect(push).toHaveBeenCalledWith("/profile"));
  });

  it("ignores an off-site ?next= and redirects to /jobs instead (open-redirect guard)", async () => {
    currentSearch = "next=" + encodeURIComponent("https://evil.com");
    vi.mocked(login).mockResolvedValue({
      id: "u1",
      email: "a@example.com",
      display_name: null,
      role: "user",
    });

    renderForm();
    await submit("a@example.com", "correct-password-1");

    await waitFor(() => expect(push).toHaveBeenCalledWith("/jobs"));
  });

  it("shows a generic error message on 401", async () => {
    vi.mocked(login).mockRejectedValue(
      new ApiError(401, "invalid email or password"),
    );

    renderForm();
    await submit("a@example.com", "wrong-password");

    expect(
      await screen.findByText(/invalid email or password/i),
    ).toBeInTheDocument();
    expect(push).not.toHaveBeenCalled();
  });

  it("shows a rate-limit message on 429", async () => {
    vi.mocked(login).mockRejectedValue(new ApiError(429, "Too many attempts"));

    renderForm();
    await submit("a@example.com", "wrong-password");

    expect(
      await screen.findByText(/too many login attempts/i),
    ).toBeInTheDocument();
  });
});
