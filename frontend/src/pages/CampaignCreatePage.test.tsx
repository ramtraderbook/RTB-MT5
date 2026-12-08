import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, it, vi } from "vitest";
import { CampaignCreatePage } from "./CampaignCreatePage";
import { mockFetchByPath } from "../test/mockFetch";
import { campaignResponse } from "../test/fixtures";


function mockCampaignFetch(status: number, body: unknown): void {
  mockFetchByPath({
    "/campaigns/creation-schema": { status: 200, body: { schema_version: 1, fields: [] } },
    "/execution-profiles": { status: 200, body: [{
      id: 7, schema_version: 2, model: 4, profile_sha256: "a".repeat(64),
      recorded_at_utc: "2026-08-16T00:00:00Z", readiness: "READY", blockers: [],
      fields: {
        deposit: { value: 10000, source_kind: "declared", source_identity: "operator",
          verification: "verified" },
        symbol: { value: "EURUSD", source_kind: "observed", source_identity: "research_01",
          verification: "verified" },
      },
    }] },
    "/execution-profiles/compatibility": { status: 200, body: [{
      profile_id: 7, compatible: true, blockers: [],
    }] },
    "/campaigns": { status, body },
  });
}

function campaignPostCalls(): unknown[][] {
  return (globalThis.fetch as unknown as { mock: { calls: unknown[][] } }).mock.calls
    .filter((call) => (call[1] as RequestInit | undefined)?.method === "POST" &&
      String(call[0]).endsWith("/campaigns"));
}

function compatibilityRequestBodies(): Record<string, unknown>[] {
  return (globalThis.fetch as unknown as { mock: { calls: unknown[][] } }).mock.calls
    .filter((call) => String(call[0]).endsWith("/execution-profiles/compatibility"))
    .map((call) => JSON.parse((call[1] as RequestInit).body as string));
}

function renderPage() {
  return render(
    <MemoryRouter>
      <CampaignCreatePage />
    </MemoryRouter>,
  );
}

it("uses the responsive form grid", () => {
  const { container } = renderPage();
  expect(container.querySelector("form")).toHaveClass("form-grid");
});

const LIMITS_JSON = JSON.stringify({
  max_candidates: 10,
  max_generations: 5,
  max_optimization_passes: 3,
  max_campaign_runtime_seconds: 3600,
  max_parameter_count: 4,
  max_strategy_complexity_score: 100,
});

const ROBUSTNESS_JSON = JSON.stringify({
  walk_forward: { n_folds: 4 },
  sensitivity: { perturbations: [{ name: "InpPeriod", step: 1 }] },
  monte_carlo: { n_simulations: 500 },
  optimization: { axes: [{ name: "InpPeriod", step: 1 }] },
});

/** `userEvent.type` interprets `{` as its own key-descriptor syntax, so
 * every JSON body here is entered with `paste` — which inserts the text
 * verbatim. Typing them would silently mangle the very fields under
 * test. */
async function pasteInto(
  user: ReturnType<typeof userEvent.setup>,
  label: string,
  text: string,
) {
  const field = screen.getByLabelText(label);
  await user.clear(field);
  await user.click(field);
  await user.paste(text);
}

/** Today as `YYYYMMDD-`, computed INDEPENDENTLY of the page.
 *
 * Deliberately not imported from `CampaignCreatePage`: a test that took
 * the value from the code under test would agree with the page even if
 * the page built the prefix wrongly — from a UTC date, say, which shows
 * an evening session west of Greenwich tomorrow's stamp. Two
 * implementations that must produce the same string is the point. */
function todayPrefix(): string {
  const now = new Date();
  const month = String(now.getMonth() + 1).padStart(2, "0");
  const day = String(now.getDate()).padStart(2, "0");
  return `${now.getFullYear()}${month}${day}-`;
}

