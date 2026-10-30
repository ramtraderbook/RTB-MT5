import { describe, expect, it } from "vitest";
import {
  isApprovedPackageResponse,
  isArrayOf,
  isAuditResultResponse,
  isCampaignResponse,
  isCandidateDetailResponse,
  isDivergenceDecisionResponse,
  isCandidateResponse,
  isFinalResultSourceCoverageItem,
  isFinalResultsReportResponse,
  isJsonObject,
  isReportResponse,
  isResearchBindingResponse,
  isStrategyLibraryVersionDetailResponse,
} from "./guards";
import {
  approvedPackageResponse,
  auditResultResponse,
  campaignResponse,
  candidateDetailResponse,
  candidateResponse,
  reportResponse,
  researchBindingResponse,
  strategyVersionDetailResponse,
} from "../test/fixtures";

describe("strategy source workspace fields", () => {
  it.each([["authorship", "approved"], ["workspace_directory", 42]])("rejects malformed optional %s", (field, value) => {
    const detail = strategyVersionDetailResponse();
    expect(isStrategyLibraryVersionDetailResponse({
      ...detail, strategy: { ...detail.strategy, [field]: value },
    })).toBe(false);
  });
  it("preserves legacy absence and validated optional references", () => {
    const detail = strategyVersionDetailResponse();
    expect(isStrategyLibraryVersionDetailResponse(detail)).toBe(true);
    expect(isStrategyLibraryVersionDetailResponse({
      ...detail, strategy: { ...detail.strategy, authorship: "registered", workspace_directory: "C:\\Research\\EA" },
    })).toBe(true);
  });
});

/** Drops one key from a contract-complete fixture, producing exactly the
 * body a backend violating its own `response_model` would send. */
function without(body: object, field: string): Record<string, unknown> {
  const copy: Record<string, unknown> = { ...body };
  delete copy[field];
  return copy;
}

const ALL_GUARDS: { name: string; guard: (value: unknown) => boolean }[] = [
  { name: "isCampaignResponse", guard: isCampaignResponse },
  { name: "isCandidateResponse", guard: isCandidateResponse },
  { name: "isCandidateDetailResponse", guard: isCandidateDetailResponse },
  { name: "isApprovedPackageResponse", guard: isApprovedPackageResponse },
  { name: "isAuditResultResponse", guard: isAuditResultResponse },
  { name: "isReportResponse", guard: isReportResponse },
  { name: "isResearchBindingResponse", guard: isResearchBindingResponse },
];

