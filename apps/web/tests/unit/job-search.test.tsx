import { afterEach, describe, expect, it, vi } from "vitest";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";

vi.mock("@/features/jobs/api", () => ({ listClusterPortals: vi.fn() }));

import { listClusterPortals, type ClusterFilters } from "@/features/jobs/api";
import { JobSearch } from "@/features/jobs/components/job-search";

function renderSearch(filters: ClusterFilters) {
  vi.mocked(listClusterPortals).mockResolvedValue({
    portals: [
      {
        portal_id: "remotive",
        portal_name: "Remotive",
        portal_icon_filename: null,
      },
    ],
  });
  const onChange = vi.fn();
  render(
    <QueryClientProvider client={new QueryClient()}>
      <JobSearch filters={filters} onChange={onChange} />
    </QueryClientProvider>,
  );
  return onChange;
}

describe("<JobSearch>", () => {
  afterEach(() => vi.resetAllMocks());

  it("searches on Enter and keeps the other filters", async () => {
    const onChange = renderSearch({ seniority: ["senior"] });

    await userEvent.type(
      screen.getByLabelText("Search jobs"),
      " python kafka {Enter}",
    );

    expect(onChange).toHaveBeenCalledWith({
      seniority: ["senior"],
      q: "python kafka",
    });
  });

  it("clears the keywords when the field is emptied", async () => {
    const onChange = renderSearch({ q: "python" });

    await userEvent.clear(screen.getByLabelText("Search jobs"));
    await userEvent.click(screen.getByRole("button", { name: "Search" }));

    expect(onChange).toHaveBeenCalledWith({ q: undefined });
  });

  it("filters by portal", async () => {
    const onChange = renderSearch({});

    await userEvent.click(screen.getByRole("button", { name: /portal/i }));
    await userEvent.click(
      await screen.findByRole("checkbox", { name: "Remotive" }),
    );

    expect(onChange).toHaveBeenCalledWith({ portal_ids: ["remotive"] });
  });
});
