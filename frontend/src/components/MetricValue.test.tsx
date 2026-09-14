import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";
import { MetricValue } from "./MetricValue";

describe("MetricValue", () => {
  it("formats finite non-integers conservatively without changing values or units", () => {
    render(<>
      <MetricValue value={1.234567} unit="account currency" />
      <MetricValue value={0.00001} unit="ratio" />
      <MetricValue value={-0.00001} />
      <MetricValue value={0.125} unit="ratio" />
    </>);

    expect(screen.getByText("1.2346 account currency")).toBeInTheDocument();
    expect(screen.getByText("0.00001 ratio")).toBeInTheDocument();
    expect(screen.getByText("-0.00001")).toBeInTheDocument();
    expect(screen.getByText("0.125 ratio")).toBeInTheDocument();
    expect(screen.queryByText("12.5%")).not.toBeInTheDocument();
  });

  it("preserves exact integers, strings, booleans, and unavailable values", () => {
    render(<>
      <MetricValue value={42} />
      <MetricValue value={0} />
      <MetricValue value="source value" unit="unknown unit" />
      <MetricValue value={false} />
      <MetricValue value={null} />
      <MetricValue value={Number.POSITIVE_INFINITY} />
      <MetricValue value={Number.NaN} />
    </>);

    expect(screen.getByText("42")).toBeInTheDocument();
    expect(screen.getByText("0")).toBeInTheDocument();
    expect(screen.getByText("source value unknown unit")).toBeInTheDocument();
    expect(screen.getByText("false")).toBeInTheDocument();
    expect(screen.getAllByText("Unavailable")).toHaveLength(3);
  });

  it("reveals a rounded value's exact raw value and unit through a keyboard action", async () => {
    const user = userEvent.setup();
    render(<MetricValue value={1.234567} unit="ratio" />);

    expect(screen.getByText("1.2346 ratio")).toBeInTheDocument();
    expect(screen.queryByText("Exact value: 1.234567 ratio")).not.toBeInTheDocument();
    await user.tab();
    await user.keyboard("{Enter}");
    expect(screen.getByText("Exact value: 1.234567 ratio")).toBeVisible();
  });
});