async function fillForm(user: ReturnType<typeof userEvent.setup>, waitForProfile = true) {
  // TYPED ONTO THE PREFILL, not into an empty box: the field opens
  // carrying today's `YYYYMMDD-` so the operator supplies only the name
  // part. Asserting the SUBMITTED id below therefore asserts the prefix
  // reached the request, which is the whole point of prefilling.
  await user.type(screen.getByLabelText("Campaign ID"), "camp-1");
  await user.type(screen.getByLabelText("Symbol"), "EURUSD");
  await user.type(screen.getByLabelText("Timeframe"), "H1");
  await user.type(screen.getByLabelText("Train start (UTC)"), "2026-01-01");
  await user.type(screen.getByLabelText("Train end (UTC)"), "2026-02-01");
  await user.type(screen.getByLabelText("Validation start (UTC)"), "2026-02-01");
  await user.type(screen.getByLabelText("Validation end (UTC)"), "2026-03-01");
  await user.type(screen.getByLabelText("OOS start (UTC)"), "2026-03-01");
  await user.type(screen.getByLabelText("OOS end (UTC)"), "2026-04-01");
  await pasteInto(user, "Limits (JSON)", LIMITS_JSON);
  await pasteInto(user, "Robustness config (JSON)", ROBUSTNESS_JSON);
  if (waitForProfile) {
    await waitFor(() => expect(screen.getByLabelText("Execution profile")).toHaveValue("7"));
  }
  await user.click(screen.getByLabelText("I confirm this write-once campaign pin"));
}

function submittedBody(): Record<string, unknown> {
  const call = campaignPostCalls()[0];
  const init = call[1] as RequestInit;
  return JSON.parse(init.body as string);
}

