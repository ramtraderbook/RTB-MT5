import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { ErrorMessage } from "./ErrorMessage";

describe("ErrorMessage", () => {
  it("renders every field error even when multiple errors share the same field name (no key collision drop)", () => {
    render(
      <ErrorMessage
        result={{
          kind: "validationError",
          fieldErrors: [
            { field: "window_start_utc", message: "invalid format" },
            { field: "window_start_utc", message: "must be before window_end_utc" },
          ],
        }}
      />,
    );
    expect(screen.getByText(/window_start_utc: invalid format/)).toBeInTheDocument();
    expect(screen.getByText(/window_start_utc: must be before window_end_utc/)).toBeInTheDocument();
  });

  it("explains backend failures and offers a retry action", () => {
    render(
      <ErrorMessage
        result={{ kind: "backendError", status: 500, message: "Backend error" }}
      />,
    );

    expect(screen.getByRole("alert")).toHaveTextContent(
      "The backend could not complete this request",
    );
    expect(screen.getByRole("button", { name: "Retry" })).toBeInTheDocument();
  });

  it("gives startup guidance when no valid response is available", () => {
    render(
      <ErrorMessage
        result={{ kind: "backendError", status: 0, message: "Network error" }}
      />,
    );

    expect(screen.getByRole("alert")).toHaveTextContent(
      "Check that the backend is running",
    );
  });
});