describe("response contract guards", () => {
  it("accepts the contract-complete body of every response model", () => {
    expect(isCampaignResponse(campaignResponse())).toBe(true);
    expect(isCandidateResponse(candidateResponse())).toBe(true);
    expect(isCandidateDetailResponse(candidateDetailResponse())).toBe(true);
    expect(isApprovedPackageResponse(approvedPackageResponse())).toBe(true);
    expect(isAuditResultResponse(auditResultResponse())).toBe(true);
  });

  // The defect this whole change exists to fix: a SHAPE check (`typeof
  // value === "object"`) accepts `{}`, so an empty 200 body reached the
  // views and threw on the first missing field.
  for (const { name, guard } of ALL_GUARDS) {
    it(`${name} rejects an empty object, which a shape-only check accepted`, () => {
      expect(guard({})).toBe(false);
    });

    it(`${name} rejects arrays, null and primitives`, () => {
      expect(guard([])).toBe(false);
      expect(guard(null)).toBe(false);
      expect(guard("camp-1")).toBe(false);
      expect(guard(7)).toBe(false);
    });
  }

  it("rejects a research-binding body missing any single required field", () => {
    const complete = researchBindingResponse();
    for (const field of Object.keys(complete)) {
      expect(isResearchBindingResponse(without(complete, field))).toBe(false);
    }
  });

  it("rejects a report body missing any single required field", () => {
    /* Without this loop an OMITTED entry in
       `REPORT_FIELDS` is caught by nothing: the fixture is
       contract-complete, so only a wrong-TYPE spec would ever flip a
       rendering assertion. */
    const complete = reportResponse();
    for (const field of Object.keys(complete)) {
      expect(isReportResponse(without(complete, field))).toBe(false);
    }
  });

  describe("report search-cost evidence", () => {
    const complete = {
      verdict: "below",
      trade_count: 841,
      trial_count: 5,
      sharpe_per_trade: 0.3350831,
      undeflated_confidence: 0.7514497,
      selection_bar: 0.596297,
      deflated_confidence: 0.2982779,
      approximate: true,
      measurable: true,
      charged: true,
      confident: false,
    };

    it("accepts the complete typed object and null for a legacy report", () => {
      expect(isReportResponse({ ...reportResponse(), search_cost: complete })).toBe(true);
      expect(isReportResponse({ ...reportResponse(), search_cost: null })).toBe(true);
    });

    it("rejects a nested object missing any required nullable field", () => {
      for (const field of Object.keys(complete)) {
        expect(
          isReportResponse(
            { ...reportResponse(), search_cost: without(complete, field) },
          ),
        ).toBe(false);
      }
    });

    it("rejects invalid verdicts, non-boolean flags, fractional counts, and non-finite metrics", () => {
      expect(
        isReportResponse({ ...reportResponse(), search_cost: { ...complete, verdict: "unknown" } }),
      ).toBe(false);
      expect(
        isReportResponse({ ...reportResponse(), search_cost: { ...complete, approximate: 1 } }),
      ).toBe(false);
      expect(
        isReportResponse({ ...reportResponse(), search_cost: { ...complete, trial_count: 2.5 } }),
      ).toBe(false);
      expect(
        isReportResponse(
          { ...reportResponse(), search_cost: { ...complete, deflated_confidence: Infinity } },
        ),
      ).toBe(false);
    });

    it("accepts null independently for every nested field", () => {
      for (const field of Object.keys(complete)) {
        expect(
          isReportResponse(
            { ...reportResponse(), search_cost: { ...complete, [field]: null } },
          ),
        ).toBe(true);
      }
    });
  });

  it("rejects a campaign body missing any single required field", () => {
    const complete = campaignResponse();
    for (const field of Object.keys(complete)) {
      expect(isCampaignResponse(without(complete, field))).toBe(false);
    }
  });

  it("rejects a candidate-detail body missing any single required field", () => {
    const complete = candidateDetailResponse();
    for (const field of Object.keys(complete)) {
      expect(isCandidateDetailResponse(without(complete, field))).toBe(false);
    }
  });

  it("rejects an audit-result body missing any single required field", () => {
    const complete = auditResultResponse();
    for (const field of Object.keys(complete)) {
      expect(isAuditResultResponse(without(complete, field))).toBe(false);
    }
  });

  it("rejects an approved-package body missing any single required field", () => {
    const complete = approvedPackageResponse();
    for (const field of Object.keys(complete)) {
      expect(isApprovedPackageResponse(without(complete, field))).toBe(false);
    }
  });

  it("rejects a field carrying the wrong primitive kind", () => {
    expect(isCampaignResponse({ ...campaignResponse(), id: "1" })).toBe(false);
    expect(isCampaignResponse({ ...campaignResponse(), campaign_id: 1 })).toBe(false);
    expect(isCampaignResponse({ ...campaignResponse(), spec: "not an object" })).toBe(false);
    expect(isCandidateResponse({ ...candidateResponse(), complexity_score: "1.5" })).toBe(false);
    expect(isAuditResultResponse({ ...auditResultResponse(), deal_count: "0" })).toBe(false);
  });

  it("rejects null in a field the contract declares non-nullable", () => {
    expect(isCampaignResponse({ ...campaignResponse(), state: null })).toBe(false);
    expect(isCandidateResponse({ ...candidateResponse(), params: null })).toBe(false);
    expect(isAuditResultResponse({ ...auditResultResponse(), threshold_config: null })).toBe(false);
  });

  it("accepts null in a field the contract declares nullable", () => {
    expect(isCandidateResponse({ ...candidateResponse(), lineage_strategy_id: null })).toBe(true);
    expect(isAuditResultResponse({ ...auditResultResponse(), blocked_reason: null })).toBe(true);
    expect(isAuditResultResponse({ ...auditResultResponse(), comparison: null })).toBe(true);
  });

  // `X | null` is not `X | undefined`: an ABSENT key is a contract
  // violation even when the field is nullable, because `undefined` is what
  // reaches a view and crashes it, not `null`.
  it("still rejects a nullable field that is absent rather than null", () => {
    expect(isCandidateResponse(without(candidateResponse(), "lineage_strategy_id"))).toBe(false);
    expect(isAuditResultResponse(without(auditResultResponse(), "blocked_reason"))).toBe(false);
    expect(isCandidateDetailResponse(without(candidateDetailResponse(), "oos_result"))).toBe(false);
  });

  // `phase-8-round2` R2-F1: the optimization block joined the contract, so
  // the guard has to treat it exactly like the four blocks that preceded
  // it â€” populated is fine, `null` is fine, ABSENT is a violation.
  describe("optimization_result (the fifth evidence block)", () => {
    it("accepts a contract-complete body carrying a populated block", () => {
      expect(
        isCandidateDetailResponse(
          candidateDetailResponse({
            optimization_result: {
              id: 1,
              candidate_id: 5,
              pass_number: 2,
              base_params: { period: 14 },
              grid_points: [{ period: 14 }],
              grid_metrics: [{ net_profit: 10 }],
              scores: [0.5, 2.5],
              objective_name: "net_profit_over_max_drawdown",
              best_index: 1,
              best_params: { period: 21 },
              best_score: 7.5,
              evaluation_from_utc: "2026-01-01T00:00:00Z",
              evaluation_to_utc: "2026-06-30T00:00:00Z",
              passed: true,
              recorded_at_utc: "2026-01-01T00:00:00Z",
            },
          }),
        ),
      ).toBe(true);
    });

    it("accepts null, the 'never reached OPTIMIZED' value", () => {
      expect(
        isCandidateDetailResponse({ ...candidateDetailResponse(), optimization_result: null }),
      ).toBe(true);
    });

    it("rejects a body that omits it entirely", () => {
      expect(
        isCandidateDetailResponse(without(candidateDetailResponse(), "optimization_result")),
      ).toBe(false);
    });

    it("rejects a non-object, non-null value", () => {
      expect(
        isCandidateDetailResponse({ ...candidateDetailResponse(), optimization_result: 2 }),
      ).toBe(false);
      expect(
        isCandidateDetailResponse({ ...candidateDetailResponse(), optimization_result: [] }),
      ).toBe(false);
    });
  });

  // Forward compatibility: a backend that ADDS a field is not breaking any
  // view, so an unknown extra key must not turn a good deploy into a
  // client-side outage.
  describe("tick divergence projections", () => {
    const common = {
      id: 17, professional_attempt_id: "attempt-1", stage: "final-in-sample", ordinal: 1,
      is_oos: true, status: "pending", receipt_sha256: "a".repeat(64), payload_sha256: "b".repeat(64),
      actionable: true, recorded_at_utc: "2026-01-01T00:00:00Z", source_evidence: {}, active_facts: [], decision: null,
    };

    it("accepts OOS projections only when performance keys are absent", () => {
      expect(isCandidateDetailResponse({ ...candidateDetailResponse(), tick_divergences: [{ ...common, projection_kind: "oos" }] })).toBe(true);
      for (const key of ["weights", "net_profit", "gross_profit", "gross_loss", "net_profit_fraction", "gross_profit_fraction", "gross_loss_fraction", "net_profit_weight", "gross_profit_weight", "gross_loss_weight", "performance", "performance_metrics", "result", "result_metrics"]) {
        expect(isCandidateDetailResponse({ ...candidateDetailResponse(), tick_divergences: [{ ...common, projection_kind: "oos", [key]: key === "weights" ? { net_profit_fraction: 0.1, gross_profit_fraction: null, gross_loss_fraction: null } : 0.1 }] })).toBe(false);
      }
    });

    it("requires all nullable non-OOS weight fields", () => {
      const nonOos = { ...common, is_oos: false, projection_kind: "non_oos", weights: { net_profit_fraction: 0.1, gross_profit_fraction: null, gross_loss_fraction: 0.3 } };
      expect(isCandidateDetailResponse({ ...candidateDetailResponse(), tick_divergences: [nonOos] })).toBe(true);
      expect(isCandidateDetailResponse({ ...candidateDetailResponse(), tick_divergences: [{ ...nonOos, weights: { net_profit_fraction: 0.1, gross_profit_fraction: null } }] })).toBe(false);
    });

    it("accepts only coherent decision responses", () => {
      expect(isDivergenceDecisionResponse({ incident_id: 17, decision: "reject", disposition: "rejected", actionable: false })).toBe(true);
      expect(isDivergenceDecisionResponse({ incident_id: 17, decision: "reject", disposition: "resumable", actionable: false })).toBe(false);
    });
  });

  it("accepts an unknown extra field", () => {
    expect(isCampaignResponse({ ...campaignResponse(), a_new_backend_field: 1 })).toBe(true);
  });

  // Documented limitation, asserted so it stays a deliberate choice rather
  // than an accident: `Record<string, unknown>` fields mirror `dict[str, Any]`
  // and have no field-level contract, and the four evidence blocks are
  // rendered generically, so neither is validated below its first level.
  it("checks Record fields and evidence blocks only one level deep, as documented", () => {
    expect(isCampaignResponse({ ...campaignResponse(), spec: { anything: [1, 2, 3] } })).toBe(true);
    expect(
      isCandidateDetailResponse({
        ...candidateDetailResponse(),
        oos_result: { not: "an OOSResultResponse" },
      }),
    ).toBe(true);
  });
});

