import { describe, it, expect, vi } from "vitest";
import { render, screen } from "@testing-library/react";
import type { UseQueryResult } from "@tanstack/react-query";
import { ApiError } from "@/lib/api-client";

vi.mock("@tanstack/react-query", async (importOriginal) => {
  const actual = await importOriginal<typeof import("@tanstack/react-query")>();
  return { ...actual, useQuery: vi.fn() };
});
import { useQuery } from "@tanstack/react-query";
import { ClusterDetail } from "@/features/jobs/components/cluster-detail";

function mockQuery(result: Partial<UseQueryResult>) {
  vi.mocked(useQuery).mockReturnValue(result as UseQueryResult);
}

const DATA = {
  id: "x",
  title: "Senior Engineer",
  description_markdown: "",
  description_plain: null,
  posted_at: "2026-05-20T10:00:00Z",
  valid_through: null,
  language_of_listing: null,
  employment_type: "full_time",
  contract_term: null,
  seniority: "senior",
  category: null,
  job_team: null,
  job_department: null,
  remote_policy: "remote",
  salary_min: "70000",
  salary_max: "90000",
  salary_currency: "EUR",
  salary_period: "yearly",
  salary_equity: null,
  salary_commission: null,
  experience_min_years: null,
  experience_max_years: null,
  education_min: null,
  skills: null,
  member_count: 2,
  visa_sponsorship: null,
  relocation_offered: null,
  created_at: "2026-05-20T10:00:00Z",
  updated_at: "2026-05-20T10:00:00Z",
  locations: [
    {
      country_iso2: "BE",
      region: null,
      city: "Brussels",
      raw_text: "Brussels",
      is_primary: true,
    },
  ],
  languages: [
    {
      language_iso639_1: "en",
      level: null,
      requirement: "required",
      raw_text: "English",
    },
    {
      language_iso639_1: "fr",
      level: null,
      requirement: "optional",
      raw_text: "French",
    },
  ],
  members: [
    {
      job_id: "m1",
      canonical_url: "https://x.com/j",
      portal_id: "lever",
      portal_name: "Lever",
      portal_icon_filename: null,
    },
  ],
};

function renderDetail(overrides: Record<string, unknown> = {}) {
  mockQuery({
    isLoading: false,
    isError: false,
    data: { ...DATA, ...overrides },
  });
  render(<ClusterDetail id="x" />);
}

describe("<ClusterDetail> error states", () => {
  it("shows a not-found state with no retry on a 404", () => {
    mockQuery({
      isLoading: false,
      isError: true,
      error: new ApiError(404, "404 Not Found"),
      data: undefined,
    });
    render(<ClusterDetail id="cluster-abc" />);
    expect(screen.getByText(/couldn't find this job/i)).toBeInTheDocument();
    expect(
      screen.getByRole("link", { name: /back to results/i }),
    ).toBeInTheDocument();
    expect(
      screen.queryByRole("button", { name: /retry/i }),
    ).not.toBeInTheDocument();
  });

  it("shows a retryable error state on a transient (non-404) failure", () => {
    const refetch = vi.fn();
    mockQuery({
      isLoading: false,
      isError: true,
      error: new ApiError(500, "500 Server Error"),
      data: undefined,
      refetch,
    });
    render(<ClusterDetail id="cluster-abc" />);
    expect(screen.getByRole("button", { name: /retry/i })).toBeInTheDocument();
    expect(
      screen.queryByText(/couldn't find this job/i),
    ).not.toBeInTheDocument();
  });

  it("treats a non-ApiError failure as transient (retryable)", () => {
    mockQuery({
      isLoading: false,
      isError: true,
      error: new Error("network down"),
      data: undefined,
      refetch: vi.fn(),
    });
    render(<ClusterDetail id="cluster-abc" />);
    expect(screen.getByRole("button", { name: /retry/i })).toBeInTheDocument();
  });

  it("shows the language summary and absolute posted date in the header meta", () => {
    renderDetail();
    expect(screen.getByText(/EN, FR/)).toBeInTheDocument();
    expect(screen.getByText(/May 20, 2026/)).toBeInTheDocument();
  });

  it("names the minimum education", () => {
    renderDetail({ education_min: "high_school" });
    expect(screen.getByText("High school+")).toBeInTheDocument();
  });

  it("shows no education badge when the job requires none", () => {
    renderDetail({ education_min: "none" });
    expect(screen.queryByText(/none/i)).not.toBeInTheDocument();
    expect(screen.queryByText("Requirements")).not.toBeInTheDocument();
  });
});
