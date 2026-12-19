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
  it("offers true walk-forward without applying it until requested", async () => {
    const config = { mode: "ANCHORED", train_days: 545, validation_days: 182, step_days: 182,
      n_windows: 4, min_trades_per_forward_window: 10, min_profitable_fold_fraction: 0.75,
      max_fold_profit_share: 0.5, funnel_stage: true };
    const fields = Object.entries(config).map(([name, value]) => ({
      path: `robustness_config.true_walk_forward.${name}`,
      kind: typeof value === "boolean" ? "boolean" : typeof value === "number" ? "number" : "string",
      required: false, nullable: false, collection: false, write_once: true,
    }));
    const policy = { policy_version: "v1", walk_forward: { n_folds: 5, min_fold_days: 230,
      min_trades_per_fold: 10, min_profitable_fold_fraction: 0.60, max_fold_profit_share: 0.50 },
      true_walk_forward: { config, reason: null } };
    vi.stubGlobal("fetch", vi.fn(async (input: RequestInfo | URL) => new Response(JSON.stringify(
      String(input).includes("walk-forward-policy") ? policy : { ...schema, fields: [...schema.fields, ...fields] }))));
    const onRobustness = vi.fn();
    const user = userEvent.setup();
    render(<CampaignGuidedConfig onLimits={vi.fn()} onRobustness={onRobustness}
      timeframe="H1" trainStart="2020-01-01" oosStart="2025-01-01" />);
    const apply = await screen.findByRole("button", { name: "Apply recommended true walk-forward (funnel stage)" });
    expect(screen.getByText(/4 windows × \(shortlist \+ 1\) Model4 runs/)).toBeInTheDocument();
    expect(screen.getByText("Mode").nextElementSibling).toHaveTextContent("Anchored");
    expect(screen.getByText("Profitable windows required").nextElementSibling).toHaveTextContent("75 %");
    expect(screen.getByText("Funnel stage").nextElementSibling).toHaveTextContent("Enabled");
    expect(screen.getByLabelText("robustness_config.true_walk_forward.funnel_stage")).not.toBeChecked();
    await user.click(apply);
    expect(screen.getByLabelText("robustness_config.true_walk_forward.funnel_stage")).toBeChecked();
    expect(JSON.parse(onRobustness.mock.calls.at(-1)?.[0] as string).true_walk_forward).toEqual(config);
  });

  it("shows the backend reason when true walk-forward is unavailable", async () => {
    const policy = { policy_version: "v1", walk_forward: { n_folds: 3, min_fold_days: 230,
      min_trades_per_fold: 10, min_profitable_fold_fraction: 0.60, max_fold_profit_share: 0.60 },
      true_walk_forward: { config: null, reason: "timeframe not supported" } };
    vi.stubGlobal("fetch", vi.fn(async (input: RequestInfo | URL) => new Response(JSON.stringify(
      String(input).includes("walk-forward-policy") ? policy : schema))));
    render(<CampaignGuidedConfig onLimits={vi.fn()} onRobustness={vi.fn()}
      timeframe="H4" trainStart="2020-01-01" oosStart="2025-01-01" />);
    expect(await screen.findByText(/timeframe not supported/)).toBeInTheDocument();
    expect(screen.getByText("Maximum profit share in one fold").nextElementSibling).toHaveTextContent("60 %");
    expect(screen.queryByRole("button", { name: "Apply recommended true walk-forward (funnel stage)" })).not.toBeInTheDocument();
  });
  it("offers the resolved policy without overwriting edited folds until applied", async () => {
    const policy = { policy_version: "classic-wf-policy-v1", walk_forward: {
      n_folds: 6, min_fold_days: 230, min_trades_per_fold: 10,
      min_profitable_fold_fraction: 0.60, max_fold_profit_share: 0.50,
    } };
    const fullSchema = { ...schema, fields: [...schema.fields, ...[
      "min_fold_days", "min_trades_per_fold", "min_profitable_fold_fraction", "max_fold_profit_share",
    ].map((name) => ({ path: `robustness_config.walk_forward.${name}`, kind: "number",
      required: false, nullable: false, collection: false, write_once: true }))] };
    vi.stubGlobal("fetch", vi.fn(async (input: RequestInfo | URL) => new Response(
      JSON.stringify(String(input).includes("walk-forward-policy") ? policy : fullSchema),
      { status: 200, headers: { "Content-Type": "application/json" } },
    )));
    const onRobustness = vi.fn();
    const user = userEvent.setup();
    render(<CampaignGuidedConfig onLimits={vi.fn()} onRobustness={onRobustness}
      timeframe="M15" trainStart="2020-01-01" oosStart="2025-01-01" />);
    const folds = await screen.findByLabelText("robustness_config.walk_forward.n_folds");
    await user.clear(folds);
    await user.type(folds, "4");
    expect(folds).toHaveValue(4);
    const apply = await screen.findByRole("button", { name: "Apply recommended walk-forward policy (classic-wf-policy-v1)" });
    expect(String(vi.mocked(fetch).mock.calls.find(([url]) => String(url).includes("walk-forward-policy"))?.[0]))
      .toContain("train_end=2025-01-01");
    expect(screen.getByText(/50% \(65%\/60% for 2\/3 folds\)/)).toBeInTheDocument();
    expect(screen.getByText("Minimum days per fold").nextElementSibling).toHaveTextContent("230");
    expect(screen.getByText("Profitable folds required").nextElementSibling).toHaveTextContent("60 %");
    expect(screen.getByText("Maximum profit share in one fold").nextElementSibling).toHaveTextContent("50 %");
    await user.click(apply);
    expect(folds).toHaveValue(6);
    expect(JSON.parse(onRobustness.mock.calls.at(-1)?.[0] as string).walk_forward).toEqual(policy.walk_forward);
  });

  it("shows the backend refusal and preserves the explicit config", async () => {
    vi.stubGlobal("fetch", vi.fn(async (input: RequestInfo | URL) => {
      const policy = String(input).includes("walk-forward-policy");
      return new Response(JSON.stringify(policy ? { detail: "Insufficient history" } : schema),
        { status: policy ? 422 : 200, headers: { "Content-Type": "application/json" } });
    }));
    const onRobustness = vi.fn();
    render(<CampaignGuidedConfig onLimits={vi.fn()} onRobustness={onRobustness}
      timeframe="M15" trainStart="2020-01-01" oosStart="2021-01-01" />);
    expect(await screen.findByText("Insufficient history")).toBeInTheDocument();
    expect(screen.getByLabelText("robustness_config.walk_forward.n_folds")).toHaveValue(5);
    expect(JSON.parse(onRobustness.mock.calls.at(-1)?.[0] as string).walk_forward.n_folds).toBe(5);
  });
  it("ignores an outdated policy response after timeframe and dates change", async () => {
    const pending: Array<(value: Response) => void> = [];
    vi.stubGlobal("fetch", vi.fn((input: RequestInfo | URL) => {
      if (String(input).includes("walk-forward-policy")) return new Promise<Response>((resolve) => pending.push(resolve));
      return Promise.resolve(new Response(JSON.stringify(schema)));
    }));
    const policy = (n: number) => new Response(JSON.stringify({ policy_version: "classic-wf-policy-v1",
      walk_forward: { n_folds: n, min_fold_days: 230, min_trades_per_fold: 10,
        min_profitable_fold_fraction: 0.60, max_fold_profit_share: 0.50 } }));
    const callbacks = { onLimits: vi.fn(), onRobustness: vi.fn() };
    const { rerender } = render(<CampaignGuidedConfig {...callbacks} timeframe="M15"
      trainStart="2020-01-01" oosStart="2025-01-01" />);
    await screen.findByLabelText("robustness_config.walk_forward.n_folds");
    rerender(<CampaignGuidedConfig {...callbacks} timeframe="H1"
      trainStart="2019-01-01" oosStart="2024-01-01" />);
    expect(pending).toHaveLength(2);
    pending[1](policy(5));
    expect((await screen.findByText("Folds")).nextElementSibling).toHaveTextContent("5");
    pending[0](policy(6));
    await new Promise((resolve) => setTimeout(resolve, 0));
    expect(screen.getByText("Folds").nextElementSibling).toHaveTextContent("5");
  });

  it("publishes the mandatory distribution policy for step-based sensitivity", async () => {
    mockFetch(200, schema);
    const onRobustness = vi.fn();
    render(<CampaignGuidedConfig onLimits={vi.fn()} onRobustness={onRobustness} />);
    await screen.findByText("Neighbor distribution: ≥80% profitable, median ≥50% of the selected point, 25th percentile > 0; the worst neighbor is reported but does not veto.");
    const sensitivity = JSON.parse(onRobustness.mock.calls.at(-1)?.[0] as string).sensitivity;
    expect(sensitivity.criterion).toEqual({ version: "distribution-v1" });
    expect(sensitivity.mode).toBe("distribution-oat-v1");
  });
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