describe("CampaignCreatePage", () => {
  it("shows stored profile provenance without selecting before scope is complete", async () => {
    mockCampaignFetch(201, campaignResponse());
    renderPage();
    expect(await screen.findByLabelText("Execution profile")).toHaveValue("");
    expect(screen.getByText("deposit")).toBeInTheDocument();
    expect(screen.getByText(/10000 \| declared \| verified \| operator/)).toBeInTheDocument();
    expect(screen.queryByLabelText("Execution profile (JSON)")).not.toBeInTheDocument();
  });

  it("shows stored blockers and lets an inconclusive profile be inspected but not used", async () => {
    mockFetchByPath({
      "/campaigns/creation-schema": { status: 200, body: { schema_version: 1, fields: [] } },
      "/execution-profiles": { status: 200, body: [{
        id: 9, schema_version: 1, model: 4, profile_sha256: "b".repeat(64),
        recorded_at_utc: "2026-08-16T00:00:00Z", readiness: "INCONCLUSIVE",
        blockers: ["Profile is legacy; run doctor to capture complete evidence."],
        fields: { symbol: { value: "EURUSD", source_kind: "observed",
          source_identity: "research_01", verification: "unverified" } },
      }] },
    });
    renderPage();

    expect(await screen.findByText("No stored profile is READY.", { exact: false }))
      .toBeInTheDocument();
    expect(screen.getByLabelText("Inspect stored profile")).toHaveValue("9");
    expect(screen.getAllByText(/Profile is legacy/).length).toBeGreaterThan(0);
    expect(screen.getByLabelText("Execution profile")).toHaveValue("");
    expect(screen.getByRole("option", { name: "Complete campaign scope to check compatibility" })).toBeInTheDocument();
    expect(screen.getByText(/EURUSD \| observed \| unverified \| research_01/))
      .toBeInTheDocument();
  });

  it("shows an actionable error when stored profiles cannot be loaded", async () => {
    mockFetchByPath({
      "/campaigns/creation-schema": { status: 200, body: { schema_version: 1, fields: [] } },
      "/execution-profiles": { status: 500, body: { detail: "hidden" } },
    });
    renderPage();

    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("Stored profiles could not be loaded");
    expect(alert).toHaveTextContent("Check the backend connection");
    expect(alert).toHaveTextContent("run doctor");
  });

  it("shows backend-owned incompatibility reasons and offers no invalid profile", async () => {
    mockFetchByPath({
      "/campaigns/creation-schema": { status: 200, body: { schema_version: 1, fields: [] } },
      "/execution-profiles": { status: 200, body: [{
        id: 7, schema_version: 2, model: 4, profile_sha256: "a".repeat(64),
        recorded_at_utc: "2026-08-16T00:00:00Z", readiness: "READY", blockers: [],
        fields: { symbol: { value: "EURUSD" } },
      }] },
      "/execution-profiles/compatibility": { status: 200, body: [{
        profile_id: 7, compatible: false,
        blockers: ["evaluation dataset period differs from required campaign scope"],
      }] },
    });
    const user = userEvent.setup();
    renderPage();
    await fillForm(user, false);

    expect(screen.getAllByRole("alert").some((item) =>
      item.textContent?.includes("No READY stored profile matches this campaign scope"))).toBe(true);
    expect(screen.getAllByRole("alert").some((item) =>
      item.textContent?.includes("period differs"))).toBe(true);
    expect(screen.getByLabelText("Execution profile")).toHaveValue("");
    expect(screen.getByLabelText("Inspect stored profile")).toHaveValue("7");
  });

  it("checks compatibility without the screening-only field", async () => {
    mockCampaignFetch(201, campaignResponse());
    const user = userEvent.setup();
    renderPage();
    await fillForm(user);

    await waitFor(() => expect(compatibilityRequestBodies().length).toBeGreaterThan(0));
    expect(compatibilityRequestBodies().every((body) =>
      !Object.hasOwn(body, "screening_opt_in"),
    )).toBe(true);
  });

  it("ignores a stale compatibility response after the scope changes", async () => {
    const pending: Array<(response: Response) => void> = [];
    const response = (body: unknown) => new Response(JSON.stringify(body));
    const profiles = [7, 8].map((id) => ({
      id, schema_version: 2, model: 4, profile_sha256: String(id).repeat(64),
      recorded_at_utc: "2026-08-16T00:00:00Z", readiness: "READY", blockers: [],
      fields: { symbol: { value: "EURUSD" } },
    }));
    vi.stubGlobal("fetch", vi.fn((input: RequestInfo | URL) => {
      const url = String(input);
      if (url.endsWith("/campaigns/creation-schema"))
        return Promise.resolve(response({ schema_version: 1, fields: [] }));
      if (url.endsWith("/execution-profiles")) return Promise.resolve(response(profiles));
      if (url.includes("/walk-forward-policy?")) return Promise.resolve(response({
        policy_version: "classic-wf-policy-v1",
        walk_forward: { n_folds: 5, min_fold_days: 230, min_trades_per_fold: 10,
          min_profitable_fold_fraction: 0.66, max_fold_profit_share: 0.45 },
      }));
      return new Promise<Response>((resolve) => pending.push(resolve));
    }));
    const user = userEvent.setup();
    renderPage();
    await fillForm(user, false);
    await waitFor(() => expect(pending.length).toBeGreaterThan(0));
    expect(screen.getByRole("status")).toHaveTextContent("Checking profile compatibility");
    expect(screen.queryByRole("option", { name: "No compatible READY profile" })).toBeNull();
    const prior = pending.length;
    await user.type(screen.getByLabelText("Timeframe"), "x");
    await waitFor(() => expect(pending).toHaveLength(prior + 1));
    pending[prior](response([{ profile_id: 8, compatible: true, blockers: [] }]));
    await waitFor(() => expect(screen.getByLabelText("Execution profile")).toHaveValue("8"));
    pending.slice(0, prior).forEach((resolve) =>
      resolve(response([{ profile_id: 7, compatible: true, blockers: [] }])));
    await waitFor(() => expect(screen.getByLabelText("Execution profile")).toHaveValue("8"));
  });

  it("submits the parsed request body to the creation endpoint", async () => {
    mockCampaignFetch(201, campaignResponse());
    const user = userEvent.setup();
    renderPage();
    await fillForm(user);
    await user.click(screen.getByRole("button", { name: "Create campaign" }));

    expect(campaignPostCalls()).toHaveLength(1);
    expect(submittedBody()).toEqual({
      campaign_id: `${todayPrefix()}camp-1`,
      symbol: "EURUSD",
      timeframe: "H1",
      spec: {},
      limits: JSON.parse(LIMITS_JSON),
      train_start_utc: "2026-01-01",
      train_end_utc: "2026-02-01",
      validation_start_utc: "2026-02-01",
      validation_end_utc: "2026-03-01",
      oos_start_utc: "2026-03-01",
      oos_end_utc: "2026-04-01",
      robustness_config: JSON.parse(ROBUSTNESS_JSON),
      execution_profile_id: 7,
      screening_opt_in: false,
      oos_promotion_policy: "professional",
    });
  });

  it("submits an explicit none OOS promotion selection", async () => {
    mockCampaignFetch(201, campaignResponse());
    const user = userEvent.setup();
    renderPage();
    await fillForm(user);

    expect(screen.getByLabelText("Promotion policy")).toHaveValue("professional");
    expect(screen.getByText(/This selection is write-once/)).toBeInTheDocument();
    await user.selectOptions(screen.getByLabelText("Promotion policy"), "none");
    await user.click(screen.getByLabelText("I confirm this write-once campaign pin"));
    await user.click(screen.getByRole("button", { name: "Create campaign" }));

    expect(submittedBody()).toMatchObject({ oos_promotion_policy: "none" });
  });

  /** The server mints `created_at_utc` because it is also the immutable
   * config row's `recorded_at_utc`; a client-supplied one would let a
   * caller backdate a write-once record. The form must therefore never
   * send the field at all — not even an empty or "helpful" value. */
  it("defaults screening off, omits fidelity, and sends the canonical funnel policy when selected", async () => {
    mockCampaignFetch(201, campaignResponse());
    const user = userEvent.setup();
    renderPage();
    await fillForm(user);
    expect(screen.getByLabelText(/Require an operator screening checkpoint/)).not.toBeChecked();
    await user.click(screen.getByRole("button", { name: "Create campaign" }));
    expect(submittedBody()).not.toHaveProperty("execution_fidelity");

    mockCampaignFetch(201, campaignResponse());
    await user.click(screen.getByLabelText(/Require an operator screening checkpoint/));
    await user.click(screen.getByLabelText("I confirm this write-once campaign pin"));
    await user.click(screen.getByRole("button", { name: "Create campaign" }));
    expect(submittedBody()).toMatchObject({
      screening_opt_in: true,
      execution_fidelity: {
        schema_version: 1,
        name: "funnel-v1",
        exploration: { model: 1, evidence: "selection-only" },
        robustness: { model: 1, evidence: "selection-only" },
        decisive: { model: 4, evidence: "decisive-attested", shortlist_size: 2 },
        final_oos: { model: 4, evidence: "decisive-attested" },
        calibration: { minimum_observations: 10, minimum_first_choice_pass_rate: 0.7 },
      },
    });
  });

  it("never sends created_at_utc", async () => {
    mockCampaignFetch(201, campaignResponse());
    const user = userEvent.setup();
    renderPage();
    await fillForm(user);
    await user.click(screen.getByRole("button", { name: "Create campaign" }));

    expect(submittedBody()).not.toHaveProperty("created_at_utc");
  });

  it("links to the created campaign's detail page", async () => {
    mockCampaignFetch(201, campaignResponse({ campaign_id: "camp-7" }));
    const user = userEvent.setup();
    renderPage();
    await fillForm(user);
    await user.click(screen.getByRole("button", { name: "Create campaign" }));

    expect(await screen.findByRole("link", { name: "camp-7" })).toHaveAttribute(
      "href",
      "/campaigns/camp-7",
    );
  });

  it("keeps creation separate from activation and explains the restart", async () => {
    mockCampaignFetch(201, campaignResponse({ activated: false }));
    const user = userEvent.setup();
    renderPage();
    await fillForm(user);
    await user.click(screen.getByRole("button", { name: "Create campaign" }));

    expect(await screen.findByRole("status")).toHaveTextContent("not activated");
    expect(screen.getByRole("status")).toHaveTextContent("open MCP session never changes");
  });

  it("keeps successful creation distinct from failed binding activation", async () => {
    mockCampaignFetch(201, campaignResponse({ activated: false }));
    const user = userEvent.setup();
    renderPage();
    await fillForm(user);
    await user.click(screen.getByRole("button", { name: "Create campaign" }));

    expect(await screen.findByRole("status")).toHaveTextContent("was created");
    expect(screen.getByRole("status")).toHaveTextContent("was not activated");
  });

  it("refuses to submit when a required window bound is missing", async () => {
    mockCampaignFetch(201, campaignResponse());
    const user = userEvent.setup();
    renderPage();
    await fillForm(user);
    await user.clear(screen.getByLabelText("OOS end (UTC)"));
    await user.click(screen.getByRole("button", { name: "Create campaign" }));

    expect(screen.getByRole("alert")).toHaveTextContent(
      "Campaign ID, symbol, timeframe, and all six window bounds are required.",
    );
    expect(campaignPostCalls()).toHaveLength(0);
  });

  it("keeps explicit instrument fields top-level instead of duplicating them in spec", async () => {
    mockCampaignFetch(201, campaignResponse());
    const user = userEvent.setup();
    renderPage();
    await fillForm(user);
    await pasteInto(user, "Spec (JSON)", JSON.stringify({ strategy: "rsi2" }));
    await user.click(screen.getByLabelText("I confirm this write-once campaign pin"));
    await user.click(screen.getByRole("button", { name: "Create campaign" }));

    expect(submittedBody()).toMatchObject({
      symbol: "EURUSD",
      timeframe: "H1",
      spec: { strategy: "rsi2" },
    });
    expect(submittedBody().spec).not.toHaveProperty("symbol");
    expect(submittedBody().spec).not.toHaveProperty("timeframe");
  });

  it("does not submit when the explicit symbol is missing", async () => {
    mockCampaignFetch(201, campaignResponse());
    const user = userEvent.setup();
    renderPage();
    await fillForm(user);
    const symbol = screen.getByLabelText("Symbol");
    await user.clear(symbol);
    await user.click(screen.getByRole("button", { name: "Create campaign" }));

    expect(symbol).toBeInvalid();
    expect(campaignPostCalls()).toHaveLength(0);
  });

  it("refuses surrounding whitespace in symbol and timeframe", async () => {
    mockCampaignFetch(201, campaignResponse());
    const user = userEvent.setup();
    renderPage();
    await fillForm(user);
    await user.type(screen.getByLabelText("Symbol"), " ");
    await user.click(screen.getByRole("button", { name: "Create campaign" }));

    expect(screen.getByRole("alert")).toHaveTextContent("cannot have surrounding whitespace");
    expect(campaignPostCalls()).toHaveLength(0);
  });

  it("invalidates immutable confirmation after any preview field changes", async () => {
    mockCampaignFetch(201, campaignResponse());
    const user = userEvent.setup();
    renderPage();
    await fillForm(user);
    await user.type(screen.getByLabelText("Symbol"), "x");
    expect(screen.getByLabelText("I confirm this write-once campaign pin")).not.toBeChecked();

    await user.click(screen.getByRole("button", { name: "Create campaign" }));

    expect(screen.getByText(/Confirm the immutable campaign preview/)).toBeInTheDocument();
    expect(campaignPostCalls()).toHaveLength(0);
  });

  it("reports which JSON field failed to parse, and sends nothing", async () => {
    mockCampaignFetch(201, campaignResponse());
    const user = userEvent.setup();
    renderPage();
    await fillForm(user);
    await pasteInto(user, "Robustness config (JSON)", "{not json");
    await user.click(screen.getByLabelText("I confirm this write-once campaign pin"));
    await user.click(screen.getByRole("button", { name: "Create campaign" }));

    expect(screen.getByRole("alert")).toHaveTextContent("Robustness config is not valid JSON.");
    expect(campaignPostCalls()).toHaveLength(0);
  });

  // `JSON.parse` accepts both of these, so a parse-only check would send a
  // number or an array where the endpoint declares an object — earning a
  // server 422 against a field the operator can see is filled in.
  it.each([
    ["a bare number", "5"],
    ["an array", "[]"],
  ])("refuses %s in a JSON object field", async (_label, raw) => {
    mockCampaignFetch(201, campaignResponse());
    const user = userEvent.setup();
    renderPage();
    await fillForm(user);
    await pasteInto(user, "Limits (JSON)", raw);
    await user.click(screen.getByLabelText("I confirm this write-once campaign pin"));
    await user.click(screen.getByRole("button", { name: "Create campaign" }));

    expect(screen.getByRole("alert")).toHaveTextContent("Limits must be a JSON object.");
    expect(campaignPostCalls()).toHaveLength(0);
  });

  it("surfaces a duplicate campaign_id with the server's own detail", async () => {
    mockCampaignFetch(409, { detail: "campaign_id already exists" });
    const user = userEvent.setup();
    renderPage();
    await fillForm(user);
    await user.click(screen.getByRole("button", { name: "Create campaign" }));

    expect(await screen.findByRole("alert")).toHaveTextContent("campaign_id already exists");
  });

  it("retries the failed creation without discarding the pinned form", async () => {
    mockCampaignFetch(500, { detail: "hidden" });
    const user = userEvent.setup();
    renderPage();
    await fillForm(user);
    await user.click(screen.getByRole("button", { name: "Create campaign" }));
    await screen.findByRole("button", { name: "Retry request" });

    mockCampaignFetch(201, campaignResponse({ campaign_id: "camp-retried" }));
    await user.click(screen.getByRole("button", { name: "Retry request" }));

    expect(await screen.findByRole("link", { name: "camp-retried" })).toBeInTheDocument();
    expect(screen.getByLabelText("Symbol")).toHaveValue("EURUSD");
  });

  it("renders server-side validation errors per field", async () => {
    mockCampaignFetch(422, {
      detail: [
        { loc: ["body", "limits"], msg: "campaign limits missing required keys", type: "value_error" },
      ],
    });
    const user = userEvent.setup();
    renderPage();
    await fillForm(user);
    await user.click(screen.getByRole("button", { name: "Create campaign" }));

    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("Validation error");
    expect(alert).toHaveTextContent("limits: campaign limits missing required keys");
  });

  it("clears a previous error when a new submission starts", async () => {
    mockCampaignFetch(409, { detail: "campaign_id already exists" });
    const user = userEvent.setup();
    renderPage();
    await fillForm(user);
    await user.click(screen.getByRole("button", { name: "Create campaign" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("campaign_id already exists");

    mockCampaignFetch(201, campaignResponse({ campaign_id: "camp-2" }));
    await user.click(screen.getByRole("button", { name: "Create campaign" }));

    expect(await screen.findByRole("link", { name: "camp-2" })).toBeInTheDocument();
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });
});

describe("CampaignCreatePage advanced raw robustness JSON", () => {
  it("applies true walk-forward to raw JSON while retaining precise unrelated literals", async () => {
    const config = { mode: "ANCHORED", n_windows: 4, train_days: 545, validation_days: 182,
      step_days: 182, min_trades_per_forward_window: 10, min_profitable_fold_fraction: 0.75,
      max_fold_profit_share: 0.5, funnel_stage: true };
    const policy = { policy_version: "v1", walk_forward: { n_folds: 5, min_fold_days: 230,
      min_trades_per_fold: 10, min_profitable_fold_fraction: 0.66, max_fold_profit_share: 0.45 },
      true_walk_forward: { config, reason: null } };
    vi.stubGlobal("fetch", vi.fn(async (input: RequestInfo | URL) => new Response(JSON.stringify(
      String(input).includes("walk-forward-policy") ? policy :
        String(input).endsWith("/campaigns/creation-schema") ? { schema_version: 1, fields: [] } : []))));
    const user = userEvent.setup();
    renderPage();
    await screen.findByText("Guided immutable configuration");
    await user.type(screen.getByLabelText("Timeframe"), "H1");
    await user.type(screen.getByLabelText("Train start (UTC)"), "2020-01-01");
    await user.type(screen.getByLabelText("OOS start (UTC)"), "2025-01-01");
    const raw = '{"true_walk_forward":{"n_windows":1,"custom":17},"monte_carlo":{"precise":0.1234567890123456789}}';
    await pasteInto(user, "Robustness config (JSON)", raw);
    expect((screen.getByLabelText("Robustness config (JSON)") as HTMLTextAreaElement).value).toBe(raw);
    await user.click(await screen.findByRole("button", { name: "Apply recommended true walk-forward (funnel stage)" }));
    const result = (screen.getByLabelText("Robustness config (JSON)") as HTMLTextAreaElement).value;
    expect(result).toContain('0.1234567890123456789');
    expect(JSON.parse(result).true_walk_forward).toEqual({ ...config, custom: 17 });
    expect(JSON.parse(result).monte_carlo).toEqual(JSON.parse(raw).monte_carlo);
  });
  it("applies only the recommended walk-forward values to an edited raw config", async () => {
    const policy = { policy_version: "classic-wf-policy-v1", walk_forward: {
      n_folds: 5, min_fold_days: 230, min_trades_per_fold: 10,
      min_profitable_fold_fraction: 0.66, max_fold_profit_share: 0.45,
    } };
    vi.stubGlobal("fetch", vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      const body = url.includes("walk-forward-policy") ? policy :
        url.endsWith("/campaigns/creation-schema") ? { schema_version: 1, fields: [
          { path: "robustness_config.walk_forward.n_folds", kind: "integer", required: false,
            nullable: false, collection: false, write_once: true, default: 3 },
        ] } : [];
      return new Response(JSON.stringify(body));
    }));
    const user = userEvent.setup();
    renderPage();
    await screen.findByLabelText("robustness_config.walk_forward.n_folds");
    await user.type(screen.getByLabelText("Timeframe"), "H1");
    await user.type(screen.getByLabelText("Train start (UTC)"), "2020-01-01");
    await user.type(screen.getByLabelText("OOS start (UTC)"), "2025-01-01");
    const raw = '{"walk_forward":{"n_folds":4,"custom":17},"monte_carlo":{"precise":0.1234567890123456789}}';
    await pasteInto(user, "Robustness config (JSON)", raw);
    await user.click(await screen.findByRole("button", { name: "Apply recommended walk-forward policy (classic-wf-policy-v1)" }));
    const result = (screen.getByLabelText("Robustness config (JSON)") as HTMLTextAreaElement).value;
    expect(result).toContain('0.1234567890123456789');
    expect(JSON.parse(result)).toEqual({ walk_forward: { ...policy.walk_forward, custom: 17 },
      monte_carlo: { precise: 0.1234567890123456789 } });
  });

  // TEST-ONLY operator values for a declared risk policy.
  const RAW_POLICY_JSON = JSON.stringify({
    ...JSON.parse(ROBUSTNESS_JSON),
    monte_carlo: { n_simulations: 500, risk_policy: {
      version: 1, max_drawdown_pct: 20, drawdown_percentile: 95, min_profit_p10_pct: -5,
      ruin_enabled: false, ruin_critical_loss_pct: null, ruin_max_frequency_pct: null,
    } },
  });

  it("still submits a hand-written risk policy verbatim", async () => {
    mockCampaignFetch(201, campaignResponse());
    const user = userEvent.setup();
    renderPage();
    await fillForm(user);
    await pasteInto(user, "Robustness config (JSON)", RAW_POLICY_JSON);
    await user.click(screen.getByLabelText("I confirm this write-once campaign pin"));
    await user.click(screen.getByRole("button", { name: "Create campaign" }));

    expect(submittedBody().robustness_config).toEqual(JSON.parse(RAW_POLICY_JSON));
  });

  it("states at the raw editor that a guided edit replaces it, and does so", async () => {
    mockFetchByPath({
      "/campaigns/creation-schema": { status: 200, body: { schema_version: 1, fields: [
        { path: "robustness_config.walk_forward.n_folds", kind: "integer", required: false,
          nullable: false, collection: false, write_once: true, default: 5 },
      ] } },
      "/execution-profiles": { status: 200, body: [] },
      "/execution-profiles/compatibility": { status: 200, body: [] },
    });
    const user = userEvent.setup();
    renderPage();
    const guided = await screen.findByLabelText("robustness_config.walk_forward.n_folds");
    expect(screen.getByText(/editing any guided control above replaces this robustness JSON/i))
      .toBeInTheDocument();
    await pasteInto(user, "Robustness config (JSON)", RAW_POLICY_JSON);

    await user.type(guided, "1");

    // Existing behavior, pinned: the guided configuration is the editor of record.
    expect(JSON.parse((screen.getByLabelText("Robustness config (JSON)") as HTMLTextAreaElement)
      .value)).toEqual({ walk_forward: { n_folds: 51 }, sensitivity: { criterion: { version: "distribution-v1" } } });
  });
});

describe("CampaignCreatePage guided cost stress", () => {
  const COST = "robustness_config.monte_carlo.cost_stress";
  const WEEKDAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"];
  const field = (name: string, kind: string, extra: Record<string, unknown> = {}) => ({
    path: `${COST}.${name}`, kind, required: true, nullable: false, collection: false,
    write_once: true, ...extra,
  });
  const fields = [
    field("version", "integer", { fixed: 1 }),
    field("account_currency", "string"),
    field("spread_extra_points_min", "number"),
    field("spread_extra_points_max", "number"),
    field("swap_extra_per_lot_night_min", "number"),
    field("swap_extra_per_lot_night_max", "number"),
    field("clock_basis", "string", { fixed: "broker_server" }),
    field("rollover_cutoff", "string"),
    field("cutoff_weekday_multipliers", "collection",
      { collection: true, item_kind: "integer", positions: WEEKDAYS }),
    field("valid_from", "string"),
    field("valid_to", "string"),
    field("source", "string"),
    field("observed_at_utc", "string"),
  ];

  it("states that a guided edit also replaces a raw cost declaration", async () => {
    mockFetchByPath({
      "/campaigns/creation-schema": { status: 200, body: { schema_version: 1, fields } },
      "/execution-profiles": { status: 200, body: [] },
      "/execution-profiles/compatibility": { status: 200, body: [] },
    });
    renderPage();
    await screen.findByRole("group", { name: "Monte Carlo cost stress (required)" });
    expect(screen.getByText(/including its risk policy and cost stress/i)).toBeInTheDocument();
  });

  it("submits the guided declaration as the canonical cost_stress", async () => {
    mockFetchByPath({
      "/campaigns/creation-schema": { status: 200, body: { schema_version: 1, fields } },
      "/execution-profiles": { status: 200, body: [{
        id: 7, schema_version: 2, model: 4, profile_sha256: "a".repeat(64),
        recorded_at_utc: "2026-08-16T00:00:00Z", readiness: "READY", blockers: [],
        fields: {},
      }] },
      "/execution-profiles/compatibility": { status: 200, body: [{
        profile_id: 7, compatible: true, blockers: [],
      }] },
      "/campaigns": { status: 201, body: campaignResponse() },
    });
    const user = userEvent.setup();
    renderPage();
    await fillForm(user);
    // TEST-ONLY sourced values; the guided edit replaces the raw JSON (existing rule).
    const values: Record<string, string> = {
      account_currency: "USD", spread_extra_points_min: "1", spread_extra_points_max: "3",
      swap_extra_per_lot_night_min: "0.1", swap_extra_per_lot_night_max: "0.4",
      rollover_cutoff: "00:00", valid_from: "2015-01-01", valid_to: "2030-12-31",
      source: "test fixture: synthetic broker cost sheet",
      observed_at_utc: "2015-01-01T00:00:00Z",
    };
    for (const [name, value] of Object.entries(values)) {
      await user.type(screen.getByTestId(`cost-${name}`), value);
    }
    for (const [index, day] of WEEKDAYS.entries()) {
      await user.type(screen.getByTestId(`cost-weekday-${day}`), ["1", "1", "1", "3", "1", "0", "0"][index]);
    }
    await user.click(screen.getByLabelText("I confirm this write-once campaign pin"));
    await user.click(screen.getByRole("button", { name: "Create campaign" }));

    const robustness = submittedBody().robustness_config as Record<string, any>;
    expect(robustness.monte_carlo.cost_stress).toEqual({
      version: 1, account_currency: "USD", spread_extra_points_min: 1,
      spread_extra_points_max: 3, swap_extra_per_lot_night_min: 0.1,
      swap_extra_per_lot_night_max: 0.4, clock_basis: "broker_server",
      rollover_cutoff: "00:00", cutoff_weekday_multipliers: [1, 1, 1, 3, 1, 0, 0],
      valid_from: "2015-01-01", valid_to: "2030-12-31",
      source: "test fixture: synthetic broker cost sheet",
      observed_at_utc: "2015-01-01T00:00:00Z",
    });
  });
});
