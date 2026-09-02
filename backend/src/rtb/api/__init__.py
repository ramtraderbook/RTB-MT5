"""Local FastAPI operator API (`rtb.api`), bound to loopback only.

It exposes read projections plus the 11 sanctioned mutation routes and one
read-only compatibility POST defined by `rtb.api.route_policy`; none edits
write-once research evidence or adds a trade/order surface. Ordinary loopback
projections are unauthenticated, while divergence and screening decision POSTs
use scoped bearer-principal authentication.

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
