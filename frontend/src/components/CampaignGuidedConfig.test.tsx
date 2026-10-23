import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { CampaignGuidedConfig } from "./CampaignGuidedConfig";
import { mockFetch } from "../test/mockFetch";

const schema = {
  schema_version: 1,
  fields: [
    { path: "limits.max_candidates", kind: "integer", required: true, nullable: false,
      collection: false, write_once: true },
    { path: "robustness_config.walk_forward.n_folds", kind: "integer", required: false,
      nullable: false, collection: false, write_once: true, default: 5 },
    { path: "robustness_config.monte_carlo.risk_of_ruin_ceiling", kind: "number",
      required: false, nullable: true, collection: false, write_once: true },
    { path: "robustness_config.monte_carlo.ruin_threshold_pct", kind: "number",
      required: false, nullable: false, collection: false, write_once: true,
      default: 50, default_literal: "50.0" },
    { path: "robustness_config.monte_carlo.methods", kind: "collection", required: false,
      nullable: false, collection: true, item_kind: "string", write_once: true,
      default: ["cost", "reorder", "bootstrap", "dropout"] },
    { path: "robustness_config.sensitivity.perturbations", kind: "collection", required: true,
      nullable: false, collection: true, write_once: true },
    { path: "robustness_config.sensitivity.perturbations[].name", kind: "string",
      required: true, nullable: false, collection: false, write_once: true },
    { path: "robustness_config.sensitivity.perturbations[].step", kind: "number",
      required: true, nullable: false, collection: false, write_once: true },
    { path: "robustness_config.optimization.axes", kind: "collection", required: true,
      nullable: false, collection: true, write_once: true, default: [] },
    { path: "robustness_config.optimization.axes[].name", kind: "string", required: true,
      nullable: false, collection: false, write_once: true },
    { path: "robustness_config.optimization.axes[].step", kind: "number", required: true,
      nullable: false, collection: false, write_once: true },
  ],
};

describe("CampaignGuidedConfig", () => {
  it("renders backend fields and omits untouched optional values instead of null", async () => {
    mockFetch(200, schema);
    const onLimits = vi.fn();
    const onRobustness = vi.fn();
    const user = userEvent.setup();
    render(<CampaignGuidedConfig onLimits={onLimits} onRobustness={onRobustness} />);

    const limit = await screen.findByLabelText("limits.max_candidates (required)");
    expect(screen.getByLabelText("robustness_config.walk_forward.n_folds")).toHaveValue(5);
    await user.type(limit, "12");

    const limits = JSON.parse(onLimits.mock.calls.at(-1)?.[0] as string);
    const robustness = JSON.parse(onRobustness.mock.calls.at(-1)?.[0] as string);
    expect(limits).toEqual({ max_candidates: 12 });
    expect(robustness.walk_forward.n_folds).toBe(5);
    expect(robustness.monte_carlo ?? {}).not.toHaveProperty("risk_of_ruin_ceiling");
    expect(robustness.monte_carlo.methods).toEqual(["cost", "reorder", "bootstrap", "dropout"]);
    expect(robustness.optimization.axes).toEqual([]);
    expect(onRobustness.mock.calls.at(-1)?.[0]).toContain('"ruin_threshold_pct":50.0');
  });

  it("builds write-once collections from backend child descriptors without raw JSON", async () => {
    mockFetch(200, schema);
    const onRobustness = vi.fn();
    const user = userEvent.setup();
    render(<CampaignGuidedConfig onLimits={vi.fn()} onRobustness={onRobustness} />);

    const perturbations = await screen.findByRole("group", {
      name: "robustness_config.sensitivity.perturbations (required)",
    });
    const axes = screen.getByRole("group", {
      name: "robustness_config.optimization.axes (required)",
    });
    expect(screen.queryByRole("textbox", { name: /perturbations \(required\)/ })).toBeNull();
    expect(document.querySelector("textarea")).toBeNull();

    await user.click(within(perturbations).getByRole("button", { name: "Add item" }));
    await user.type(within(perturbations).getByLabelText("name (required)"), "period");
    await user.type(within(perturbations).getByLabelText("step (required)"), "1");
    await user.click(within(axes).getByRole("button", { name: "Add item" }));
    await user.type(within(axes).getByLabelText("name (required)"), "lookback");
    await user.type(within(axes).getByLabelText("step (required)"), "2");

    const robustness = JSON.parse(onRobustness.mock.calls.at(-1)?.[0] as string);
    expect(robustness.sensitivity.perturbations).toEqual([{ name: "period", step: 1 }]);
    expect(robustness.optimization.axes).toEqual([{ name: "lookback", step: 2 }]);
  });
});

// Backend-shaped risk-policy descriptors (campaign_schema.py): no defaults, the
// format version as fixed metadata and the supported drawdown levels as choices.
const POLICY = "robustness_config.monte_carlo.risk_policy";
const policySchema = {
  schema_version: 1,
  fields: [
    ...schema.fields,
    { path: `${POLICY}.version`, kind: "integer", required: true, nullable: false,
      collection: false, write_once: true, fixed: 1 },
    { path: `${POLICY}.max_drawdown_pct`, kind: "number", required: true, nullable: false,
      collection: false, write_once: true },
    { path: `${POLICY}.drawdown_percentile`, kind: "integer", required: true, nullable: false,
      collection: false, write_once: true, choices: [50, 80, 90, 95] },
    { path: `${POLICY}.min_profit_p10_pct`, kind: "number", required: true, nullable: false,
      collection: false, write_once: true },
    { path: `${POLICY}.ruin_enabled`, kind: "boolean", required: true, nullable: false,
      collection: false, write_once: true },
    { path: `${POLICY}.ruin_critical_loss_pct`, kind: "number", required: true, nullable: true,
      collection: false, write_once: true },
    { path: `${POLICY}.ruin_max_frequency_pct`, kind: "number", required: true, nullable: true,
      collection: false, write_once: true },
  ],
};

