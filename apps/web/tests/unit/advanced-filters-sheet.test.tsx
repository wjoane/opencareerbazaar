import { describe, it, expect, vi } from "vitest";
import { render, screen } from "@testing-library/react";
import { AdvancedFiltersSheet } from "@/features/jobs/components/advanced-filters-sheet";
import type { FilterState } from "@/features/jobs/filter-schema";

const baseState: FilterState = {
  filters: {},
  sort: { field: "posted_at", direction: "desc" },
  page: 1,
};

function renderSheet(filters: FilterState["filters"] = {}) {
  return render(
    <AdvancedFiltersSheet
      open
      state={{ ...baseState, filters }}
      onOpenChange={() => {}}
      onApply={vi.fn()}
    />,
  );
}

describe("<AdvancedFiltersSheet>", () => {
  it("is a complete filter surface including the four primary filters and country", () => {
    renderSheet();
    expect(screen.getByText("Job basics")).toBeInTheDocument();
    expect(screen.getByText("Employment type")).toBeInTheDocument();
    expect(screen.getByText("Seniority")).toBeInTheDocument();
    expect(screen.getByText("Remote policy")).toBeInTheDocument();
    expect(screen.getByText("Country")).toBeInTheDocument();
    expect(screen.getByText("Visa sponsorship")).toBeInTheDocument();
  });

  it("blocks Apply and shows an error when a skill is in both lists", () => {
    renderSheet({ skills: ["react"], skills_exclude: ["react"] });
    expect(screen.getByRole("button", { name: /^apply$/i })).toBeDisabled();
    expect(
      screen.getByText(/both must-have and must-not-have/i),
    ).toBeInTheDocument();
  });

  it("blocks Apply and shows an error when salary min exceeds max", () => {
    renderSheet({
      salary_currency: "EUR",
      salary_period: "yearly",
      salary_min: 9000,
      salary_max: 1000,
    });
    expect(screen.getByRole("button", { name: /^apply$/i })).toBeDisabled();
    expect(screen.getByText(/less than or equal/i)).toBeInTheDocument();
  });

  it("enables Apply for a valid filter set", () => {
    renderSheet({ skills: ["python"], skills_exclude: ["php"] });
    expect(screen.getByRole("button", { name: /^apply$/i })).toBeEnabled();
  });
});
