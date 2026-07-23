import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, it, vi } from "vitest";
import { AuditRunPage } from "./AuditRunPage";
import { mockFetch } from "../test/mockFetch";

function renderPage(initialEntry = "/audits/run") {
  return render(
    <MemoryRouter initialEntries={[initialEntry]}>
      <AuditRunPage />
    </MemoryRouter>,
  );
}

async function fillAndSubmit(user: ReturnType<typeof userEvent.setup>) {
  await user.type(screen.getByLabelText("Terminal ID"), "audit-1");
  const candidateInput = screen.getByLabelText("Candidate ID");
  await user.clear(candidateInput);
  await user.type(candidateInput, "42");
  await user.type(screen.getByLabelText("Window start (UTC)"), "2026-01-01T00:00:00Z");
  await user.type(screen.getByLabelText("Window end (UTC)"), "2026-01-02T00:00:00Z");
  await user.click(screen.getByRole("button", { name: "Run audit" }));
}

describe("AuditRunPage", () => {
  it("pre-fills candidate_id from the ?candidate_id= query param", () => {
    renderPage("/audits/run?candidate_id=42");
    expect(screen.getByLabelText("Candidate ID")).toHaveValue(42);
  });

  it("renders an OK verdict result on success", async () => {
    mockFetch(200, { id: 1, verdict: "OK", blocked_reason: null });
    const user = userEvent.setup();
    renderPage();
    await fillAndSubmit(user);
    expect(await screen.findByText("Verdict: OK")).toBeInTheDocument();
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });

  it("renders a 200 BLOCKED verdict as a normal result, not an error", async () => {
    mockFetch(200, { id: 1, verdict: "BLOCKED", blocked_reason: "threshold breach" });
    const user = userEvent.setup();
    renderPage();
    await fillAndSubmit(user);
    expect(await screen.findByText("Verdict: BLOCKED")).toBeInTheDocument();
    expect(screen.getByText("Blocked reason: threshold breach")).toBeInTheDocument();
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });

  it("renders inline per-field errors from a 422 response", async () => {
    mockFetch(422, {
      detail: [{ loc: ["body", "window_start_utc"], msg: "invalid canonical UTC", type: "value_error" }],
    });
    const user = userEvent.setup();
    renderPage();
    await fillAndSubmit(user);
    expect(await screen.findByText(/window_start_utc: invalid canonical UTC/)).toBeInTheDocument();
  });

  it("renders a distinct message for 403 (wrong terminal mode)", async () => {
    mockFetch(403, {
      detail: "terminal_id 'audit-1' has mode 'research', not 'audit_readonly' -- refusing to connect",
      error: "TerminalModeRejectedError",
    });
    const user = userEvent.setup();
    renderPage();
    await fillAndSubmit(user);
    expect(await screen.findByRole("alert")).toHaveTextContent("not 'audit_readonly'");
  });

  it("renders a distinct message for 404 (unknown terminal)", async () => {
    mockFetch(404, { detail: "terminal_id 'audit-x' not found", error: "KeyError" });
    const user = userEvent.setup();
    renderPage();
    await fillAndSubmit(user);
    expect(await screen.findByRole("alert")).toHaveTextContent("Not found");
  });

  it("renders a distinct message for 503 (audit service unavailable)", async () => {
    mockFetch(503, { detail: "leaked", error: "TerminalNotInstalledError" });
    const user = userEvent.setup();
    renderPage();
    await fillAndSubmit(user);
    expect(await screen.findByRole("alert")).toHaveTextContent("Audit service unavailable");
  });

  it("submits the numeric candidate_id from the query-param pre-fill unchanged (no id conflation)", async () => {
    mockFetch(200, { id: 1, verdict: "OK", blocked_reason: null });
    const user = userEvent.setup();
    renderPage("/audits/run?candidate_id=42");
    await user.type(screen.getByLabelText("Terminal ID"), "audit-1");
    await user.type(screen.getByLabelText("Window start (UTC)"), "2026-01-01T00:00:00Z");
    await user.type(screen.getByLabelText("Window end (UTC)"), "2026-01-02T00:00:00Z");
    await user.click(screen.getByRole("button", { name: "Run audit" }));

    await screen.findByText("Verdict: OK");
    const call = vi.mocked(globalThis.fetch).mock.calls[0];
    const body = JSON.parse(call[1]?.body as string);
    expect(body.candidate_id).toBe(42);
    expect(typeof body.candidate_id).toBe("number");
  });

  it("requires all fields before submitting", async () => {
    const user = userEvent.setup();
    renderPage();
    await user.click(screen.getByRole("button", { name: "Run audit" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("required");
  });

  it("shows a client-side validation error for a non-numeric candidate_id instead of submitting", async () => {
    const fetchSpy = vi.fn();
    vi.stubGlobal("fetch", fetchSpy);
    const user = userEvent.setup();
    renderPage("/audits/run?candidate_id=not-a-number");

    await user.type(screen.getByLabelText("Terminal ID"), "audit-1");
    await user.type(screen.getByLabelText("Window start (UTC)"), "2026-01-01T00:00:00Z");
    await user.type(screen.getByLabelText("Window end (UTC)"), "2026-01-02T00:00:00Z");
    await user.click(screen.getByRole("button", { name: "Run audit" }));

    expect(await screen.findByRole("alert")).toHaveTextContent("Candidate ID must be a valid number");
    expect(fetchSpy).not.toHaveBeenCalled();
  });
});
