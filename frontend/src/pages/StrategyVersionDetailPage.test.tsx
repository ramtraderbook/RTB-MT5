import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes, useNavigate } from "react-router-dom";
import { describe, expect, it, vi } from "vitest";
import { StrategyVersionDetailPage } from "./StrategyVersionDetailPage";
import { strategyReusePreviewResponse, strategyVersionDetailResponse } from "../test/fixtures";
import type { StrategyLibraryReusePreviewResponse } from "../api/types";

function renderDetail() {
  return render(<MemoryRouter initialEntries={["/strategies/library-turtle/versions/version-1"]}>
    <Routes><Route path="/strategies/:strategyId/versions/:versionId" element={<StrategyVersionDetailPage />} /></Routes>
  </MemoryRouter>);
}

function response(status: number, body: unknown): Response {
  return new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });
}

function finalResultsEmpty() {
  return { items: [], total: 0, counters: { approved: 0, rejected: 0, total: 0 }, groups: [], limit: 100, offset: 0, source_coverage: [] };
}

function versionDetail(strategyId: string, versionId: string, manifestSha256: string) {
  const detail = strategyVersionDetailResponse();
  return {
    ...detail,
    strategy: { ...detail.strategy, library_strategy_id: strategyId },
    version: { ...detail.version, library_strategy_id: strategyId, version_id: versionId, manifest_sha256: manifestSha256 },
    evaluation_links: detail.evaluation_links.map((link) => ({
      ...link, version_id: versionId, manifest_sha256: manifestSha256,
    })),
  };
}

function SwitchToVersionB() {
  const navigate = useNavigate();
  return <button onClick={() => navigate("/strategies/library-b/versions/version-b")}>Open version B</button>;
}

function renderSwitchable() {
  return render(<MemoryRouter initialEntries={["/strategies/library-turtle/versions/version-1"]}>
    <SwitchToVersionB />
    <Routes><Route path="/strategies/:strategyId/versions/:versionId" element={<StrategyVersionDetailPage />} /></Routes>
  </MemoryRouter>);
}

function matchingPreviewResponse(
  overrides: Partial<StrategyLibraryReusePreviewResponse> = {},
): StrategyLibraryReusePreviewResponse {
  const requestedOverrides = overrides.requested ?? {};
  return strategyReusePreviewResponse({
    ...overrides,
    requested: {
      version_id: "version-1",
      library_strategy_id: "library-turtle",
      expected_manifest_sha256: "b".repeat(64),
      symbol: "EURUSD",
      timeframe: "H1",
      direction: "LONG",
      profile_id: 7,
      requested_capital: 10000,
      requested_inputs: {},
      evaluation_windows: [{ start_utc: "2024-01-01T00:00:00Z", end_utc: "2025-01-01T00:00:00Z" }],
      ...requestedOverrides,
    },
  });
}

function completePreviewForm() {
  fireEvent.change(screen.getByLabelText("Symbol"), { target: { value: "EURUSD" } });
  fireEvent.change(screen.getByLabelText("Timeframe"), { target: { value: "H1" } });
  fireEvent.change(screen.getByLabelText("Execution profile ID"), { target: { value: "7" } });
  fireEvent.change(screen.getByLabelText("Capital"), { target: { value: "10000" } });
  fireEvent.change(screen.getByLabelText("Evaluation windows JSON"), {
    target: { value: '[["2024-01-01T00:00:00Z","2025-01-01T00:00:00Z"]]' },
  });
}

const EXTERNAL_ORIGIN = "0123456789abcdef".repeat(4);

/** A version carrying a canonical non-primary origin identity, explicitly
 * QUALIFIED and compatibility-eligible: the read-only treatment must follow
 * from the origin, never from an unqualified or incomplete qualification. */
function externalDetail(strategyId: string, versionId: string, manifestSha256: string) {
  const detail = strategyVersionDetailResponse();
  return {
    ...detail,
    strategy: { ...detail.strategy, library_strategy_id: strategyId, origin_key: EXTERNAL_ORIGIN },
    version: {
      ...detail.version, library_strategy_id: strategyId, version_id: versionId,
      manifest_sha256: manifestSha256, qualified: true, eligible_for_compatibility_execution: true,
    },
    evaluation_links: detail.evaluation_links.map((link) => ({
      ...link, version_id: versionId, manifest_sha256: manifestSha256,
    })),
  };
}

function ExternalVersionB() {
  const navigate = useNavigate();
  return <button onClick={() => navigate(`/strategies/library-b/versions/version-b?origin_key=${EXTERNAL_ORIGIN}`)}>
    Open external version B
  </button>;
}

function renderExternal(withSwitch = false) {
  return render(<MemoryRouter initialEntries={[`/strategies/library-turtle/versions/version-1?origin_key=${EXTERNAL_ORIGIN}`]}>
    {withSwitch && <ExternalVersionB />}
    <Routes><Route path="/strategies/:strategyId/versions/:versionId" element={<StrategyVersionDetailPage />} /></Routes>
  </MemoryRouter>);
}

