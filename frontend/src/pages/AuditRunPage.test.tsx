import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { Link, MemoryRouter, Route, Routes } from "react-router-dom";
import { describe, expect, it, vi } from "vitest";
import { AuditRunPage } from "./AuditRunPage";
import { mockFetch } from "../test/mockFetch";
import { auditResultResponse } from "../test/fixtures";

function renderPage(initialEntry = "/audits/run") {
  return render(
    <MemoryRouter initialEntries={[initialEntry]}>
      <AuditRunPage />
    </MemoryRouter>,
  );
}

/** Renders the page under a real route plus an in-page link, so navigating
 * changes ONLY the query string. React Router keeps the element mounted in
 * that case — which is exactly the condition the `?candidate_id=` sync fix
 * addresses. Re-rendering a `MemoryRouter` with new `initialEntries` would
 * remount the page and prove nothing. */
function renderPageWithNavigation(initialEntry: string, target: string) {
  return render(
    <MemoryRouter initialEntries={[initialEntry]}>
      <Routes>
        <Route
          path="/audits/run"
          element={
            <>
              <Link to={target}>go to next candidate</Link>
              <AuditRunPage />
            </>
          }
        />
      </Routes>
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
  it("uses the responsive form grid", () => {
    const { container } = renderPage();
    expect(container.querySelector("form")).toHaveClass("form-grid");
  });

  it("pre-fills candidate_id from the ?candidate_id= query param", () => {
    renderPage("/audits/run?candidate_id=42");
    expect(screen.getByLabelText("Candidate ID")).toHaveValue(42);
  });

  it("renders an OK verdict result on success", async () => {
    mockFetch(200, auditResultResponse({ verdict: "OK", blocked_reason: null }));
    const user = userEvent.setup();
    renderPage();
    await fillAndSubmit(user);
    expect(await screen.findByText("Verdict: OK")).toBeInTheDocument();
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });

  it("attributes the result to the exact edited candidate submitted, not the route", async () => {
    mockFetch(200, auditResultResponse({ verdict: "OK" }));
    const user = userEvent.setup();
    renderPage("/audits/run?candidate_id=1");
    await fillAndSubmit(user);
    expect(await screen.findByText("Candidate: 42")).toBeInTheDocument();
    expect(screen.queryByText("Candidate: 1")).not.toBeInTheDocument();
  });

  it("admits only one request while submit is in flight", async () => {
    let release!: () => void;
    const pending = new Promise<void>((resolve) => { release = resolve; });
    const fetchMock = vi.fn(async () => {
      await pending;
      return new Response(JSON.stringify(auditResultResponse()), {
        status: 200, headers: { "Content-Type": "application/json" },
      });
    });
    vi.stubGlobal("fetch", fetchMock);
    const user = userEvent.setup();
    renderPage();
    await fillAndSubmit(user);
    const button = screen.getByRole("button", { name: "Running audit…" });
    expect(button).toBeDisabled();
    expect(button).toHaveAttribute("aria-busy", "true");
    await user.click(button);
    expect(fetchMock).toHaveBeenCalledTimes(1);
    release();
    expect(await screen.findByText("Verdict: OK")).toBeInTheDocument();
  });

  it("renders a 200 BLOCKED verdict as a normal result, not an error", async () => {
    mockFetch(200, auditResultResponse({ verdict: "BLOCKED", blocked_reason: "threshold breach" }));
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

  it("retries the failed audit with the original payload without clearing the form", async () => {
    mockFetch(503, { detail: "busy", error: "AuditBusyError" });
    const user = userEvent.setup();
    renderPage();
    await fillAndSubmit(user);
    await screen.findByRole("button", { name: "Retry request" });

    mockFetch(200, auditResultResponse({ verdict: "OK" }));
    await user.click(screen.getByRole("button", { name: "Retry request" }));

    expect(await screen.findByText("Verdict: OK")).toBeInTheDocument();
    expect(screen.getByLabelText("Terminal ID")).toHaveValue("audit-1");
    const retriedBody = JSON.parse(
      vi.mocked(globalThis.fetch).mock.calls[0][1]?.body as string,
    );
    expect(retriedBody).toMatchObject({ terminal_id: "audit-1", candidate_id: 42 });
  });

  it("submits the numeric candidate_id from the query-param pre-fill unchanged (no id conflation)", async () => {
    mockFetch(200, auditResultResponse({ verdict: "OK" }));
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

  // `phase-8-round2` (D2): `useState(searchParams.get(...))` only runs on
  // mount. Navigating between two candidates keeps this component mounted,
  // so the field used to keep the PREVIOUS candidate and the operator could
  // persist a write-once audit against the wrong one.
  it("follows the query string when navigation changes ?candidate_id= on the mounted page", async () => {
    const user = userEvent.setup();
    renderPageWithNavigation("/audits/run?candidate_id=1", "/audits/run?candidate_id=2");
    expect(screen.getByLabelText("Candidate ID")).toHaveValue(1);

    await user.click(screen.getByRole("link", { name: "go to next candidate" }));
    expect(screen.getByLabelText("Candidate ID")).toHaveValue(2);
  });

  it("submits the NEW candidate id after such a navigation, never the previous one", async () => {
    mockFetch(200, auditResultResponse({ verdict: "OK" }));
    const user = userEvent.setup();
    renderPageWithNavigation("/audits/run?candidate_id=1", "/audits/run?candidate_id=2");

    await user.click(screen.getByRole("link", { name: "go to next candidate" }));
    await user.type(screen.getByLabelText("Terminal ID"), "audit-1");
    await user.type(screen.getByLabelText("Window start (UTC)"), "2026-01-01T00:00:00Z");
    await user.type(screen.getByLabelText("Window end (UTC)"), "2026-01-02T00:00:00Z");
    await user.click(screen.getByRole("button", { name: "Run audit" }));

    await screen.findByText("Verdict: OK");
    const call = vi.mocked(globalThis.fetch).mock.calls[0];
    const body = JSON.parse(call[1]?.body as string);
    expect(body.candidate_id).toBe(2);
  });

  // The reset must be narrow: it fires on a CHANGE of `?candidate_id=`, not
  // on every render, so a deliberately typed override is not destroyed.
  it("keeps a typed override while the query string stays the same", async () => {
    const user = userEvent.setup();
    renderPageWithNavigation("/audits/run?candidate_id=1", "/audits/run?candidate_id=1&other=x");

    const candidateInput = screen.getByLabelText("Candidate ID");
    await user.clear(candidateInput);
    await user.type(candidateInput, "99");
    expect(candidateInput).toHaveValue(99);

    await user.click(screen.getByRole("link", { name: "go to next candidate" }));
    expect(screen.getByLabelText("Candidate ID")).toHaveValue(99);
  });

  // A verdict belongs to the candidate it was run against; leaving it on
  // screen under a new `?candidate_id=` would attribute it to the new one.
  it("clears a previous result when the targeted candidate changes", async () => {
    mockFetch(200, auditResultResponse({ verdict: "OK" }));
    const user = userEvent.setup();
    renderPageWithNavigation("/audits/run?candidate_id=1", "/audits/run?candidate_id=2");

    await user.type(screen.getByLabelText("Terminal ID"), "audit-1");
    await user.type(screen.getByLabelText("Window start (UTC)"), "2026-01-01T00:00:00Z");
    await user.type(screen.getByLabelText("Window end (UTC)"), "2026-01-02T00:00:00Z");
    await user.click(screen.getByRole("button", { name: "Run audit" }));
    expect(await screen.findByText("Verdict: OK")).toBeInTheDocument();

    await user.click(screen.getByRole("link", { name: "go to next candidate" }));
    expect(screen.queryByText("Verdict: OK")).not.toBeInTheDocument();
  });

  // `phase-8-round2 R2`: clearing `result` on navigation is not enough on its
  // own. The test above awaits the verdict BEFORE navigating, so it never
  // exercises a POST that is still IN FLIGHT when the candidate changes —
  // and that response used to land afterwards and re-display candidate 1's
  // verdict under a form pre-filled with candidate 2.
  it("never displays a verdict that arrives after navigating to another candidate", async () => {
    let release!: () => void;
    const inFlight = new Promise<void>((resolve) => {
      release = resolve;
    });
    vi.stubGlobal(
      "fetch",
      vi.fn(async () => {
        await inFlight;
        return new Response(JSON.stringify(auditResultResponse({ verdict: "OK" })), {
          status: 200,
          headers: { "Content-Type": "application/json" },
        });
      }),
    );
    const user = userEvent.setup();
    renderPageWithNavigation("/audits/run?candidate_id=1", "/audits/run?candidate_id=2");

    await user.type(screen.getByLabelText("Terminal ID"), "audit-1");
    await user.type(screen.getByLabelText("Window start (UTC)"), "2026-01-01T00:00:00Z");
    await user.type(screen.getByLabelText("Window end (UTC)"), "2026-01-02T00:00:00Z");
    await user.click(screen.getByRole("button", { name: "Run audit" }));

    // The POST for candidate 1 has NOT resolved yet — navigate now.
    await user.click(screen.getByRole("link", { name: "go to next candidate" }));
    expect(screen.getByLabelText("Candidate ID")).toHaveValue(2);

    release();
    await waitFor(() => {
      expect(screen.getByRole("button", { name: "Run audit" })).toBeEnabled();
    });

    // The request really was made for candidate 1, and its verdict is not
    // shown under candidate 2.
    const call = vi.mocked(globalThis.fetch).mock.calls[0];
    expect(JSON.parse(call[1]?.body as string).candidate_id).toBe(1);
    expect(screen.queryByText("Verdict: OK")).not.toBeInTheDocument();
  });

  // `phase-8-round2` (D1): an audit is write-once. A 200 whose body does not
  // honour `AuditResultResponse` must not be shown as a recorded verdict.
  it("shows an error banner when a 200 audit body violates its contract", async () => {
    mockFetch(200, { id: 1, verdict: "OK", blocked_reason: null });
    const user = userEvent.setup();
    renderPage();
    await fillAndSubmit(user);
    expect(await screen.findByRole("alert")).toHaveTextContent("Invalid response body");
    expect(screen.queryByText("Verdict: OK")).not.toBeInTheDocument();
  });
});
