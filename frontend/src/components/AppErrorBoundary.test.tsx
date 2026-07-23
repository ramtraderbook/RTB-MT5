import { render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { AppErrorBoundary } from "./AppErrorBoundary";

function Exploding(): never {
  throw new Error("render blew up");
}

describe("AppErrorBoundary", () => {
  it("renders its children untouched while nothing throws", () => {
    render(
      <AppErrorBoundary>
        <p>healthy content</p>
      </AppErrorBoundary>,
    );
    expect(screen.getByText("healthy content")).toBeInTheDocument();
  });

  it("shows an honest message instead of a blank page when a child throws while rendering", () => {
    // React logs the caught error itself; silence it so the expected failure
    // does not look like a real test failure in the output.
    const consoleError = vi.spyOn(console, "error").mockImplementation(() => {});
    try {
      render(
        <AppErrorBoundary>
          <Exploding />
        </AppErrorBoundary>,
      );
      expect(screen.getByRole("alert")).toHaveTextContent("Unexpected application error");
    } finally {
      consoleError.mockRestore();
    }
  });
});
