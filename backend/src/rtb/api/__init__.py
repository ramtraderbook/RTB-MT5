"""Minimal local FastAPI web API (`rtb.api`, change `phase-8a-web-api`).

Exposes Phases 1-7 data (campaigns, candidates, robustness evidence,
approved packages, audit results) read-only to a single local operator,
plus one on-demand audit-execution endpoint (PR2). Binds to `127.0.0.1`
only, no authentication (spec `web-api`, requirement "Loopback Binding,
No Authentication").

This package MUST NEVER import `rtb.tester` (the sole process-launch
surface), `rtb.mcp`, or `rtb.permissions`, MUST NOT define/import/expose
any order-mutation symbol, and MUST NOT add a `Capability` enum member or
alter `MODE_CAPABILITIES` (spec `web-api`, requirement "No
Trade/Order-Mutation Surface Introduced"; spec `terminal-permissions`,
requirement "rtb.api Never Imports rtb.tester"). See
`backend/tests/test_permissions.py::TestApiModuleCoveredByStructuralScan`
for the structural proof.
"""

from __future__ import annotations
