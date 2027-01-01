import { describe, it, expect } from "vitest";
import { render, screen } from "@testing-library/react";
import { PortalLink } from "@/features/jobs/components/portal-link";

describe("<PortalLink>", () => {
  it("opens in a new tab with safe rel attributes", () => {
    render(
      <PortalLink
        portalId="lever"
        portalName="Lever"
        filename="lever.svg"
        url="https://example.com/job/1"
      />,
    );
    const link = screen.getByRole("link", { name: /apply on Lever/i });
    expect(link).toHaveAttribute("href", "https://example.com/job/1");
    expect(link).toHaveAttribute("target", "_blank");
    expect(link).toHaveAttribute("rel", expect.stringContaining("noopener"));
    expect(link).toHaveAttribute("rel", expect.stringContaining("noreferrer"));
  });

  it("shows portal name and host", () => {
    render(
      <PortalLink
        portalId="x"
        portalName="X Co"
        filename={null}
        url="https://jobs.x.com/abc"
      />,
    );
    expect(screen.getByText("X Co")).toBeInTheDocument();
    expect(screen.getByText(/jobs\.x\.com/)).toBeInTheDocument();
  });

  it("does not render a clickable link for an unsafe (non-http) URL", () => {
    render(
      <PortalLink
        portalId="x"
        portalName="Sketchy"
        filename={null}
        url="javascript:alert(1)"
      />,
    );
    expect(screen.queryByRole("link")).not.toBeInTheDocument();
    expect(screen.getByText("Sketchy")).toBeInTheDocument();
    expect(screen.getByText(/link unavailable/i)).toBeInTheDocument();
  });
});
