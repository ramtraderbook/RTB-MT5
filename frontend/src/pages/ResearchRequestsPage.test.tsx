import { render, screen } from "@testing-library/react";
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