describe("StrategyVersionDetailPage", () => {
  it("drops an old compatibility preview after an evidence refresh", async () => {
    let detail = strategyVersionDetailResponse();
    const fetcher = vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      if (url.includes("/reuse-preview?")) return response(200, matchingPreviewResponse());
      if (url.includes("/final-results-report")) return response(200, finalResultsEmpty());
      return response(200, detail);
    });
    vi.stubGlobal("fetch", fetcher);
    renderDetail();
    await screen.findByRole("button", { name: "Refresh version" });
    completePreviewForm();
    fireEvent.click(screen.getByRole("button", { name: "Preview evaluation compatibility" }));
    expect(await screen.findByRole("heading", { name: "Compatibility result: compatible" })).toBeInTheDocument();
    detail = { ...detail, version: { ...detail.version, qualified: false, eligible_for_compatibility_execution: false } };
    fireEvent.click(screen.getByRole("button", { name: "Refresh version" }));
    expect(await screen.findByText("This version is not technically qualified for compatibility execution.")).toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: "Compatibility result: compatible" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Copy preparation instruction" })).not.toBeInTheDocument();
  });
  it.each([null, "0123456789abcdef".repeat(4)])("keeps the source workspace and origin on manual/focus refresh (%s)", async (origin) => {
    const folder = "C:\\Research\\original-ea";
    const detail = strategyVersionDetailResponse();
    detail.strategy = { ...detail.strategy, workspace_directory: folder, origin_key: origin };
    const query = origin === null ? "" : `?origin_key=${origin}`;
    const route = `/strategies/library-turtle/versions/version-1${query}`;
    const fetcher = vi.fn(async (input: RequestInfo | URL) =>
      String(input).includes("/strategy-library/") ? response(200, detail) : response(200, finalResultsEmpty()));
    vi.stubGlobal("fetch", fetcher);
    render(<MemoryRouter initialEntries={[route]}><Routes>
      <Route path="/strategies/:strategyId/versions/:versionId" element={<StrategyVersionDetailPage />} />
    </Routes></MemoryRouter>);
    expect(await screen.findByText(folder)).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: folder })).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Refresh version" }));
    expect(await screen.findByText(folder)).toBeInTheDocument();
    fireEvent.focus(window);
    await waitFor(() => expect(fetcher.mock.calls.filter(([url]) => String(url).includes("/strategy-library/"))).toHaveLength(3));
    for (const [url] of fetcher.mock.calls.filter(([url]) => String(url).includes("/strategy-library/"))) {
      expect(String(url)).toBe(`/api/strategy-library/library-turtle/versions/version-1${query}`);
    }
  });

  it("previews typed inputs through encoded GET parameters and offers a constrained copyable handoff", async () => {
    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      void init;
      const url = String(input);
      if (url.includes("/reuse-preview?")) return response(200, matchingPreviewResponse({ requested: { requested_inputs: { InpRiskPerTrade: 25 } } }));
      if (url.includes("/final-results-report")) return response(200, finalResultsEmpty());
      return response(200, strategyVersionDetailResponse());
    });
    vi.stubGlobal("fetch", fetchMock);
    const user = userEvent.setup();
    const clipboardWrite = vi.fn().mockResolvedValue(undefined);
    Object.defineProperty(navigator, "clipboard", { configurable: true, value: { writeText: clipboardWrite } });
    renderDetail();

    expect(await screen.findByText(/The immutable original source is not served by this API/)).toBeInTheDocument();
    expect(screen.getByText(/Approved package is unavailable from this evaluation link/)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "candidate-2" })).toHaveAttribute("href", "/candidates/candidate-2");
    expect(screen.getByRole("link", { name: "campaign-2" })).toHaveAttribute("href", "/campaigns/campaign-2");
    expect(screen.getByText(/No specific package link is inferred/)).toBeInTheDocument();
    const approvedPackagesLink = screen.getByRole("link", { name: "Check approved packages" });
    expect(approvedPackagesLink).toHaveAttribute("href", "/packages");
    expect(approvedPackagesLink.closest("p")).toHaveTextContent("This does not claim this evaluation has an eligible package.");
    expect(screen.queryByRole("link", { name: /\.ex5/i })).not.toBeInTheDocument();
    expect(screen.getByText(/first page \(up to 100 rows\).*does not mean no final result exists/)).toBeInTheDocument();
    expect(screen.getByText(/StrategyContext.mqh/)).toBeInTheDocument();

    await user.type(screen.getByLabelText("Symbol"), "EURUSD");
    await user.type(screen.getByLabelText("Timeframe"), "H1");
    await user.type(screen.getByLabelText("Execution profile ID"), "7");
    await user.type(screen.getByLabelText("Capital"), "10000");
    fireEvent.change(screen.getByLabelText("Inputs JSON"), { target: { value: '{"InpRiskPerTrade":25}' } });
    const windowsField = screen.getByLabelText("Evaluation windows JSON");
    expect(windowsField).toHaveValue("");
    expect(windowsField).toHaveAttribute("placeholder", '[["<start_utc>","<end_utc>"]]');
    await user.click(screen.getByRole("button", { name: "Preview evaluation compatibility" }));
    expect(windowsField).toBeInvalid();
    expect(fetchMock.mock.calls.some(([input]) => String(input).includes("/reuse-preview?"))).toBe(false);
    fireEvent.change(windowsField, {
      target: { value: '[["2024-01-01T00:00:00Z","2025-01-01T00:00:00Z"]]' },
    });
    await user.click(screen.getByRole("button", { name: "Preview evaluation compatibility" }));

    expect(await screen.findByRole("heading", { name: "Compatibility result: compatible" })).toBeInTheDocument();
    expect(screen.getByText(/Executable:/)).toHaveTextContent("yes");
    expect(screen.getByText(/profile: compatible/)).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Blockers" })).toBeInTheDocument();
    const previewCall = fetchMock.mock.calls.find(([input]) => String(input).includes("/reuse-preview?"));
    expect(previewCall).toBeDefined();
    const previewUrl = new URL(String(previewCall?.[0]), "http://localhost");
    expect(previewUrl.searchParams.get("expected_manifest_sha256")).toBe("b".repeat(64));
    expect(previewUrl.searchParams.get("symbol")).toBe("EURUSD");
    expect(previewUrl.searchParams.get("timeframe")).toBe("H1");
    expect(previewUrl.searchParams.get("direction")).toBe("LONG");
    expect(previewUrl.searchParams.get("profile_id")).toBe("7");
    expect(previewUrl.searchParams.get("requested_capital")).toBe("10000");
    expect(previewUrl.searchParams.get("inputs_json")).toBe('{"InpRiskPerTrade":25}');
    expect(previewUrl.searchParams.get("evaluation_windows_json")).toBe('[ ["2024-01-01T00:00:00Z","2025-01-01T00:00:00Z"] ]'.replaceAll(" ", ""));
    expect(fetchMock.mock.calls.every(([, init]) => init?.method === undefined || init.method === "GET")).toBe(true);
    const instruction = (screen.getByRole("textbox", { name: "Preparation-only agent instruction" }) as HTMLTextAreaElement).value;
    expect(instruction).toContain("version-1");
    expect(instruction).toContain("b".repeat(64));
    expect(instruction).toContain("Do not call campaign, job, or OOS endpoints");
    expect(instruction).toContain("Do not download EX5");
    expect(instruction).toContain("Do not use an LLM");
    expect(instruction).toContain("This instruction itself confers no execution authority");
    expect(instruction).not.toContain("Do not execute or authorize it");
    expect(screen.getByText(/separate explicit intent confirmation and authorization/)).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Copy preparation instruction" }));
    expect(clipboardWrite).toHaveBeenCalledWith(instruction);
    expect(await screen.findByRole("status")).toHaveTextContent("Instruction copied.");
    expect(fetchMock).toHaveBeenCalledTimes(3);
  });

  it("renders unknown evidence separately from an incompatible criterion", async () => {
    const preview = matchingPreviewResponse({
      status: "incompatible", executable: false, blocked_reason: "direction: incompatible",
      blockers: ["timeframe: unknown", "direction: incompatible"],
      criteria: [
        { name: "timeframe", status: "unknown", reason: "No timeframe authority is recorded.", evidence: {} },
        { name: "direction", status: "incompatible", reason: "The declared direction excludes SHORT.", evidence: { declared: ["LONG"] } },
      ],
    });
    vi.stubGlobal("fetch", vi.fn(async (input: RequestInfo | URL) => {
      if (String(input).includes("/reuse-preview?")) return response(200, preview);
      if (String(input).includes("/final-results-report")) return response(200, finalResultsEmpty());
      return response(200, strategyVersionDetailResponse());
    }));
    renderDetail();
    await screen.findByRole("heading", { name: "Turtle · version-1" });
    fireEvent.change(screen.getByLabelText("Symbol"), { target: { value: "EURUSD" } });
    fireEvent.change(screen.getByLabelText("Timeframe"), { target: { value: "H1" } });
    fireEvent.change(screen.getByLabelText("Execution profile ID"), { target: { value: "7" } });
    fireEvent.change(screen.getByLabelText("Capital"), { target: { value: "10000" } });
    fireEvent.change(screen.getByLabelText("Evaluation windows JSON"), {
      target: { value: '[["2024-01-01T00:00:00Z","2025-01-01T00:00:00Z"]]' },
    });
    fireEvent.click(screen.getByRole("button", { name: "Preview evaluation compatibility" }));
    expect(await screen.findByRole("heading", { name: "Compatibility result: incompatible" })).toBeInTheDocument();
    expect(screen.getByText(/No agent handoff is available/)).toBeInTheDocument();
    expect(screen.queryByRole("textbox", { name: "Preparation-only agent instruction" })).not.toBeInTheDocument();
    expect(screen.getAllByText(/timeframe: unknown/).length).toBeGreaterThan(0);
    expect(screen.getAllByText(/direction: incompatible/).length).toBeGreaterThan(0);
    expect(screen.getByText(/Executable:/)).toHaveTextContent("no");
  });

  it.each([
    {
      label: "unknown compatibility",
      preview: matchingPreviewResponse({
        status: "unknown", executable: false, blocked_reason: "direction: unknown",
        blockers: ["direction: unknown"],
        criteria: [{ name: "direction", status: "unknown", reason: "Direction authority is unavailable.", evidence: {} }],
      }),
    },
    {
      label: "missing technical qualification",
      preview: matchingPreviewResponse({
        qualified: false, executable: false, blocked_reason: "technical qualification is incomplete",
        blockers: ["technical qualification is incomplete"],
      }),
    },
  ])("withholds handoff for $label", async ({ preview }) => {
    vi.stubGlobal("fetch", vi.fn(async (input: RequestInfo | URL) => {
      if (String(input).includes("/reuse-preview?")) return response(200, preview);
      if (String(input).includes("/final-results-report")) return response(200, finalResultsEmpty());
      return response(200, strategyVersionDetailResponse());
    }));
    renderDetail();
    await screen.findByRole("heading", { name: "Turtle · version-1" });
    fireEvent.change(screen.getByLabelText("Symbol"), { target: { value: "EURUSD" } });
    fireEvent.change(screen.getByLabelText("Timeframe"), { target: { value: "H1" } });
    fireEvent.change(screen.getByLabelText("Execution profile ID"), { target: { value: "7" } });
    fireEvent.change(screen.getByLabelText("Capital"), { target: { value: "10000" } });
    fireEvent.change(screen.getByLabelText("Evaluation windows JSON"), {
      target: { value: '[["2024-01-01T00:00:00Z","2025-01-01T00:00:00Z"]]' },
    });
    fireEvent.click(screen.getByRole("button", { name: "Preview evaluation compatibility" }));
    expect(await screen.findByText(/No agent handoff is available/)).toBeInTheDocument();
    expect(screen.queryByRole("textbox", { name: "Preparation-only agent instruction" })).not.toBeInTheDocument();
  });

  it("drops a successful A preview and copied status when the same page instance navigates to B", async () => {
    const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
      const url = new URL(String(input), "http://localhost");
      if (url.pathname.includes("/reuse-preview")) return response(200, matchingPreviewResponse());
      if (url.pathname.includes("/final-results-report")) return response(200, finalResultsEmpty());
      return url.pathname.includes("/library-b/")
        ? response(200, versionDetail("library-b", "version-b", "f".repeat(64)))
        : response(200, strategyVersionDetailResponse());
    });
    vi.stubGlobal("fetch", fetchMock);
    const user = userEvent.setup();
    const clipboardWrite = vi.fn().mockResolvedValue(undefined);
    Object.defineProperty(navigator, "clipboard", { configurable: true, value: { writeText: clipboardWrite } });
    renderSwitchable();
    await screen.findByRole("heading", { name: "Turtle · version-1" });
    completePreviewForm();
    fireEvent.click(screen.getByRole("button", { name: "Preview evaluation compatibility" }));
    expect(await screen.findByRole("textbox", { name: "Preparation-only agent instruction" })).toBeInTheDocument();
    const instructionA = (screen.getByRole("textbox", { name: "Preparation-only agent instruction" }) as HTMLTextAreaElement).value;
    await user.click(screen.getByRole("button", { name: "Copy preparation instruction" }));
    expect(await screen.findByText("Instruction copied.")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Open version B" }));
    expect(await screen.findByRole("heading", { name: "Turtle · version-b" })).toBeInTheDocument();
    expect(screen.queryByRole("textbox", { name: "Preparation-only agent instruction" })).not.toBeInTheDocument();
    expect(screen.queryByText("Instruction copied.")).not.toBeInTheDocument();
    expect(instructionA).toContain("version-1");
  });

  it.each([
    { label: "symbol", field: "Symbol", value: "GBPUSD" },
    { label: "timeframe", field: "Timeframe", value: "M15" },
    { label: "direction", field: "Direction", value: "SHORT" },
    { label: "profile", field: "Execution profile ID", value: "8" },
    { label: "capital", field: "Capital", value: "20000" },
    { label: "inputs", field: "Inputs JSON", value: "{\"risk\":1}" },
    { label: "evaluation windows", field: "Evaluation windows JSON", value: "[[\"2023-01-01T00:00:00Z\",\"2024-01-01T00:00:00Z\"]]" },
  ])("invalidates the preview and copied handoff when $label changes", async ({ field, value }) => {
    vi.stubGlobal("fetch", vi.fn(async (input: RequestInfo | URL) => {
      if (String(input).includes("/reuse-preview?")) return response(200, matchingPreviewResponse());
      if (String(input).includes("/final-results-report")) return response(200, finalResultsEmpty());
      return response(200, strategyVersionDetailResponse());
    }));
    const user = userEvent.setup();
    Object.defineProperty(navigator, "clipboard", { configurable: true, value: { writeText: vi.fn().mockResolvedValue(undefined) } });
    renderDetail();
    await screen.findByRole("heading", { name: "Turtle · version-1" });
    completePreviewForm();
    fireEvent.click(screen.getByRole("button", { name: "Preview evaluation compatibility" }));
    expect(await screen.findByRole("textbox", { name: "Preparation-only agent instruction" })).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Copy preparation instruction" }));
    expect(await screen.findByText("Instruction copied.")).toBeInTheDocument();
    fireEvent.change(screen.getByLabelText(field), { target: { value } });
    expect(screen.queryByRole("textbox", { name: "Preparation-only agent instruction" })).not.toBeInTheDocument();
    expect(screen.queryByText("Instruction copied.")).not.toBeInTheDocument();
  });

  it("submits canonical UTC windows and accepts equivalent response timestamps", async () => {
    const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
      if (String(input).includes("/reuse-preview?")) return response(200, matchingPreviewResponse({ requested: {
        evaluation_windows: [{ start_utc: "2024-01-01T00:00:00.000Z", end_utc: "2025-01-01T00:00:00.000Z" }],
      } }));
      if (String(input).includes("/final-results-report")) return response(200, finalResultsEmpty());
      return response(200, strategyVersionDetailResponse());
    });
    vi.stubGlobal("fetch", fetchMock);
    renderDetail();
    await screen.findByRole("heading", { name: "Turtle · version-1" });
    completePreviewForm();
    fireEvent.change(screen.getByLabelText("Evaluation windows JSON"), {
      target: { value: '[["2024-01-01T00:00:00.000Z","2025-01-01T00:00:00.000Z"]]' },
    });
    fireEvent.click(screen.getByRole("button", { name: "Preview evaluation compatibility" }));
    expect(await screen.findByRole("textbox", { name: "Preparation-only agent instruction" })).toBeInTheDocument();
    const call = fetchMock.mock.calls.find(([input]) => String(input).includes("/reuse-preview?"));
    const url = new URL(String(call?.[0]), "http://localhost");
    expect(url.searchParams.get("evaluation_windows_json")).toBe('[ ["2024-01-01T00:00:00Z","2025-01-01T00:00:00Z"] ]'.replaceAll(" ", ""));
  });

  it("does not restore copied status when a pending clipboard write completes after an edit", async () => {
    let resolveClipboard!: () => void;
    const clipboardWrite = vi.fn(() => new Promise<void>((resolve) => { resolveClipboard = resolve; }));
    const user = userEvent.setup();
    Object.defineProperty(navigator, "clipboard", { configurable: true, value: { writeText: clipboardWrite } });
    vi.stubGlobal("fetch", vi.fn(async (input: RequestInfo | URL) => {
      if (String(input).includes("/reuse-preview?")) return response(200, matchingPreviewResponse());
      if (String(input).includes("/final-results-report")) return response(200, finalResultsEmpty());
      return response(200, strategyVersionDetailResponse());
    }));
    renderDetail();
    await screen.findByRole("heading", { name: "Turtle · version-1" });
    completePreviewForm();
    fireEvent.click(screen.getByRole("button", { name: "Preview evaluation compatibility" }));
    await screen.findByRole("textbox", { name: "Preparation-only agent instruction" });
    await user.click(screen.getByRole("button", { name: "Copy preparation instruction" }));
    fireEvent.change(screen.getByLabelText("Symbol"), { target: { value: "GBPUSD" } });
    await act(async () => { resolveClipboard(); });
    expect(screen.queryByText("Instruction copied.")).not.toBeInTheDocument();
    expect(screen.queryByRole("textbox", { name: "Preparation-only agent instruction" })).not.toBeInTheDocument();
  });

  it("ignores a compatible preview that resolves after a form edit", async () => {
    let resolvePreview!: (result: Response) => void;
    const pending = new Promise<Response>((resolve) => { resolvePreview = resolve; });
    vi.stubGlobal("fetch", vi.fn(async (input: RequestInfo | URL) => {
      if (String(input).includes("/reuse-preview?")) return pending;
      if (String(input).includes("/final-results-report")) return response(200, finalResultsEmpty());
      return response(200, strategyVersionDetailResponse());
    }));
    renderDetail();
    await screen.findByRole("heading", { name: "Turtle · version-1" });
    completePreviewForm();
    fireEvent.click(screen.getByRole("button", { name: "Preview evaluation compatibility" }));
    await screen.findByText("Loading compatibility preview…");
    fireEvent.change(screen.getByLabelText("Symbol"), { target: { value: "GBPUSD" } });
    await act(async () => { resolvePreview(response(200, matchingPreviewResponse())); });
    expect(screen.queryByRole("textbox", { name: "Preparation-only agent instruction" })).not.toBeInTheDocument();
    expect(screen.queryByText("Loading compatibility preview…")).not.toBeInTheDocument();
  });

  it("ignores an in-flight A preview after navigation to B", async () => {
    let resolveA!: (result: Response) => void;
    const pendingA = new Promise<Response>((resolve) => { resolveA = resolve; });
    const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
      const url = new URL(String(input), "http://localhost");
      if (url.pathname.includes("/reuse-preview")) return pendingA;
      if (url.pathname.includes("/final-results-report")) return response(200, finalResultsEmpty());
      return url.pathname.includes("/library-b/")
        ? response(200, versionDetail("library-b", "version-b", "f".repeat(64)))
        : response(200, strategyVersionDetailResponse());
    });
    vi.stubGlobal("fetch", fetchMock);
    const user = userEvent.setup();
    renderSwitchable();
    await screen.findByRole("heading", { name: "Turtle · version-1" });
    completePreviewForm();
    fireEvent.click(screen.getByRole("button", { name: "Preview evaluation compatibility" }));
    await screen.findByText("Loading compatibility preview…");
    await user.click(screen.getByRole("button", { name: "Open version B" }));
    expect(await screen.findByRole("heading", { name: "Turtle · version-b" })).toBeInTheDocument();
    await act(async () => { resolveA(response(200, matchingPreviewResponse())); });
    expect(screen.queryByRole("textbox", { name: "Preparation-only agent instruction" })).not.toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: "Compatibility result: compatible" })).not.toBeInTheDocument();
    expect(screen.queryByText("Loading compatibility preview…")).not.toBeInTheDocument();
  });

  it.each([
    { label: "contradictory executable flag", preview: matchingPreviewResponse({ qualified: false, executable: true }) },
    { label: "eligible result with blocker list", preview: matchingPreviewResponse({ blockers: ["unexpected blocker"] }) },
    { label: "eligible result with blocked reason", preview: matchingPreviewResponse({ blocked_reason: "unexpected block" }) },
    { label: "wrong selected manifest", preview: matchingPreviewResponse({ manifest_sha256: "f".repeat(64) }) },
    { label: "wrong selected version", preview: matchingPreviewResponse({ version_id: "version-b" }) },
    { label: "wrong selected strategy", preview: matchingPreviewResponse({ library_strategy_id: "library-b" }) },
    { label: "contradictory criterion status", preview: matchingPreviewResponse({
      criteria: [{ name: "direction", status: "incompatible", reason: "Not compatible.", evidence: {} }],
    }) },
    { label: "missing criteria", preview: matchingPreviewResponse({ criteria: [] }) },
    { label: "forged requested version", preview: matchingPreviewResponse({ requested: { version_id: "version-b" } }) },
    { label: "forged requested strategy", preview: matchingPreviewResponse({ requested: { library_strategy_id: "library-b" } }) },
    { label: "forged requested manifest", preview: matchingPreviewResponse({ requested: { expected_manifest_sha256: "f".repeat(64) } }) },
    { label: "forged requested symbol", preview: matchingPreviewResponse({ requested: { symbol: "GBPUSD" } }) },
    { label: "forged requested inputs", preview: matchingPreviewResponse({ requested: { requested_inputs: { InpRiskPerTrade: 99 } } }) },
    { label: "forged requested windows", preview: matchingPreviewResponse({ requested: {
      evaluation_windows: [{ start_utc: "2023-01-01T00:00:00Z", end_utc: "2024-01-01T00:00:00Z" }],
    } }) },
    { label: "extra requested field", preview: matchingPreviewResponse({ requested: { unexpected: "not part of the submitted declaration" } }) },
  ])("rejects $label without displaying a handoff", async ({ label, preview: malformedPreview }) => {
    const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
      if (String(input).includes("/reuse-preview?")) return response(200, malformedPreview);
      if (String(input).includes("/final-results-report")) return response(200, finalResultsEmpty());
      return response(200, strategyVersionDetailResponse());
    });
    vi.stubGlobal("fetch", fetchMock);
    renderDetail();
    await screen.findByRole("heading", { name: "Turtle · version-1" });
    completePreviewForm();
    fireEvent.click(screen.getByRole("button", { name: "Preview evaluation compatibility" }));
    const alert = await screen.findByRole("alert");
    if (label.startsWith("forged requested")) {
      expect(alert).toHaveTextContent("exact submitted evaluation declaration");
    } else {
      expect(alert).toHaveTextContent("Invalid response body");
    }
    expect(screen.queryByRole("textbox", { name: "Preparation-only agent instruction" })).not.toBeInTheDocument();
  });

  it("refuses malformed form JSON locally without making a preview request", async () => {
    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      void init;
      if (String(input).includes("/final-results-report")) return response(200, finalResultsEmpty());
      return response(200, strategyVersionDetailResponse());
    });
    vi.stubGlobal("fetch", fetchMock);
    renderDetail();
    await screen.findByRole("heading", { name: "Turtle · version-1" });
    fireEvent.change(screen.getByLabelText("Symbol"), { target: { value: "EURUSD" } });
    fireEvent.change(screen.getByLabelText("Timeframe"), { target: { value: "H1" } });
    fireEvent.change(screen.getByLabelText("Execution profile ID"), { target: { value: "7" } });
    fireEvent.change(screen.getByLabelText("Capital"), { target: { value: "10000" } });
    fireEvent.change(screen.getByLabelText("Evaluation windows JSON"), {
      target: { value: '[["2024-01-01T00:00:00Z","2025-01-01T00:00:00Z"]]' },
    });
    fireEvent.change(screen.getByLabelText("Inputs JSON"), { target: { value: "[" } });
    fireEvent.click(screen.getByRole("button", { name: "Preview evaluation compatibility" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Enter valid JSON.");
    expect(fetchMock.mock.calls.some(([input]) => String(input).includes("/reuse-preview?"))).toBe(false);
  });

  it.each([
    { label: "version ID", field: "version_id", value: "version-foreign" },
    { label: "manifest digest", field: "manifest_sha256", value: "f".repeat(64) },
  ])("rejects evaluation links with a mismatched $label without attributing results", async ({ field, value }) => {
    const detail = strategyVersionDetailResponse();
    const validLink = detail.evaluation_links[0];
    const body = {
      ...detail,
      evaluation_links: [validLink, { ...validLink, evaluation_link_id: "evaluation-foreign", [field]: value }],
    };
    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      void init;
      return String(input).includes("/final-results-report") ? response(200, finalResultsEmpty()) : response(200, body);
    });
    vi.stubGlobal("fetch", fetchMock);
    renderDetail();
    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("Evaluation link identity is inconsistent with the selected version.");
    expect(screen.queryByText("final-oos-2")).not.toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "candidate-2" })).not.toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "campaign-2" })).not.toBeInTheDocument();
    expect(fetchMock.mock.calls.some(([input]) => String(input).includes("/strategy-library/library-turtle/versions/version-1"))).toBe(true);
    expect(fetchMock.mock.calls.every(([, init]) => init?.method === undefined || init.method === "GET")).toBe(true);
  });

  it("renders valid evaluation-link identity and its result attribution", async () => {
    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      void init;
      return String(input).includes("/final-results-report") ? response(200, finalResultsEmpty()) : response(200, strategyVersionDetailResponse());
    });
    vi.stubGlobal("fetch", fetchMock);
    renderDetail();
    await screen.findByRole("heading", { name: "Turtle · version-1" });
    expect(screen.getByText(/Native result reference: final-oos-2/)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "candidate-2" })).toHaveAttribute("href", "/candidates/candidate-2");
    expect(screen.getByRole("link", { name: "campaign-2" })).toHaveAttribute("href", "/campaigns/campaign-2");
    expect(fetchMock.mock.calls.some(([input]) => String(input).includes("/strategy-library/library-turtle/versions/version-1"))).toBe(true);
    expect(fetchMock.mock.calls.every(([, init]) => init?.method === undefined || init.method === "GET")).toBe(true);
  });

  it("renders malformed detail contracts as localized errors", async () => {
    vi.stubGlobal("fetch", vi.fn(async (input: RequestInfo | URL) =>
      String(input).includes("/final-results-report") ? response(200, finalResultsEmpty()) : response(200, {}),
    ));
    renderDetail();
    expect(await screen.findByRole("alert")).toHaveTextContent("Invalid response body");
  });

  it("renders preview validation/server errors and leaves the page usable", async () => {
    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      void init;
      if (String(input).includes("/reuse-preview?")) return response(422, { detail: "invalid evaluation" });
      if (String(input).includes("/final-results-report")) return response(200, finalResultsEmpty());
      return response(200, strategyVersionDetailResponse());
    });
    vi.stubGlobal("fetch", fetchMock);
    renderDetail();
    await screen.findByRole("heading", { name: "Turtle · version-1" });
    fireEvent.change(screen.getByLabelText("Symbol"), { target: { value: "EURUSD" } });
    fireEvent.change(screen.getByLabelText("Timeframe"), { target: { value: "H1" } });
    fireEvent.change(screen.getByLabelText("Execution profile ID"), { target: { value: "7" } });
    fireEvent.change(screen.getByLabelText("Capital"), { target: { value: "10000" } });
    fireEvent.change(screen.getByLabelText("Evaluation windows JSON"), {
      target: { value: '[["2024-01-01T00:00:00Z","2025-01-01T00:00:00Z"]]' },
    });
    fireEvent.click(screen.getByRole("button", { name: "Preview evaluation compatibility" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("invalid evaluation");
    expect(screen.getByRole("heading", { name: "Pinned dependencies and inputs" })).toBeInTheDocument();
    await waitFor(() => expect(fetchMock.mock.calls.every(([, init]) => init?.method === undefined || init.method === "GET")).toBe(true));
  });

  it("forwards an external origin selector and keeps a qualified external version read-only", async () => {
    const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
      if (String(input).includes("/final-results-report")) return response(200, finalResultsEmpty());
      return response(200, externalDetail("library-turtle", "version-1", "b".repeat(64)));
    });
    vi.stubGlobal("fetch", fetchMock);
    renderExternal();
    expect(await screen.findByRole("heading", { name: "Turtle · version-1" })).toBeInTheDocument();
    const detailCall = fetchMock.mock.calls.find(([input]) =>
      String(input).includes("/strategy-library/library-turtle/versions/version-1"));
    expect(new URL(String(detailCall?.[0]), "http://localhost").searchParams.get("origin_key")).toBe(EXTERNAL_ORIGIN);
    const notice = screen.getByRole("status");
    expect(notice).toHaveTextContent("External catalogue origin");
    expect(notice).toHaveTextContent(EXTERNAL_ORIGIN);
    expect(notice).toHaveTextContent(/read-only/);
    expect(notice).toHaveTextContent(/not queried/);
    expect(screen.getByText(/The immutable original source is not served by this API/)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Strategy library" })).toHaveAttribute("href", "/strategies");
    expect(screen.getAllByRole("link").filter((link) =>
      /^\/(designs|candidates|campaigns)\//.test(link.getAttribute("href") ?? ""))).toHaveLength(0);
    for (const identity of ["design-1", "candidate-1", "campaign-1", "design-2", "candidate-2", "campaign-2"]) {
      expect(screen.getByText(identity)).toBeInTheDocument();
    }
    if (screen.queryByLabelText("Symbol")) completePreviewForm();
    const submit = screen.queryByRole("button", { name: "Preview evaluation compatibility" });
    if (submit) {
      expect(submit).toBeDisabled();
      fireEvent.click(submit);
    }
    expect(fetchMock.mock.calls.filter(([input]) => /\/reuse-preview|\/profiles/.test(String(input)))).toHaveLength(0);
  });

  it("keeps the external origin selector when navigating to another version", async () => {
    const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
      const url = new URL(String(input), "http://localhost");
      if (url.pathname.includes("/final-results-report")) return response(200, finalResultsEmpty());
      return url.pathname.includes("/library-b/")
        ? response(200, externalDetail("library-b", "version-b", "f".repeat(64)))
        : response(200, externalDetail("library-turtle", "version-1", "b".repeat(64)));
    });
    vi.stubGlobal("fetch", fetchMock);
    const user = userEvent.setup();
    renderExternal(true);
    expect(await screen.findByRole("heading", { name: "Turtle · version-1" })).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Open external version B" }));
    expect(await screen.findByRole("heading", { name: "Turtle · version-b" })).toBeInTheDocument();
    const detailCalls = fetchMock.mock.calls.filter(([input]) => String(input).includes("/strategy-library/"));
    expect(detailCalls).toHaveLength(2);
    expect(detailCalls.map(([input]) =>
      new URL(String(input), "http://localhost").searchParams.get("origin_key"))).toEqual([EXTERNAL_ORIGIN, EXTERNAL_ORIGIN]);
    expect(screen.getByRole("status")).toHaveTextContent(EXTERNAL_ORIGIN);
  });

  it("does not attribute a primary approved final result to an external catalogue origin", async () => {
    vi.stubGlobal("fetch", vi.fn(async (input: RequestInfo | URL) => String(input).includes("/final-results-report")
      ? response(200, {
          items: [{
            candidate_id: "candidate-2", campaign_id: "campaign-2", verdict: "approved",
            symbol: "EURUSD", timeframe: "H1", strategy_id: "design-2", display_name: "Turtle",
            design_id: "design-2", completed_at_utc: "2026-09-24T00:00:00Z",
            metrics: {
              total_net_profit: 12.5, return_to_max_drawdown: 1.1, max_drawdown: 11.4,
              max_drawdown_percent: 2.2, profit_factor: 1.4, total_trades: 30,
            },
            source: { id: "operational", label: "Operational database", campaign_id: null },
            result_key: "operational:candidate-2",
          }],
          total: 1, counters: { approved: 1, rejected: 0, total: 1 },
          groups: [{ symbol: "EURUSD", timeframe: "H1", count: 1 }],
          limit: 100, offset: 0,
          source_coverage: [{
            source_id: "operational", label: "Operational database", available: true,
            count: 1, schema: 1, cause: null,
          }],
        })
      : response(200, externalDetail("library-turtle", "version-1", "b".repeat(64)))));
    renderExternal();
    expect(await screen.findByRole("heading", { name: "Turtle · version-1" })).toBeInTheDocument();
    const outcome = await screen.findByText(/Final outcome:/);
    expect(outcome).toHaveTextContent(/not resolved across catalogue origins/i);
    expect(outcome).not.toHaveTextContent(/approved for demo/i);
  });
});
