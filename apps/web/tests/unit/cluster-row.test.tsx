import { describe, it, expect } from "vitest";
import { render, screen } from "@testing-library/react";
import { ClusterRow } from "@/features/jobs/components/cluster-row";

const base = {
  id: "id-1",
  title: "Senior Backend Engineer",
  member_count: 3,
  posted_at: new Date(Date.now() - 2 * 86400 * 1000).toISOString(),
  employment_type: "full_time" as const,
  seniority: "senior" as const,
  remote_policy: "remote" as const,
  salary_min: "70000",
  salary_max: "95000",
  salary_currency: "EUR",
  salary_period: "yearly" as const,
  locations: [{ country_iso2: "BE", city: "Brussels", is_primary: true }],
  skills: ["python"],
  source_portals: [
    {
      portal_id: "lever",
      portal_name: "Lever",
      portal_icon_filename: "lever.svg",
    },
    {
      portal_id: "ashby",
      portal_name: "Ashby",
      portal_icon_filename: "ashby.svg",
    },
  ],
};

describe("<ClusterRow>", () => {
  it("renders title and salary", () => {
    render(<ClusterRow data={base} />);
    expect(screen.getByText("Senior Backend Engineer")).toBeInTheDocument();
    expect(screen.getByText(/€70k.*€95k.*yr/)).toBeInTheDocument();
  });

  it("renders only non-null chips", () => {
    render(<ClusterRow data={{ ...base, seniority: null }} />);
    expect(screen.queryByText(/^senior$/i)).not.toBeInTheDocument();
  });

  it("renders source count and relative posted", () => {
    render(<ClusterRow data={base} />);
    expect(screen.getByText(/3 sources/)).toBeInTheDocument();
    expect(screen.getByText(/2d ago/)).toBeInTheDocument();
  });

  it("renders +N overflow when member_count exceeds 3", () => {
    const extra = {
      ...base,
      member_count: 6,
      source_portals: [
        ...base.source_portals,
        { portal_id: "a", portal_name: "A", portal_icon_filename: null },
        { portal_id: "b", portal_name: "B", portal_icon_filename: null },
        { portal_id: "c", portal_name: "C", portal_icon_filename: null },
      ],
    };
    render(<ClusterRow data={extra} />);
    expect(screen.getByLabelText(/3 more sources/i)).toHaveTextContent("+3");
  });

  it("links to /jobs/[id]", () => {
    render(<ClusterRow data={base} />);
    const link = screen.getByRole("link");
    expect(link).toHaveAttribute("href", "/jobs/id-1");
  });
});
