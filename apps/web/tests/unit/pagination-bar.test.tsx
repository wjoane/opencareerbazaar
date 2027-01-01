import { describe, it, expect } from "vitest";
import { render, screen } from "@testing-library/react";
import {
  PaginationBar,
  computePageItems,
} from "@/features/jobs/components/pagination-bar";

describe("computePageItems", () => {
  it("returns 1..n when n <= 7", () => {
    expect(computePageItems(1, 5)).toEqual([1, 2, 3, 4, 5]);
  });
  it("ellipses on the right when current is near start", () => {
    expect(computePageItems(2, 10)).toEqual([1, 2, 3, 4, "…", 10]);
  });
  it("ellipses on the left when current is near end", () => {
    expect(computePageItems(9, 10)).toEqual([1, "…", 7, 8, 9, 10]);
  });
  it("ellipses both sides when current is middle", () => {
    expect(computePageItems(5, 10)).toEqual([1, "…", 4, 5, 6, "…", 10]);
  });
});

describe("<PaginationBar>", () => {
  it("disables first/prev on page 1", () => {
    render(<PaginationBar current={1} total={5} onChange={() => {}} />);
    expect(screen.getByRole("button", { name: /first/i })).toBeDisabled();
    expect(screen.getByRole("button", { name: /prev/i })).toBeDisabled();
  });
  it("disables next/last on last page", () => {
    render(<PaginationBar current={5} total={5} onChange={() => {}} />);
    expect(screen.getByRole("button", { name: /next/i })).toBeDisabled();
    expect(screen.getByRole("button", { name: /last/i })).toBeDisabled();
  });
  it("renders compact form on mobile prop", () => {
    render(
      <PaginationBar current={3} total={12} onChange={() => {}} compact />,
    );
    expect(screen.getByText("3 / 12")).toBeInTheDocument();
  });
});
