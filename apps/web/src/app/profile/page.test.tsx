import { afterEach, describe, expect, it, vi } from "vitest";
import { render, screen, waitFor } from "@testing-library/react";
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
  };
});

import {
  getProfile,
  listProfiles,
  patchProfile,
  uploadResume,
  type ProfileData,
} from "@/features/profile/api";
import ProfilePage from "./page";

const EMPTY_DATA: ProfileData = {
  contact: null,
  summary: null,
  work_experience: [],
  education: [],
  certifications: [],
  languages: [],
  skills: [],
};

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

async function uploadFile() {
  const file = new File([new Uint8Array([1, 2, 3])], "cv.pdf", {
    type: "application/pdf",
  });
  const input = document.querySelector(
    'input[type="file"]',
  ) as HTMLInputElement;
  await userEvent.upload(input, file);
}

describe("<ProfilePage> parse-failure visibility", () => {
  afterEach(() => vi.restoreAllMocks());

  it("shows the mapped reason message when the upload comes back parse_failed", async () => {
    vi.mocked(listProfiles).mockResolvedValue({ profiles: [] });
    vi.mocked(getProfile).mockResolvedValue({
      id: "p1",
      name: "CV",
      status: "empty",
      version: null,
      data: EMPTY_DATA,
      finalized_at: null,
      updated_at: "2026-01-01T00:00:00Z",
    });
    vi.mocked(uploadResume).mockResolvedValue({
      resume: {
        id: "r1",
        original_filename: "cv.pdf",
        content_type: "application/pdf",
        file_size_bytes: 3,
        parse_status: "parse_failed",
        parse_error: "encrypted_pdf",
        created_at: "2026-01-01T00:00:00Z",
      },
      profile: {
        id: "p1",
        name: "CV",
        status: "empty",
        version: null,
        data: EMPTY_DATA,
        finalized_at: null,
        updated_at: "2026-01-01T00:00:00Z",
      },
    });

    renderPage();
    await uploadFile();

    await waitFor(() =>
      expect(screen.getByText(/password-protected/i)).toBeInTheDocument(),
    );

    vi.mocked(patchProfile).mockResolvedValue(undefined as never);
    await userEvent.click(
      screen.getByRole("button", { name: /save profile/i }),
    );
    await waitFor(() =>
      expect(screen.queryByText(/password-protected/i)).not.toBeInTheDocument(),
    );
  });

  it("does not show a parse-failure message when the upload parses successfully", async () => {
    vi.mocked(listProfiles).mockResolvedValue({ profiles: [] });
    vi.mocked(getProfile).mockResolvedValue({
      id: "p1",
      name: "CV",
      status: "ready",
      version: 1,
      data: EMPTY_DATA,
      finalized_at: null,
      updated_at: "2026-01-01T00:00:00Z",
    });
    vi.mocked(uploadResume).mockResolvedValue({
      resume: {
        id: "r1",
        original_filename: "cv.pdf",
        content_type: "application/pdf",
        file_size_bytes: 3,
        parse_status: "parsed",
        parse_error: null,
        created_at: "2026-01-01T00:00:00Z",
      },
      profile: {
        id: "p1",
        name: "CV",
        status: "ready",
        version: 1,
        data: EMPTY_DATA,
        finalized_at: null,
        updated_at: "2026-01-01T00:00:00Z",
      },
    });

    renderPage();
    await uploadFile();

    await waitFor(() =>
      expect(screen.getByText(/your profile is ready/i)).toBeInTheDocument(),
    );
    expect(
      screen.queryByText(
        /could not be parsed|password-protected|corrupted|no readable text/i,
      ),
    ).not.toBeInTheDocument();
  });
});
