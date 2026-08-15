import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, it, vi } from "vitest";
import { ResearchRequestsPage } from "./ResearchRequestsPage";

function renderPage() {
  return render(<MemoryRouter><ResearchRequestsPage /></MemoryRouter>);
}

async function fillRequired(user: ReturnType<typeof userEvent.setup>) {
  await user.type(screen.getByLabelText("Campaign ID"), "20260814-eurusd-h1-natural-001");
  await user.type(screen.getByLabelText("Instructions"), "Trade the trend on closed bars.");
}

describe("ResearchRequestsPage", () => {
  it("prevents duplicate create submissions and exposes a busy state", async () => {
    let release!: () => void;
    const pending = new Promise<void>((resolve) => { release = resolve; });
    const fetchMock = vi.fn(async (_input: RequestInfo | URL, _init?: RequestInit) => {
      await pending;
      return new Response(JSON.stringify({
        request_id: "req-1", campaign_id: "20260814-eurusd-h1-natural-001",
        candidate_id: null, design_id: null, execution_mode: "STAGED",
        stage: "REQUEST_VALIDATED", outcome: "CHECKPOINT_COMMITTED",
        assumptions: [], ambiguities: [], instruction_sha256: "a".repeat(64),
        job_id: null, action_id: "action-1", action: "CREATE",
      }), { status: 202, headers: { "Content-Type": "application/json" } });
    });
    vi.stubGlobal("fetch", fetchMock);
    const user = userEvent.setup();
    renderPage();
    await fillRequired(user);
    const button = screen.getByRole("button", { name: "Create research request" });
    await user.click(button);
    expect(button).toBeDisabled();
    expect(button).toHaveAttribute("aria-busy", "true");
    await user.click(button);
    expect(fetchMock).toHaveBeenCalledTimes(1);
    release();
    expect(await screen.findByText("Request req-1")).toBeInTheDocument();
    expect(screen.getByText("Action ID:", { exact: false })).toHaveTextContent("action-1");
    expect(screen.queryByText("Operator job:", { exact: false })).not.toBeInTheDocument();
  });

  it("resumes only the next staged checkpoint and reuses the retry key", async () => {
    const responses = [
      { stage: "REQUEST_VALIDATED", action: "CREATE", job_id: null, action_id: "action-create" },
      { stage: "READY_FOR_AUTHORING", action: "ADVANCE", job_id: null, action_id: "action-advance" },
    ];
    const fetchMock = vi.fn(async (_input: RequestInfo | URL, _init?: RequestInit) => {
      const next = responses.shift()!;
      return new Response(JSON.stringify({
        request_id: "req-2", campaign_id: "20260814-eurusd-h1-natural-001",
        candidate_id: null, design_id: null, execution_mode: "STAGED",
        outcome: "CHECKPOINT_COMMITTED", assumptions: [], ambiguities: [],
        instruction_sha256: "b".repeat(64), ...next,
      }), { status: 202, headers: { "Content-Type": "application/json" } });
    });
    vi.stubGlobal("fetch", fetchMock);
    const user = userEvent.setup();
    renderPage();
    await fillRequired(user);
    await user.click(screen.getByRole("button", { name: "Create research request" }));
    await user.click(await screen.findByRole("button", { name: "Resume next checkpoint" }));
    expect((await screen.findAllByText("Ready for authoring")).length).toBeGreaterThan(0);
    const advanceBody = JSON.parse(fetchMock.mock.calls[1][1]?.body as string);
    expect(advanceBody.idempotency_key).toMatch(/^ui:advance:req-2:/);
    expect(screen.queryByRole("button", { name: "Resume next checkpoint" })).not.toBeInTheDocument();
  });

  it("renders clarification blockers without offering an invalid advance", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => new Response(JSON.stringify({
      request_id: "req-blocked", campaign_id: "20260814-eurusd-h1-natural-001",
      candidate_id: null, design_id: null, execution_mode: "AUTOMATIC",
      stage: "CLARIFICATION_REQUIRED", outcome: "CLARIFICATION_REQUIRED",
      assumptions: [], ambiguities: ["Exit rule is missing"],
      instruction_sha256: "c".repeat(64), job_id: null, action_id: "action-blocked", action: "CREATE",
    }), { status: 202, headers: { "Content-Type": "application/json" } })));
    const user = userEvent.setup();
    renderPage();
    await fillRequired(user);
    await user.selectOptions(screen.getByLabelText("Execution mode"), "AUTOMATIC");
    await user.click(screen.getByRole("button", { name: "Create research request" }));
    expect(await screen.findByText("Exit rule is missing")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Resume next checkpoint" })).not.toBeInTheDocument();
  });
});
