import { describe, it, expect } from "vitest";
import { render, screen, fireEvent } from "@testing-library/react";
import { PortalIcon } from "@/features/jobs/components/portal-icon";

describe("<PortalIcon>", () => {
  it("renders an <img> when filename is provided", () => {
    render(
      <PortalIcon
        filename="lever.svg"
        portalId="lever"
        portalName="Lever board"
      />,
    );
    const img = screen.getByRole("img");
    expect(img).toHaveAttribute(
      "src",
      expect.stringContaining("/portal-icons/lever.svg"),
    );
    expect(img).toHaveAttribute("alt", "Lever board");
  });

  it("renders monogram when filename is null", () => {
    render(<PortalIcon filename={null} portalId="ashby" portalName="Ashby" />);
    expect(screen.getByLabelText("Ashby")).toHaveTextContent("AS");
  });

  it("computes monogram as first two characters, uppercased, of portal name", () => {
    render(
      <PortalIcon filename={null} portalId="workew" portalName="workew" />,
    );
    expect(screen.getByLabelText("workew")).toHaveTextContent("WO");
  });

  it("falls back to monogram when the image errors", () => {
    render(
      <PortalIcon filename="missing.svg" portalId="x" portalName="Lever" />,
    );
    fireEvent.error(screen.getByRole("img"));
    expect(screen.getByLabelText("Lever")).toHaveTextContent("LE");
  });
});