describe("isStrategyLibraryVersionDetailResponse evaluation-link identity", () => {
  it.each([
    { label: "version ID", field: "version_id", value: "version-foreign" },
    { label: "manifest digest", field: "manifest_sha256", value: "f".repeat(64) },
  ])("rejects the whole response when an evaluation link has a mismatched $label", ({ field, value }) => {
    const detail = strategyVersionDetailResponse();
    const firstLink = detail.evaluation_links[0];
    expect(isStrategyLibraryVersionDetailResponse({
      ...detail,
      evaluation_links: [firstLink, { ...firstLink, evaluation_link_id: "evaluation-foreign", [field]: value }],
    })).toBe(false);
  });

  it("accepts an empty evaluation-link list and links matching the returned version", () => {
    const detail = strategyVersionDetailResponse();
    expect(isStrategyLibraryVersionDetailResponse(detail)).toBe(true);
    expect(isStrategyLibraryVersionDetailResponse({ ...detail, evaluation_links: [] })).toBe(true);
  });
});

describe("isArrayOf", () => {
  const isCampaignList = isArrayOf(isCampaignResponse);

  it("accepts an empty list, so an empty result stays an empty state", () => {
    expect(isCampaignList([])).toBe(true);
  });

  it("accepts a list whose every element satisfies the element contract", () => {
    expect(isCampaignList([campaignResponse(), campaignResponse({ id: 2 })])).toBe(true);
  });

  it("rejects a list with a single contract-violating element", () => {
    expect(isCampaignList([campaignResponse(), { id: 2, campaign_id: "camp-2" }])).toBe(false);
  });

  it("rejects a non-array", () => {
    expect(isCampaignList(campaignResponse())).toBe(false);
    expect(isCampaignList(null)).toBe(false);
  });
});

