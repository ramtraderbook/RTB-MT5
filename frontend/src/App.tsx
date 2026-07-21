import { Link, Route, Routes } from "react-router-dom";
import { CampaignsListPage } from "./pages/CampaignsListPage";
import { CampaignDetailPage } from "./pages/CampaignDetailPage";
import { ApprovedPackagesPage } from "./pages/ApprovedPackagesPage";
import { PackageAuditsPage } from "./pages/PackageAuditsPage";
import { AuditResultsPage } from "./pages/AuditResultsPage";

export function App() {
  return (
    <div>
      <nav>
        <Link to="/">Campaigns</Link>
        {" | "}
        <Link to="/packages">Approved packages</Link>
        {" | "}
        <Link to="/audit-results">Audit results</Link>
      </nav>
      <main>
        <Routes>
          <Route path="/" element={<CampaignsListPage />} />
          <Route path="/campaigns/:campaignId" element={<CampaignDetailPage />} />
          <Route path="/packages" element={<ApprovedPackagesPage />} />
          <Route path="/packages/:approvedPackageId/audits" element={<PackageAuditsPage />} />
          <Route path="/audit-results" element={<AuditResultsPage />} />
        </Routes>
      </main>
    </div>
  );
}
