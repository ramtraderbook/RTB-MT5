import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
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

  it("explains backend failures and offers an honest page reload by default", () => {
    render(
      <ErrorMessage
        result={{ kind: "backendError", status: 500, message: "Backend error" }}
      />,
    );

    expect(screen.getByRole("alert")).toHaveTextContent(
      "The backend could not complete this request",
    );
    expect(screen.getByRole("button", { name: "Reload page" })).toBeInTheDocument();
  });

  it("omits the page reload when the caller keeps its own refresh control", () => {
    render(
      <ErrorMessage
        result={{ kind: "backendError", status: 0, message: "Network error" }}
        offerReload={false}
        className="custom-alert"
      />,
    );

    expect(screen.getByRole("alert")).toHaveTextContent("The backend could not be reached");
    expect(screen.getByRole("alert")).toHaveClass("custom-alert");
    expect(screen.queryByRole("button")).not.toBeInTheDocument();
  });

  it("invokes an operation-specific retry when one is supplied", async () => {
    const onRetry = vi.fn();
    const user = userEvent.setup();
    render(
      <ErrorMessage
        result={{ kind: "backendError", status: 500, message: "Backend error" }}
        onRetry={onRetry}
      />,
    );

    await user.click(screen.getByRole("button", { name: "Retry request" }));
    expect(onRetry).toHaveBeenCalledOnce();
  });

  it("does not offer an identical retry for a deterministic 4xx refusal", () => {
    render(
      <ErrorMessage
        result={{ kind: "backendError", status: 409, message: "Already exists" }}
        onRetry={() => {}}
      />,
    );

    expect(screen.queryByRole("button", { name: "Retry request" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Reload page" })).not.toBeInTheDocument();
  });

  it("themes every error branch as a danger alert and keeps the caller's class", () => {
    const results = [
      { kind: "notFound" as const, detail: "campaign" },
      { kind: "validationError" as const, fieldErrors: [{ field: "a", message: "b" }] },
      { kind: "backendError" as const, status: 500, message: "Backend error" },
    ];
    for (const result of results) {
      const { unmount } = render(<ErrorMessage result={result} className="page-alert" />);
      const alert = screen.getByRole("alert");
      expect(alert).toHaveClass("app-alert", "app-alert-danger", "page-alert");
      unmount();
    }
    render(<ErrorMessage result={{ kind: "notFound", detail: "x" }} />);
    expect(screen.getByRole("alert").className).toBe("app-alert app-alert-danger");
  });

  it("gives startup guidance when no valid response is available", () => {
    render(
      <ErrorMessage
        result={{ kind: "backendError", status: 0, message: "Network error" }}
      />,
    );

    expect(screen.getByRole("alert")).toHaveTextContent(
      "The backend could not be reached",
    );
  });
});
