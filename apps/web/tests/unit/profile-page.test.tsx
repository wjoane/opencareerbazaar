import { afterEach, describe, expect, it, vi } from "vitest";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";

vi.mock("@/features/profile/api", async (importOriginal) => {
  const actual =
    await importOriginal<typeof import("@/features/profile/api")>();
  return {
    ...actual,
    listProfiles: vi.fn(),
    getProfile: vi.fn(),
    uploadResume: vi.fn(),
    patchProfile: vi.fn(),
    extractProfile: vi.fn(),
    finalizeProfile: vi.fn(),
    duplicateProfile: vi.fn(),
    deleteProfile: vi.fn(),
  };
});

vi.mock("@/features/matching/api", () => ({
  getMatchFilter: vi.fn(),
  putMatchFilter: vi.fn(),
  deleteMatchFilter: vi.fn(),
}));

import {
  deleteProfile,
  extractProfile,
  getProfile,
  listProfiles,
  patchProfile,
  uploadResume,
  type ProfileData,
  type ProfileResponse,
} from "@/features/profile/api";
import { getMatchFilter } from "@/features/matching/api";
import ProfilePage from "@/app/profile/page";

const DATA: ProfileData = {
  contact: {
    name: "Ada",
    email: "ada@example.com",
    phone: null,
    location: null,
    links: [],
  },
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

describe("<ProfilePage>", () => {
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

    await waitFor(() =>
      expect(screen.getByText("Finalized")).toBeInTheDocument(),
    );
    expect(screen.getByPlaceholderText("Name")).toBeDisabled();
    expect(screen.getByPlaceholderText("Email")).toBeDisabled();
    expect(
      screen.queryByRole("button", { name: /save profile/i }),
    ).not.toBeInTheDocument();
    expect(
      screen.queryByRole("button", { name: /finalize profile/i }),
    ).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: /duplicate/i })).toBeEnabled();
    await waitFor(() =>
      expect(
        screen.getByRole("region", { name: /match filter/i }),
      ).toBeInTheDocument(),
    );
  });

  it("shows the site navigation", async () => {
    vi.mocked(listProfiles).mockResolvedValue({ profiles: [] });

    renderPage();

    expect(screen.getByRole("banner")).toBeInTheDocument();
    expect(
      screen.getByRole("link", { name: /OpenCareer\s?Bazaar/ }),
    ).toHaveAttribute("href", "/");
  });

  it("lets the user switch to another profile", async () => {
    const original = profileWith({ status: "finalized" });
    const copy = profileWith({ id: "p2", name: "Backend CV (copy)" });
    vi.mocked(listProfiles).mockResolvedValue({ profiles: [original, copy] });
    vi.mocked(getProfile).mockImplementation(async (id) =>
      id === "p2" ? copy : original,
    );
    vi.mocked(getMatchFilter).mockResolvedValue({
      profile_id: "p1",
      filters: {},
      updated_at: "2026-02-01T00:00:00Z",
    });

    renderPage();

    await userEvent.click(
      await screen.findByRole("combobox", { name: "Profile" }),
    );
    await userEvent.click(
      await screen.findByRole("option", { name: "Backend CV (copy)" }),
    );

    expect(
      await screen.findByRole("heading", { name: "Backend CV (copy)" }),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("button", { name: /finalize profile/i }),
    ).toBeInTheDocument();
  });

  it("drops an unsaved match filter when another finalized profile is selected", async () => {
    const first = profileWith({ status: "finalized" });
    const second = profileWith({
      id: "p2",
      name: "Frontend CV",
      status: "finalized",
    });
    vi.mocked(listProfiles).mockResolvedValue({ profiles: [first, second] });
    vi.mocked(getProfile).mockImplementation(async (id) =>
      id === "p2" ? second : first,
    );
    vi.mocked(getMatchFilter).mockImplementation(async (id) => ({
      profile_id: id,
      filters: {},
      updated_at: "2026-02-01T00:00:00Z",
    }));

    renderPage();

    const filter = await screen.findByRole("region", { name: /match filter/i });
    await userEvent.click(within(filter).getAllByRole("checkbox")[0]);
    expect(
      within(filter).getByRole("button", { name: "Save filter" }),
    ).toBeEnabled();

    await userEvent.click(screen.getByRole("combobox", { name: "Profile" }));
    await userEvent.click(
      await screen.findByRole("option", { name: "Frontend CV" }),
    );
    await screen.findByRole("heading", { name: "Frontend CV" });

    const otherFilter = await screen.findByRole("region", {
      name: /match filter/i,
    });
    expect(
      within(otherFilter).getByRole("button", { name: "Save filter" }),
    ).toBeDisabled();
    expect(within(otherFilter).getAllByRole("checkbox")[0]).not.toBeChecked();
  });

  it("uploads into a filled profile only after confirmation", async () => {
    const profile = profileWith({});
    vi.mocked(listProfiles).mockResolvedValue({ profiles: [profile] });
    vi.mocked(getProfile).mockResolvedValue(profile);
    vi.mocked(uploadResume).mockReturnValue(new Promise(() => {}));
    const file = new File(["cv"], "cv.pdf", { type: "application/pdf" });

    const { container } = renderPage();
    await screen.findByRole("button", { name: /save profile/i });
    const input =
      container.querySelector<HTMLInputElement>('input[type="file"]')!;

    await userEvent.upload(input, file);
    const dialog = await screen.findByRole("dialog", {
      name: /replace the data/i,
    });
    await userEvent.click(
      within(dialog).getByRole("button", { name: "Cancel" }),
    );
    expect(uploadResume).not.toHaveBeenCalled();

    await userEvent.upload(input, file);
    await userEvent.click(
      await screen.findByRole("button", { name: "Replace data" }),
    );
    expect(uploadResume).toHaveBeenCalledWith(file, "p1");
  });

  it("asks before replacing data while the profile is still loading", async () => {
    vi.mocked(listProfiles).mockResolvedValue({ profiles: [profileWith({})] });
    vi.mocked(getProfile).mockReturnValue(new Promise(() => {}));
    vi.mocked(uploadResume).mockReturnValue(new Promise(() => {}));

    const { container } = renderPage();
    await waitFor(() => expect(getProfile).toHaveBeenCalled());
    await userEvent.upload(
      container.querySelector<HTMLInputElement>('input[type="file"]')!,
      new File(["cv"], "cv.pdf", { type: "application/pdf" }),
    );

    expect(
      await screen.findByRole("dialog", { name: /replace the data/i }),
    ).toBeInTheDocument();
    expect(uploadResume).not.toHaveBeenCalled();
  });

  it("says when a retry or a save failed", async () => {
    const profile = profileWith({ status: "extraction_failed" });
    vi.mocked(listProfiles).mockResolvedValue({ profiles: [profile] });
    vi.mocked(getProfile).mockResolvedValue(profile);
    vi.mocked(extractProfile).mockRejectedValue(new Error("503"));
    vi.mocked(patchProfile).mockRejectedValue(new Error("500"));

    renderPage();

    await userEvent.click(
      await screen.findByRole("button", { name: "Retry extraction" }),
    );
    await userEvent.click(
      await screen.findByRole("button", { name: "Replace data" }),
    );
    expect(
      await screen.findByText(/starting the extraction failed/i),
    ).toBeInTheDocument();

    await userEvent.click(
      screen.getByRole("button", { name: /save profile/i }),
    );
    expect(
      await screen.findByText(/saving the profile failed/i),
    ).toBeInTheDocument();
  });

  it("deletes a profile only after confirmation", async () => {
    const profile = profileWith({ status: "ready" });
    vi.mocked(listProfiles)
      .mockResolvedValueOnce({ profiles: [profile] })
      .mockResolvedValue({ profiles: [] });
    vi.mocked(getProfile).mockResolvedValue(profile);
    vi.mocked(deleteProfile).mockResolvedValue(undefined);

    renderPage();

    await userEvent.click(
      await screen.findByRole("button", { name: "Delete profile" }),
    );
    expect(deleteProfile).not.toHaveBeenCalled();

    const dialog = await screen.findByRole("dialog");
    await userEvent.click(
      within(dialog).getByRole("button", { name: "Delete profile" }),
    );

    expect(deleteProfile).toHaveBeenCalledWith("p1");
    await waitFor(() =>
      expect(
        screen.queryByRole("heading", { name: "Backend CV" }),
      ).not.toBeInTheDocument(),
    );
  });

  it("keeps the editor editable and offers Finalize on a ready profile", async () => {
    const profile = profileWith({ status: "ready" });
    vi.mocked(listProfiles).mockResolvedValue({ profiles: [profile] });
    vi.mocked(getProfile).mockResolvedValue(profile);

    renderPage();

    await waitFor(() =>
      expect(
        screen.getByRole("button", { name: /finalize profile/i }),
      ).toBeInTheDocument(),
    );
    expect(screen.getByPlaceholderText("Name")).toBeEnabled();
    expect(screen.getByRole("button", { name: /save profile/i })).toBeEnabled();
    expect(screen.queryByText("Finalized")).not.toBeInTheDocument();
    expect(
      screen.queryByRole("region", { name: /match filter/i }),
    ).not.toBeInTheDocument();
  });
});
