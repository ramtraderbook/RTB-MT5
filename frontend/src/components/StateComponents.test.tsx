import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { EmptyState } from "./EmptyState";
import { Loading } from "./Loading";

describe("EmptyState", () => {
  it("uses the global empty style, keeps the caller's class and its text", () => {
    render(<EmptyState message="Nothing persisted." className="page-empty" />);
    const empty = screen.getByText("Nothing persisted.");
    expect(empty).toHaveClass("app-empty", "page-empty");
    expect(empty).not.toHaveAttribute("role");
  });

  it("announces only when asked and defaults its message", () => {
    render(<EmptyState announce />);
    const empty = screen.getByRole("status");
    expect(empty).toHaveTextContent("No data");
    expect(empty.className).toBe("app-empty");
  });
});

describe("Loading", () => {
  it("is a themed status paragraph with unchanged text", () => {
    render(<Loading />);
    const status = screen.getByRole("status");
    expect(status.tagName).toBe("P");
    expect(status).toHaveClass("app-loading");
    expect(status).toHaveTextContent("Loading…");
  });
});
