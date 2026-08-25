"""Local FastAPI operator API (`rtb.api`), bound to loopback only.

It exposes read projections plus exactly six sanctioned mutations: campaign
creation, next-start campaign binding, candidate drive-job creation, confined
approved-bundle export, failed-drive replacement, and read-only audit execution.
None edits write-once research evidence or adds a trade/order surface. It binds to `127.0.0.1` only
and has no authentication (spec `web-api`, requirement "Loopback Binding, No
Authentication").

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
