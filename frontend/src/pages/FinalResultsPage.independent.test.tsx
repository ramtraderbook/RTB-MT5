import { render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { expect, it, vi } from "vitest";
import { FinalResultsPage } from "./FinalResultsPage";

it("S5/S8: never promises an automatic upgrade for a newer schema", async () => {
  vi.stubGlobal("fetch", async () => new Response(JSON.stringify({
    items: [], total: 0, counters: { approved: 0, rejected: 0, total: 0 },
    groups: [], limit: 25, offset: 0,
    source_coverage: [
      { source_id: "operational", label: "Operational", available: true, count: 0, schema: 97, cause: null },
      { source_id: "newer", label: "Newer build", available: false, count: 0, schema: 98, cause: "incompatible_schema" },
    ],
  }), { status: 200 }));
  render(<MemoryRouter><FinalResultsPage /></MemoryRouter>);
  await screen.findByLabelText("Catalogue totals");
  expect(document.body).not.toHaveTextContent("older database format");
  expect(document.body).not.toHaveTextContent("upgraded automatically");
});
