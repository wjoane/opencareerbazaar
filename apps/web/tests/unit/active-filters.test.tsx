import { describe, it, expect, vi } from "vitest";
import { render, screen, fireEvent } from "@testing-library/react";
import { ActiveFilters } from "@/features/jobs/components/active-filters";
import type { FilterState } from "@/features/jobs/filter-schema";

const state = (filters: FilterState["filters"]): FilterState => ({
  filters,
  sort: { field: "posted_at", direction: "desc" },
  page: 3,
});

describe("<ActiveFilters>", () => {
  it("renders nothing when there are no active filters", () => {
    const { container } = render(
      <ActiveFilters state={state({})} onChange={vi.fn()} />,
    );
    expect(container).toBeEmptyDOMElement();
  });

  it("renders a chip per active filter plus Clear all", () => {
    render(
      <ActiveFilters
        state={state({
          employment_type: ["full_time"],
          remote_policy: ["remote"],
        })}
        onChange={vi.fn()}
      />,
    );
    expect(screen.getByText("Full-time")).toBeInTheDocument();
    expect(screen.getByText("Remote")).toBeInTheDocument();
    expect(
      screen.getByRole("button", { name: /clear all/i }),
    ).toBeInTheDocument();
  });

  it("removes one value and resets to page 1 when a chip is dismissed", () => {
    const onChange = vi.fn();
    render(
      <ActiveFilters
        state={state({ employment_type: ["full_time", "contract"] })}
        onChange={onChange}
      />,
    );
    fireEvent.click(screen.getByRole("button", { name: /remove full-time/i }));
    expect(onChange).toHaveBeenCalledWith(
      expect.objectContaining({
        filters: { employment_type: ["contract"] },
        page: 1,
      }),
    );
  });

  it("clears all filters but keeps the sort when Clear all is clicked", () => {
    const onChange = vi.fn();
    render(
      <ActiveFilters
        state={state({ skills: ["python"], remote_policy: ["remote"] })}
        onChange={onChange}
      />,
    );
    fireEvent.click(screen.getByRole("button", { name: /clear all/i }));
    expect(onChange).toHaveBeenCalledWith({
      filters: {},
      sort: { field: "posted_at", direction: "desc" },
      page: 1,
    });
  });
});