describe("isJsonObject", () => {
  it("separates JSON objects from null, arrays and primitives", () => {
    expect(isJsonObject({})).toBe(true);
    expect(isJsonObject(null)).toBe(false);
    expect(isJsonObject([])).toBe(false);
    expect(isJsonObject("x")).toBe(false);
  });
});

/** `GET /final-results-report` is the multi-source catalogue: one row per
 * (source, candidate), which is exactly what makes a candidate-id collision
 * two distinct rows instead of one overwritten one. */
function catalogueReport() {
  return {
    items: [{
      candidate_id: "cand",
      campaign_id: "camp",
      verdict: "approved",
      symbol: "EURUSD",
      timeframe: "H1",
      strategy_id: "design",
      display_name: "Design",
      design_id: "design-1",
      completed_at_utc: "2026-01-01T00:00:00Z",
      metrics: {
        total_net_profit: 15,
        return_to_max_drawdown: null,
        max_drawdown: null,
        max_drawdown_percent: null,
        profit_factor: null,
        total_trades: 3,
      },
      source: { id: "operational", label: "Operational database", campaign_id: null },
      result_key: "operational:cand",
      detail_url: "/final-results-report/sources/operational/cand",
    }],
    total: 1,
    counters: { approved: 1, rejected: 0, total: 1 },
    groups: [{ symbol: "EURUSD", timeframe: "H1", count: 1 }],
    limit: 25,
    offset: 0,
    source_coverage: [{
      source_id: "operational", label: "Operational database", available: true,
      count: 1, schema: 64, cause: null,
    }],
  };
}

