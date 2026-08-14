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
