import { useEffect, useState } from "react";
import { Link, Route, Routes } from "react-router-dom";
import { apiHref } from "./api/client";
import { getResultsSource, type ResultsSource } from "./api/resultsSource";
import { ApprovedPackagesPage } from "./pages/ApprovedPackagesPage";
import { AuditResultsPage } from "./pages/AuditResultsPage";
import { AuditRunPage } from "./pages/AuditRunPage";
import { CampaignCreatePage } from "./pages/CampaignCreatePage";
import { CampaignDetailPage } from "./pages/CampaignDetailPage";
import { CampaignsListPage } from "./pages/CampaignsListPage";
import { CandidateDetailPage } from "./pages/CandidateDetailPage";
import { DesignDetailPage } from "./pages/DesignDetailPage";
import { NotFoundPage } from "./pages/NotFoundPage";
import { OperatorJobsPage } from "./pages/OperatorJobsPage";
import { PackageAuditsPage } from "./pages/PackageAuditsPage";
import { ResearchRequestsPage } from "./pages/ResearchRequestsPage";
import { ResultsViewerPage } from "./pages/ResultsViewerPage";
import { FinalResultsPage } from "./pages/FinalResultsPage";
import { FinalResultDetailPage } from "./pages/FinalResultDetailPage";
import { StrategyLibraryPage } from "./pages/StrategyLibraryPage";
import { StrategyVersionDetailPage } from "./pages/StrategyVersionDetailPage";

export function App() {
  const [resultsSource, setResultsSource] = useState<ResultsSource | null | undefined>(undefined);
  const [sourceError, setSourceError] = useState<string | null>(null);

  useEffect(() => {
    void getResultsSource().then((result) => {
      if (result.kind === "ok") setResultsSource(result.data);
      else if (result.kind === "notFound") setResultsSource(null);
      else setSourceError(result.kind === "backendError" ? result.message : "Invalid results source response");
    });
  }, []);

  if (resultsSource === undefined && sourceError === null) {
    return <main id="main-content"><p role="status">Loading application…</p></main>;
  }
  if (sourceError !== null) {
    return <main id="main-content"><p role="alert">Results source probe failed: {sourceError}</p></main>;
  }
  if (resultsSource?.mode === "read_only") {
    return <ResultsViewerPage source={resultsSource} />;
  }

  /* Everything below is the NORMAL operator shell, reached two ways.
   *
   * `mode: "operator"` is the paired backend's explicit answer -- the
   * route asserts it rather than the shell inferring it from an absence.
   * `resultsSource === null` is the 404 COMPATIBILITY FALLBACK: a backend
   * started before that route existed still answers 404 here, and a
   * frontend reloaded against it must keep working. Any other outcome
   * (unknown mode, malformed body, network failure, 5xx) already returned
   * the error alert above instead of choosing a shell. */

  return (
    <div className="app-shell">
      <a className="skip-link" href="#main-content">Skip to content</a>
      <header className="app-header">
      <div><h1>RTB · MT5</h1><span>Evidence-first research</span></div>
      <nav aria-label="Research workflow">
        <Link to="/research-requests">Request monitoring</Link>
        <Link to="/operator-jobs">Jobs</Link>
        <Link to="/">Campaigns</Link>
        <Link to="/create-campaign">Authoring</Link>
        <Link to="/packages">Approved for demo</Link>
        <Link to="/audit-results">Audits</Link>
        <Link to="/final-results">Final results</Link>
        <Link to="/strategies">Strategy library</Link>
        <a href={apiHref("/reports/final-results.html?verdict=approved")} target="_blank" rel="noreferrer">
          Approved results report
        </a>
        <a href={apiHref("/pipeline-map/pipeline-atlas.html")} target="_blank" rel="noreferrer">
          Mapa del pipeline
        </a>
        {/* THE WHOLE REPORT TREE, reachable from the menu.
            The per-candidate links reach a candidate's own reports; this
            reaches the index, which is the only place a run whose
            directory is NOT named after a candidate can be found at all
            -- the design-phase smoke and diagnostic runs, and anything
            predating the naming convention. Robustness pages are NOT in
            that set: the driver stamps the candidate on them, so they
            already appear on its detail page.
            An `<a>` and not a `<Link>`: the index is a static page the
            BACKEND serves, not a route in this app -- `apiHref` gives it
            the same dev-proxy prefix every fetch gets. */}
        <a href={apiHref("/reports/index.html")} target="_blank" rel="noreferrer">
          Reports
        </a>
      </nav>
      </header>
      <main id="main-content">
        <Routes>
          <Route path="/" element={<CampaignsListPage />} />
          {/* Deliberately NOT `/campaigns/new`, which reads better but would
              sit under `/campaigns/:campaignId`. React Router ranks a static
              segment above a dynamic one, so a campaign whose operator-chosen
              `campaign_id` is literally "new" would have an unreachable
              detail page. `/audits/run` has no such hazard because no
              `/audits/:id` route exists. */}
          <Route path="/create-campaign" element={<CampaignCreatePage />} />
          <Route path="/campaigns/:campaignId" element={<CampaignDetailPage />} />
          <Route path="/candidates/:candidateId" element={<CandidateDetailPage />} />
          <Route path="/designs/:designId" element={<DesignDetailPage />} />
          <Route path="/packages" element={<ApprovedPackagesPage />} />
          <Route path="/packages/:approvedPackageId/audits" element={<PackageAuditsPage />} />
          <Route path="/audit-results" element={<AuditResultsPage />} />
          <Route path="/audits/run" element={<AuditRunPage />} />
          <Route path="/research-requests" element={<ResearchRequestsPage />} />
          <Route path="/operator-jobs" element={<OperatorJobsPage />} />
          <Route path="/final-results" element={<FinalResultsPage />} />
          <Route path="/strategies" element={<StrategyLibraryPage />} />
          <Route path="/strategies/:strategyId/versions/:versionId" element={<StrategyVersionDetailPage />} />
          {/* Source AND candidate in the path: two sources can hold the same
              business candidate id. The one-segment route below keeps every
              existing direct URL valid and resolves to the operational
              source, which is where those URLs always pointed. */}
          <Route path="/final-results/:sourceId/:candidateId" element={<FinalResultDetailPage />} />
          <Route path="/final-results/:candidateId" element={<FinalResultDetailPage />} />
          {/* Catch-all: every URL outside the routes above resolves to an
              explicit not-found screen instead of a blank `<main>`. */}
          <Route path="*" element={<NotFoundPage />} />
        </Routes>
      </main>
    </div>
  );
}