describe("isFinalResultsReportResponse", () => {
  it("accepts the multi-source catalogue contract", () => {
    expect(isFinalResultsReportResponse(catalogueReport())).toBe(true);
  });

  it("accepts an unavailable source in the coverage list", () => {
    const body = {
      ...catalogueReport(),
      source_coverage: [
        ...catalogueReport().source_coverage,
        { source_id: "pilot", label: "Pilot", available: false, count: 0, schema: null, cause: "missing" },
      ],
    };
    expect(isFinalResultsReportResponse(body)).toBe(true);
  });

  it("rejects a row without source identity or result_key", () => {
    for (const field of ["source", "result_key"]) {
      const body = catalogueReport();
      body.items = [without(body.items[0], field) as never];
      expect(isFinalResultsReportResponse(body)).toBe(false);
    }
  });

  it("rejects a batch metric contract violation", () => {
    const body = catalogueReport();
    body.items[0].metrics = { ...body.items[0].metrics, total_trades: "3" as never };
    expect(isFinalResultsReportResponse(body)).toBe(false);
  });

  it("rejects a missing source_coverage list, which would hide an unavailable source", () => {
    const body = without(catalogueReport(), "source_coverage");
    expect(isFinalResultsReportResponse(body)).toBe(false);
  });

  it("accepts the same candidate id in two sources as two distinct results", () => {
    const body = catalogueReport();
    body.items = [
      body.items[0],
      {
        ...body.items[0],
        result_key: "pilot:cand",
        source: { id: "pilot", label: "Pilot", campaign_id: null },
      },
    ];
    expect(isFinalResultsReportResponse(body)).toBe(true);
  });

  it("rejects a result_key that contradicts its own source and candidate id", () => {
    const contradicted = catalogueReport();
    contradicted.items[0].result_key = "pilot:cand";
    expect(isFinalResultsReportResponse(contradicted)).toBe(false);

    const shortened = catalogueReport();
    shortened.items[0].result_key = "cand";
    expect(isFinalResultsReportResponse(shortened)).toBe(false);

    const wrongCandidate = catalogueReport();
    wrongCandidate.items[0].result_key = "operational:other";
    expect(isFinalResultsReportResponse(wrongCandidate)).toBe(false);
  });

  it("rejects a response that repeats one result_key", () => {
    const body = catalogueReport();
    const duplicate = { ...body.items[0], candidate_id: "other", result_key: "operational:cand" };
    body.items = [body.items[0], duplicate as never];
    expect(isFinalResultsReportResponse(body)).toBe(false);
  });

  it("rejects a duplicate that only collides on the source-qualified identity", () => {
    const body = catalogueReport();
    body.items = [
      body.items[0],
      {
        ...body.items[0],
        campaign_id: "other-campaign",
        symbol: "GBPUSD",
        timeframe: "M15",
      },
    ];
    expect(isFinalResultsReportResponse(body)).toBe(false);
  });
});

describe("isFinalResultSourceCoverageItem", () => {
  it("requires an explicit availability and cause", () => {
    expect(isFinalResultSourceCoverageItem({
      source_id: "pilot", label: "Pilot", available: false, count: 0, schema: null,
      cause: "incompatible_schema",
    })).toBe(true);
    expect(isFinalResultSourceCoverageItem({
      source_id: "pilot", label: "Pilot", available: false, count: 0, schema: null,
    })).toBe(false);
  });
});
