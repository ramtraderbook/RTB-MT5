import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { KeyValueTable } from "./KeyValueTable";

describe("KeyValueTable", () => {
  it("renders a null scalar field as a blank marker, not the literal string 'null'", () => {
    render(<KeyValueTable data={{ blocked_reason: null, verdict: "OK" }} />);
    expect(screen.getByText("—")).toBeInTheDocument();
    expect(screen.queryByText("null")).not.toBeInTheDocument();
  });

  it("still renders non-null scalar and object fields normally", () => {
    render(<KeyValueTable data={{ id: 1, metrics: { sharpe: 1.1 } }} />);
    expect(screen.getByText("1")).toBeInTheDocument();
    expect(screen.getByText(/"sharpe": 1.1/)).toBeInTheDocument();
  });

  it("marks its table for the shared key-value styling", () => {
    const { container } = render(<KeyValueTable data={{ id: 1 }} />);
    expect(container.querySelector("table")).toHaveClass("key-value-table");
  });
});
