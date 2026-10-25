import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, it, vi } from "vitest";
import { ResearchRequestsPage } from "./ResearchRequestsPage";

const campaignId = "20260814-eurusd-h1-natural-001";
const projection = {
  request_id: "req-1", campaign_id: campaignId,
  candidate_id: "candidate-1", design_id: "design-1", execution_mode: "AUTOMATIC",
  stage: "READY_FOR_AUTHORING", outcome: "CHECKPOINT_COMMITTED",
  assumptions: ["Closed bars only"], ambiguities: [], instruction_sha256: "a".repeat(64),
  job_id: null, action_id: "action-advance", action: "ADVANCE",
};

function renderPage() {
  return render(<MemoryRouter><ResearchRequestsPage /></MemoryRouter>);
}

function respondWith(body: unknown) {
  vi.stubGlobal("fetch", vi.fn(async () => new Response(JSON.stringify(body), {
    status: 200, headers: { "Content-Type": "application/json" },
  })));
}

async function monitor(user: ReturnType<typeof userEvent.setup>) {
  await user.type(screen.getByLabelText("Campaign ID"), campaignId);
  await user.click(screen.getByRole("button", { name: "Load persisted requests" }));
}

describe("ResearchRequestsPage", () => {
  it("is a read-only monitor with explicit MCP/TUI guidance", () => {
    renderPage();

    expect(screen.getByRole("heading", { name: "Research request monitoring" })).toBeInTheDocument();
    expect(screen.getByText(/terminal\/TUI LLM through research MCP/i)).toBeInTheDocument();
    expect(screen.queryByLabelText("Instructions")).not.toBeInTheDocument();
    expect(screen.queryByLabelText("Execution mode")).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /create|advance|resume|retry/i })).not.toBeInTheDocument();
  });

  it("loads an MCP-created request with exact state, evidence, and lineage", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => new Response(JSON.stringify([projection]), {
      status: 200, headers: { "Content-Type": "application/json" },
    })));
    const user = userEvent.setup();
    renderPage();

    await monitor(user);

    expect(await screen.findByRole("heading", { name: "Request req-1" })).toBeInTheDocument();
    expect(screen.getAllByText("Automatic").length).toBeGreaterThan(0);
    expect(screen.getAllByText("Ready for authoring").length).toBeGreaterThan(0);
    expect(screen.getByText("Checkpoint committed")).toBeInTheDocument();
    expect(screen.getByText("Closed bars only")).toBeInTheDocument();
    expect(screen.getByText("Candidate ID:", { exact: false })).toHaveTextContent("candidate-1");
    expect(screen.getByText("Design ID:", { exact: false })).toHaveTextContent("design-1");
    expect(screen.getByText("Action ID:", { exact: false })).toHaveTextContent("action-advance");
    expect(screen.getByText("Instruction SHA-256:", { exact: false })).toHaveTextContent("a".repeat(64));
    expect(screen.queryByText("Operator job:", { exact: false })).not.toBeInTheDocument();
    expect(vi.mocked(globalThis.fetch).mock.calls[0][1]).toBeUndefined();
  });

  it("shows durable ambiguities and absent legacy attribution truthfully", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => new Response(JSON.stringify([{
      ...projection, request_id: "req-blocked", candidate_id: null, design_id: null,
      stage: "CLARIFICATION_REQUIRED", outcome: "CLARIFICATION_REQUIRED",
      ambiguities: ["Exit rule is missing"], assumptions: [], action: "CREATE",
    }]), { status: 200, headers: { "Content-Type": "application/json" } })));
    const user = userEvent.setup();
    renderPage();

    await monitor(user);

    expect(await screen.findByText("Exit rule is missing")).toBeInTheDocument();
    expect(screen.getByText("Candidate ID:", { exact: false })).toHaveTextContent("Not attributed");
    expect(screen.getByText("Design ID:", { exact: false })).toHaveTextContent("Not attributed");
    expect(screen.queryByRole("button", { name: /create|advance|resume|retry/i })).not.toBeInTheDocument();
  });

  it("links visible lineage identities and keeps absent attribution as plain text", async () => {
    respondWith([
      { ...projection, job_id: "job-7" },
      { ...projection, request_id: "req-2", candidate_id: null, design_id: null },
    ]);
    const user = userEvent.setup();
    renderPage();

    await monitor(user);

    const first = (await screen.findByRole("heading", { name: "Request req-1" })).closest("article")!;
    const card = within(first as HTMLElement);
    expect(card.getByRole("link", { name: campaignId })).toHaveAttribute("href", `/campaigns/${campaignId}`);
    expect(card.getByRole("link", { name: "design-1" })).toHaveAttribute("href", "/designs/design-1");
    expect(card.getByRole("link", { name: "candidate-1" })).toHaveAttribute("href", "/candidates/candidate-1");
    expect(card.getByRole("link", { name: "job-7" })).toHaveAttribute("href", "/operator-jobs");
    expect(card.getByRole("link", { name: "candidate-1" })).toBeVisible();
    expect(card.getByText("Operator job:", { exact: false })).toHaveTextContent("job-7");

    const second = within(screen.getByRole("heading", { name: "Request req-2" }).closest("article") as HTMLElement);
    const absent = second.getAllByText("Not attributed");
    expect(absent).toHaveLength(2);
    for (const node of absent) {
      expect(node.closest("code")).toBeNull();
      expect(node.closest("a")).toBeNull();
    }
    expect(second.queryByRole("link", { name: /design|candidate/ })).not.toBeInTheDocument();
  });

  it("shows mode and stage once, counts the loaded stages, and folds repeated detail", async () => {
    respondWith([
      { ...projection, assumptions: ["Closed bars only", "Closed bars only", "Spread from profile"] },
      { ...projection, request_id: "req-2", stage: "CLARIFICATION_REQUIRED", outcome: "CLARIFICATION_REQUIRED", ambiguities: ["Exit rule is missing"] },
    ]);
    const consoleError = vi.spyOn(console, "error").mockImplementation(() => {});
    const user = userEvent.setup();
    renderPage();

    await monitor(user);

    const first = within((await screen.findByRole("heading", { name: "Request req-1" })).closest("article") as HTMLElement);
    expect(first.getAllByText("Automatic")).toHaveLength(1);
    expect(first.getAllByText("Ready for authoring")).toHaveLength(1);
    expect(first.getByText("Ready for authoring")).toHaveAttribute("data-stage", "READY_FOR_AUTHORING");
    expect(first.getByText("Assumptions (3)").tagName).toBe("SUMMARY");
    expect(first.getAllByText("Closed bars only")).toHaveLength(2);
    expect(first.getByText("Closed bars only", { selector: "li:first-child" })).not.toBeVisible();
    expect(first.getByText("Ambiguities: none recorded.")).toBeInTheDocument();
    const second = within(screen.getByRole("heading", { name: "Request req-2" }).closest("article") as HTMLElement);
    expect(second.getByText("Ambiguities (1)").tagName).toBe("SUMMARY");
    expect(second.getByText("Exit rule is missing")).toBeVisible();

    const summary = screen.getByRole("region", { name: "Persisted research requests" });
    expect(within(summary).getByRole("heading", { name: "Persisted requests 2" })).toBeInTheDocument();
    expect(within(summary).getByText("Ready for authoring 1 · Clarification required 1")).toBeInTheDocument();
    expect(consoleError.mock.calls.flat().join(" ")).not.toMatch(/same key/);
    consoleError.mockRestore();
  });

  it("prints the latest action once as a label and keeps the raw value as its title", async () => {
    respondWith([projection]);
    const user = userEvent.setup();
    renderPage();

    await monitor(user);

    const action = await screen.findByText("Action ID:", { exact: false });
    expect(action).toHaveTextContent("Action ID: action-advance · Advance");
    expect(screen.queryByText("ADVANCE")).not.toBeInTheDocument();
    expect(screen.getByTitle("ADVANCE")).toHaveTextContent("Advance");
  });

  it("announces loading, empty and error states without wiping the typed campaign", async () => {
    let release: (value: Response) => void = () => {};
    const fetchMock = vi.fn()
      .mockImplementationOnce(() => new Promise<Response>((resolve) => { release = resolve; }))
      .mockRejectedValueOnce(new Error("offline"));
    vi.stubGlobal("fetch", fetchMock);
    const user = userEvent.setup();
    renderPage();

    const live = screen.getByRole("region", { name: "Persisted research requests" });
    expect(live).toHaveAttribute("aria-live", "polite");
    await monitor(user);
    expect(within(live).getByRole("status")).toHaveTextContent("Loading…");
    expect(screen.getByRole("button", { name: "Loading persisted requests…" })).toHaveAttribute("aria-busy", "true");

    release(new Response("[]", { status: 200, headers: { "Content-Type": "application/json" } }));
    const empty = await within(live).findByText("No persisted research requests for this campaign.");
    expect(empty).toHaveAttribute("role", "status");
    expect(empty).toHaveClass("requests-empty");

    await user.click(screen.getByRole("button", { name: "Refresh persisted requests" }));
    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("Network error");
    expect(alert).toHaveClass("requests-alert");
    expect(screen.queryByRole("button", { name: "Reload page" })).not.toBeInTheDocument();
    expect(screen.getByLabelText("Campaign ID")).toHaveValue(campaignId);
  });

  it("keeps the current projection visible when a refresh fails", async () => {
    const fetchMock = vi.fn()
      .mockResolvedValueOnce(new Response(JSON.stringify([projection]), {
        status: 200, headers: { "Content-Type": "application/json" },
      }))
      .mockRejectedValueOnce(new Error("offline"));
    vi.stubGlobal("fetch", fetchMock);
    const user = userEvent.setup();
    renderPage();

    await monitor(user);
    expect(await screen.findByRole("heading", { name: "Request req-1" })).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Refresh persisted requests" }));

    expect(await screen.findByRole("alert")).toHaveTextContent("Network error");
    expect(screen.getByRole("heading", { name: "Request req-1" })).toBeInTheDocument();
  });
});
