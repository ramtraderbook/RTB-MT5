import { Link, Route, Routes } from "react-router-dom";
import { CampaignsListPage } from "./pages/CampaignsListPage";
import { CampaignDetailPage } from "./pages/CampaignDetailPage";
import { CandidateDetailPage } from "./pages/CandidateDetailPage";
import { ApprovedPackagesPage } from "./pages/ApprovedPackagesPage";
import { PackageAuditsPage } from "./pages/PackageAuditsPage";
import { AuditResultsPage } from "./pages/AuditResultsPage";
import { AuditRunPage } from "./pages/AuditRunPage";
import { NotFoundPage } from "./pages/NotFoundPage";

export function App() {
  return (
    <div>
      <nav>
        <Link to="/">Campaigns</Link>
        {" | "}
        <Link to="/packages">Approved packages</Link>
        {" | "}
        <Link to="/audit-results">Audit results</Link>
        {" | "}
        <Link to="/audits/run">Run audit</Link>
      </nav>
      <main>
        <Routes>
          <Route path="/" element={<CampaignsListPage />} />
          <Route path="/campaigns/:campaignId" element={<CampaignDetailPage />} />
          <Route path="/candidates/:candidateId" element={<CandidateDetailPage />} />
          <Route path="/packages" element={<ApprovedPackagesPage />} />
          <Route path="/packages/:approvedPackageId/audits" element={<PackageAuditsPage />} />
          <Route path="/audit-results" element={<AuditResultsPage />} />
          <Route path="/audits/run" element={<AuditRunPage />} />
          {/* Catch-all: every URL outside the 7 routes above resolves to an
              explicit not-found screen instead of a blank `<main>`. */}
          <Route path="*" element={<NotFoundPage />} />
        </Routes>
      </main>
    </div>
  );
}