// Backend-shaped cost-stress descriptors (campaign_schema.py, T4.3): every
// operational value blank and required; only the protocol version and the one
// supported clock basis are fixed metadata; the calendar is seven positions.
const COST = "robustness_config.monte_carlo.cost_stress";
const WEEKDAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"];
const costField = (name: string, kind: string, extra: Record<string, unknown> = {}) => ({
  path: `${COST}.${name}`, kind, required: true, nullable: false, collection: false,
  write_once: true, ...extra,
});
const costSchema = {
  schema_version: 1,
  fields: [
    ...schema.fields,
    costField("version", "integer", { fixed: 1 }),
    costField("account_currency", "string"),
    costField("spread_extra_points_min", "number"),
    costField("spread_extra_points_max", "number"),
    costField("swap_extra_per_lot_night_min", "number"),
    costField("swap_extra_per_lot_night_max", "number"),
    costField("clock_basis", "string", { fixed: "broker_server" }),
    costField("rollover_cutoff", "string"),
    costField("cutoff_weekday_multipliers", "collection",
      { collection: true, item_kind: "integer", positions: WEEKDAYS }),
    costField("valid_from", "string"),
    costField("valid_to", "string"),
    costField("source", "string"),
    costField("observed_at_utc", "string"),
  ],
};

