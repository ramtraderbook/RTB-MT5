import { Link, Route, Routes } from "react-router-dom";
import { CampaignsListPage } from "./pages/CampaignsListPage";
import { CampaignCreatePage } from "./pages/CampaignCreatePage";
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
        <Link to="/create-campaign">Create campaign</Link>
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
          {/* Deliberately NOT `/campaigns/new`, which reads better but would
              sit under `/campaigns/:campaignId`. React Router ranks a static
              segment above a dynamic one, so a campaign whose operator-chosen
              `campaign_id` is literally "new" would have an unreachable
              detail page. `/audits/run` has no such hazard because no
              `/audits/:id` route exists. */}
          <Route path="/create-campaign" element={<CampaignCreatePage />} />
          <Route path="/campaigns/:campaignId" element={<CampaignDetailPage />} />
          <Route path="/candidates/:candidateId" element={<CandidateDetailPage />} />
          <Route path="/packages" element={<ApprovedPackagesPage />} />
          <Route path="/packages/:approvedPackageId/audits" element={<PackageAuditsPage />} />
          <Route path="/audit-results" element={<AuditResultsPage />} />
          <Route path="/audits/run" element={<AuditRunPage />} />
          {/* Catch-all: every URL outside the 8 routes above resolves to an
              explicit not-found screen instead of a blank `<main>`. */}
          <Route path="*" element={<NotFoundPage />} />
        </Routes>
      </main>
    </div>
  );
}
