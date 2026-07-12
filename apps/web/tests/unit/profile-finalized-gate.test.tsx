import { afterEach, describe, expect, it, vi } from "vitest";
import { render, screen, waitFor } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";

vi.mock("@/features/profile/api", async (importOriginal) => {
  const actual = await importOriginal<typeof import("@/features/profile/api")>();
  return {
    ...actual,
    listProfiles: vi.fn(),
    getProfile: vi.fn(),
    uploadResume: vi.fn(),
    patchProfile: vi.fn(),
    extractProfile: vi.fn(),
    finalizeProfile: vi.fn(),
    duplicateProfile: vi.fn(),
  };
});

vi.mock("@/features/matching/api", () => ({
  getMatchFilter: vi.fn(),
  putMatchFilter: vi.fn(),
  deleteMatchFilter: vi.fn(),
}));

import {
  getProfile,
  listProfiles,
  type ProfileData,
  type ProfileResponse,
} from "@/features/profile/api";
import { getMatchFilter } from "@/features/matching/api";
import ProfilePage from "@/app/profile/page";

const DATA: ProfileData = {
  contact: { name: "Ada", email: "ada@example.com", phone: null, location: null, links: [] },
  summary: "Engineer",
  work_experience: [],
  education: [],
  certifications: [],
  languages: [],
  skills: ["python"],
};

function profileWith(overrides: Partial<ProfileResponse>): ProfileResponse {
  return {
    id: "p1",
    name: "Backend CV",
    status: "ready",
    version: 1,
    data: DATA,
    finalized_at: null,
    updated_at: "2026-01-01T00:00:00Z",
    ...overrides,
  };
}

function renderPage() {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  return render(
    <QueryClientProvider client={client}>
      <ProfilePage />
    </QueryClientProvider>,
  );
}

describe("<ProfilePage> finalized read-only gate", () => {
  afterEach(() => vi.restoreAllMocks());

  it("renders the editor read-only with a Finalized badge and the match-filter editor", async () => {
    const profile = profileWith({
      status: "finalized",
      finalized_at: "2026-02-01T00:00:00Z",
    });
    vi.mocked(listProfiles).mockResolvedValue({ profiles: [profile] });
    vi.mocked(getProfile).mockResolvedValue(profile);
    vi.mocked(getMatchFilter).mockResolvedValue({
      profile_id: "p1",
      filters: { skills: ["python"] },
      updated_at: "2026-02-01T00:00:00Z",
    });

    renderPage();

    await waitFor(() => expect(screen.getByText("Finalized")).toBeInTheDocument());
    expect(screen.getByPlaceholderText("Name")).toBeDisabled();
    expect(screen.getByPlaceholderText("Email")).toBeDisabled();
    expect(screen.queryByRole("button", { name: /save profile/i })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /finalize profile/i })).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: /duplicate/i })).toBeEnabled();
    await waitFor(() =>
      expect(screen.getByRole("region", { name: /match filter/i })).toBeInTheDocument(),
    );
  });

  it("keeps the editor editable and offers Finalize on a ready profile", async () => {
    const profile = profileWith({ status: "ready" });
    vi.mocked(listProfiles).mockResolvedValue({ profiles: [profile] });
    vi.mocked(getProfile).mockResolvedValue(profile);

    renderPage();

    await waitFor(() =>
      expect(screen.getByRole("button", { name: /finalize profile/i })).toBeInTheDocument(),
    );
    expect(screen.getByPlaceholderText("Name")).toBeEnabled();
    expect(screen.getByRole("button", { name: /save profile/i })).toBeEnabled();
    expect(screen.queryByText("Finalized")).not.toBeInTheDocument();
    expect(screen.queryByRole("region", { name: /match filter/i })).not.toBeInTheDocument();
  });
});