function latestPolicy(onRobustness: ReturnType<typeof vi.fn>): Record<string, unknown> {
  const robustness = JSON.parse(onRobustness.mock.calls.at(-1)?.[0] as string);
  return robustness.monte_carlo.risk_policy;
}

describe("CampaignGuidedConfig declared risk policy", () => {
  it("starts with no risk value chosen and sends only the fixed format version", async () => {
    mockFetch(200, policySchema);
    const onRobustness = vi.fn();
    render(<CampaignGuidedConfig onLimits={vi.fn()} onRobustness={onRobustness} />);

    const group = await screen.findByRole("group", { name: "Monte Carlo risk policy (required)" });
    expect(within(group).getByText(/percentage of the initial capital/i)).toBeInTheDocument();
    expect(within(group).getByText(/whole evaluated period, not annualized/i)).toBeInTheDocument();
    expect(within(group).getByText("Policy format version: 1")).toBeInTheDocument();
    expect(within(group).queryByLabelText(/version/)).toBeNull();
    expect(within(group).getByLabelText(/Maximum drawdown/)).toHaveValue(null);
    expect(within(group).getByLabelText(/Minimum P10 net profit/)).toHaveValue(null);
    const level = within(group).getByLabelText(/Drawdown level/);
    expect(level).toHaveValue("");
    expect([...(level as HTMLSelectElement).options].map((option) => option.value))
      .toEqual(["", "50", "80", "90", "95"]);
    expect(within(group).getByLabelText(/Ruin limit/)).toHaveValue("");
    expect(latestPolicy(onRobustness)).toEqual({ version: 1 });
  });

  it("sends explicit nulls for both ruin values when ruin is declared off", async () => {
    mockFetch(200, policySchema);
    const onRobustness = vi.fn();
    const user = userEvent.setup();
    render(<CampaignGuidedConfig onLimits={vi.fn()} onRobustness={onRobustness} />);
    const group = await screen.findByRole("group", { name: "Monte Carlo risk policy (required)" });

    // TEST-ONLY operator values.
    await user.type(within(group).getByLabelText(/Maximum drawdown/), "20");
    await user.type(within(group).getByLabelText(/Minimum P10 net profit/), "-5");
    await user.selectOptions(within(group).getByLabelText(/Drawdown level/), "95");
    await user.selectOptions(within(group).getByLabelText(/Ruin limit/), "no");

    expect(within(group).getByLabelText(/Critical loss/)).toBeDisabled();
    expect(within(group).getByLabelText(/Maximum ruin frequency/)).toBeDisabled();
    expect(latestPolicy(onRobustness)).toEqual({
      version: 1, max_drawdown_pct: 20, min_profit_p10_pct: -5, drawdown_percentile: 95,
      ruin_enabled: false, ruin_critical_loss_pct: null, ruin_max_frequency_pct: null,
    });
  });

  it("requires both ruin values from the operator when ruin is declared on", async () => {
    mockFetch(200, policySchema);
    const onRobustness = vi.fn();
    const user = userEvent.setup();
    render(<CampaignGuidedConfig onLimits={vi.fn()} onRobustness={onRobustness} />);
    const group = await screen.findByRole("group", { name: "Monte Carlo risk policy (required)" });

    await user.selectOptions(within(group).getByLabelText(/Ruin limit/), "yes");
    expect(latestPolicy(onRobustness)).toEqual({ version: 1, ruin_enabled: true });
    // TEST-ONLY operator values.
    await user.type(within(group).getByLabelText(/Critical loss/), "40");
    await user.type(within(group).getByLabelText(/Maximum ruin frequency/), "5");
    expect(latestPolicy(onRobustness)).toEqual({
      version: 1, ruin_enabled: true, ruin_critical_loss_pct: 40, ruin_max_frequency_pct: 5,
    });
  });

  it("keeps a completed policy when an unrelated guided field changes", async () => {
    mockFetch(200, policySchema);
    const onRobustness = vi.fn();
    const user = userEvent.setup();
    render(<CampaignGuidedConfig onLimits={vi.fn()} onRobustness={onRobustness} />);
    const group = await screen.findByRole("group", { name: "Monte Carlo risk policy (required)" });
    await user.type(within(group).getByLabelText(/Maximum drawdown/), "20");
    await user.selectOptions(within(group).getByLabelText(/Ruin limit/), "no");
    const before = latestPolicy(onRobustness);

    await user.clear(screen.getByLabelText("robustness_config.walk_forward.n_folds"));
    await user.type(screen.getByLabelText("robustness_config.walk_forward.n_folds"), "6");

    expect(latestPolicy(onRobustness)).toEqual(before);
    const robustness = JSON.parse(onRobustness.mock.calls.at(-1)?.[0] as string);
    expect(robustness.walk_forward.n_folds).toBe(6);
    expect(robustness.monte_carlo).not.toHaveProperty("risk_of_ruin_ceiling");
  });
});