// TEST-ONLY sourced values for one synthetic declaration; never defaults.
const TEST_COST = {
  account_currency: "USD", spread_extra_points_min: "1", spread_extra_points_max: "3",
  swap_extra_per_lot_night_min: "0.1", swap_extra_per_lot_night_max: "0.4",
  rollover_cutoff: "00:00", valid_from: "2015-01-01", valid_to: "2030-12-31",
  source: "test fixture: synthetic broker cost sheet", observed_at_utc: "2015-01-01T00:00:00Z",
};
const TEST_CALENDAR = ["1", "1", "1", "3", "1", "0", "0"];

function latestRobustness(onRobustness: ReturnType<typeof vi.fn>): Record<string, any> {
  return JSON.parse(onRobustness.mock.calls.at(-1)?.[0] as string);
}

async function costGroup() {
  return screen.findByRole("group", { name: "Monte Carlo cost stress (required)" });
}

describe("CampaignGuidedConfig declared cost stress", () => {
  it("starts blank and publishes no cost declaration until a value is entered", async () => {
    mockFetch(200, costSchema);
    const onRobustness = vi.fn();
    render(<CampaignGuidedConfig onLimits={vi.fn()} onRobustness={onRobustness} />);
    const group = await costGroup();

    expect(within(group).getByText("Cost stress format version: 1")).toBeInTheDocument();
    expect(within(group).getByText("Clock basis: broker_server")).toBeInTheDocument();
    for (const name of Object.keys(TEST_COST)) {
      expect(within(group).getByTestId(`cost-${name}`)).toHaveValue(
        name.includes("points") || name.includes("night") ? null : "");
    }
    const days = WEEKDAYS.map((day) =>
      within(group).getByLabelText(new RegExp(`^${day[0].toUpperCase()}${day.slice(1)}`)));
    expect(days).toHaveLength(7);
    days.forEach((input) => expect(input).toHaveValue(null));
    // Nothing entered: no protocol-only shell masquerades as a declaration.
    expect(latestRobustness(onRobustness).monte_carlo).not.toHaveProperty("cost_stress");
  });

  it("publishes the canonical declaration with the calendar in weekday order", async () => {
    mockFetch(200, costSchema);
    const onRobustness = vi.fn();
    const user = userEvent.setup();
    render(<CampaignGuidedConfig onLimits={vi.fn()} onRobustness={onRobustness} />);
    const group = await costGroup();

    for (const [name, value] of Object.entries(TEST_COST)) {
      await user.type(within(group).getByTestId(`cost-${name}`), value);
    }
    for (const [index, day] of WEEKDAYS.entries()) {
      await user.type(within(group).getByTestId(`cost-weekday-${day}`), TEST_CALENDAR[index]);
    }

    expect(latestRobustness(onRobustness).monte_carlo.cost_stress).toEqual({
      version: 1, account_currency: "USD", spread_extra_points_min: 1,
      spread_extra_points_max: 3, swap_extra_per_lot_night_min: 0.1,
      swap_extra_per_lot_night_max: 0.4, clock_basis: "broker_server",
      rollover_cutoff: "00:00", cutoff_weekday_multipliers: [1, 1, 1, 3, 1, 0, 0],
      valid_from: "2015-01-01", valid_to: "2030-12-31",
      source: "test fixture: synthetic broker cost sheet",
      observed_at_utc: "2015-01-01T00:00:00Z",
    });
  });

  it("omits a partial calendar instead of shifting or zero-filling it", async () => {
    mockFetch(200, costSchema);
    const onRobustness = vi.fn();
    const user = userEvent.setup();
    render(<CampaignGuidedConfig onLimits={vi.fn()} onRobustness={onRobustness} />);
    const group = await costGroup();

    await user.type(within(group).getByTestId("cost-account_currency"), "USD");
    for (const [index, day] of WEEKDAYS.entries()) {
      if (day === "wednesday") continue;
      await user.type(within(group).getByTestId(`cost-weekday-${day}`), TEST_CALENDAR[index]);
    }

    const cost = latestRobustness(onRobustness).monte_carlo.cost_stress;
    expect(cost).toEqual({ version: 1, account_currency: "USD", clock_basis: "broker_server" });
    expect(cost).not.toHaveProperty("cutoff_weekday_multipliers");
    expect(cost).not.toHaveProperty("spread_extra_points_min");
  });

  it("keeps the non-cost fields and the risk policy exactly as before", async () => {
    mockFetch(200, { schema_version: 1, fields: [...policySchema.fields,
      ...costSchema.fields.slice(schema.fields.length)] });
    const onRobustness = vi.fn();
    const user = userEvent.setup();
    render(<CampaignGuidedConfig onLimits={vi.fn()} onRobustness={onRobustness} />);
    await costGroup();
    const policy = screen.getByRole("group", { name: "Monte Carlo risk policy (required)" });
    await user.type(within(policy).getByLabelText(/Maximum drawdown/), "20");

    const robustness = latestRobustness(onRobustness);
    expect(robustness.monte_carlo.risk_policy).toEqual({ version: 1, max_drawdown_pct: 20 });
    expect(robustness.monte_carlo.methods).toEqual(["cost", "reorder", "bootstrap", "dropout"]);
    expect(robustness.walk_forward.n_folds).toBe(5);
    expect(robustness.monte_carlo).not.toHaveProperty("cost_stress");
    expect(screen.queryByLabelText(new RegExp(`${COST}`))).toBeNull();
  });
});
