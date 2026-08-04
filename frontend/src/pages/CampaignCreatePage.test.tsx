import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, it } from "vitest";
import { CampaignCreatePage } from "./CampaignCreatePage";
import { mockFetch } from "../test/mockFetch";
import { campaignResponse } from "../test/fixtures";

function renderPage() {
  return render(
    <MemoryRouter>
      <CampaignCreatePage />
    </MemoryRouter>,
  );
}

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

async function fillForm(user: ReturnType<typeof userEvent.setup>) {
  // TYPED ONTO THE PREFILL, not into an empty box: the field opens
  // carrying today's `YYYYMMDD-` so the operator supplies only the name
  // part. Asserting the SUBMITTED id below therefore asserts the prefix
  // reached the request, which is the whole point of prefilling.
  await user.type(screen.getByLabelText("Campaign ID"), "camp-1");
  await user.type(screen.getByLabelText("Train start (UTC)"), "2026-01-01T00:00:00Z");
  await user.type(screen.getByLabelText("Train end (UTC)"), "2026-02-01T00:00:00Z");
  await user.type(screen.getByLabelText("Validation start (UTC)"), "2026-02-01T00:00:00Z");
  await user.type(screen.getByLabelText("Validation end (UTC)"), "2026-03-01T00:00:00Z");
  await user.type(screen.getByLabelText("OOS start (UTC)"), "2026-03-01T00:00:00Z");
  await user.type(screen.getByLabelText("OOS end (UTC)"), "2026-04-01T00:00:00Z");
  await pasteInto(user, "Limits (JSON)", LIMITS_JSON);
  await pasteInto(user, "Robustness config (JSON)", ROBUSTNESS_JSON);
}

function submittedBody(): Record<string, unknown> {
  const call = (globalThis.fetch as unknown as { mock: { calls: unknown[][] } }).mock.calls[0];
  const init = call[1] as RequestInit;
  return JSON.parse(init.body as string);
}

describe("CampaignCreatePage", () => {
  it("submits the parsed request body to the creation endpoint", async () => {
    mockFetch(201, campaignResponse());
    const user = userEvent.setup();
    renderPage();
    await fillForm(user);
    await user.click(screen.getByRole("button", { name: "Create campaign" }));

    expect(globalThis.fetch).toHaveBeenCalledTimes(1);
    expect(submittedBody()).toEqual({
      campaign_id: `${todayPrefix()}camp-1`,
      spec: {},
      limits: JSON.parse(LIMITS_JSON),
      train_start_utc: "2026-01-01T00:00:00Z",
      train_end_utc: "2026-02-01T00:00:00Z",
      validation_start_utc: "2026-02-01T00:00:00Z",
      validation_end_utc: "2026-03-01T00:00:00Z",
      oos_start_utc: "2026-03-01T00:00:00Z",
      oos_end_utc: "2026-04-01T00:00:00Z",
      robustness_config: JSON.parse(ROBUSTNESS_JSON),
    });
  });

  /** The server mints `created_at_utc` because it is also the immutable
   * config row's `recorded_at_utc`; a client-supplied one would let a
   * caller backdate a write-once record. The form must therefore never
   * send the field at all — not even an empty or "helpful" value. */
  it("never sends created_at_utc", async () => {
    mockFetch(201, campaignResponse());
    const user = userEvent.setup();
    renderPage();
    await fillForm(user);
    await user.click(screen.getByRole("button", { name: "Create campaign" }));

    expect(submittedBody()).not.toHaveProperty("created_at_utc");
  });

  it("links to the created campaign's detail page", async () => {
    mockFetch(201, campaignResponse({ campaign_id: "camp-7" }));
    const user = userEvent.setup();
    renderPage();
    await fillForm(user);
    await user.click(screen.getByRole("button", { name: "Create campaign" }));

    expect(await screen.findByRole("link", { name: "camp-7" })).toHaveAttribute(
      "href",
      "/campaigns/camp-7",
    );
  });

  it("refuses to submit when a required window bound is missing", async () => {
    mockFetch(201, campaignResponse());
    const user = userEvent.setup();
    renderPage();
    await fillForm(user);
    await user.clear(screen.getByLabelText("OOS end (UTC)"));
    await user.click(screen.getByRole("button", { name: "Create campaign" }));

    expect(screen.getByRole("alert")).toHaveTextContent(
      "Campaign ID and all six window bounds are required.",
    );
    expect(globalThis.fetch).not.toHaveBeenCalled();
  });

  it("reports which JSON field failed to parse, and sends nothing", async () => {
    mockFetch(201, campaignResponse());
    const user = userEvent.setup();
    renderPage();
    await fillForm(user);
    await pasteInto(user, "Robustness config (JSON)", "{not json");
    await user.click(screen.getByRole("button", { name: "Create campaign" }));

    expect(screen.getByRole("alert")).toHaveTextContent("Robustness config is not valid JSON.");
    expect(globalThis.fetch).not.toHaveBeenCalled();
  });

  // `JSON.parse` accepts both of these, so a parse-only check would send a
  // number or an array where the endpoint declares an object — earning a
  // server 422 against a field the operator can see is filled in.
  it.each([
    ["a bare number", "5"],
    ["an array", "[]"],
  ])("refuses %s in a JSON object field", async (_label, raw) => {
    mockFetch(201, campaignResponse());
    const user = userEvent.setup();
    renderPage();
    await fillForm(user);
    await pasteInto(user, "Limits (JSON)", raw);
    await user.click(screen.getByRole("button", { name: "Create campaign" }));

    expect(screen.getByRole("alert")).toHaveTextContent("Limits must be a JSON object.");
    expect(globalThis.fetch).not.toHaveBeenCalled();
  });

  it("surfaces a duplicate campaign_id with the server's own detail", async () => {
    mockFetch(409, { detail: "campaign_id already exists" });
    const user = userEvent.setup();
    renderPage();
    await fillForm(user);
    await user.click(screen.getByRole("button", { name: "Create campaign" }));

    expect(await screen.findByRole("alert")).toHaveTextContent("campaign_id already exists");
  });

  it("renders server-side validation errors per field", async () => {
    mockFetch(422, {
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
    mockFetch(409, { detail: "campaign_id already exists" });
    const user = userEvent.setup();
    renderPage();
    await fillForm(user);
    await user.click(screen.getByRole("button", { name: "Create campaign" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("campaign_id already exists");

    mockFetch(201, campaignResponse({ campaign_id: "camp-2" }));
    await user.click(screen.getByRole("button", { name: "Create campaign" }));

    expect(await screen.findByRole("link", { name: "camp-2" })).toBeInTheDocument();
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });
});
