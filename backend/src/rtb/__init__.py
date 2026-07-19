"""RTB — Research & Trading Backend for RTB-MT5.

Two-system architecture:
- System A (automatic research factory): IDEA -> ... -> APPROVED_FOR_DEMO.
- System B (user-controlled demo/real trading): on-demand audits only.

Safety invariant: no trade/order-mutation tool is ever constructed for a
`research` or `audit_readonly` terminal. This is structural absence (the
code does not exist / is never registered), not a runtime permission flag.

This package is being built incrementally across SDD phases:
- Phase 1 (this slice): scaffolding, toolchain, orientation docs.
- Phase 2: read-only MT5 client (mt5client/).
- Phase 3: terminal registry (registry/).
- Phase 4: permissions/capability model (permissions/).
- Phase 5: MCP server skeleton + account-mode detection (mcp/, mt5client/account.py).
"""

__version__ = "0.1.0"
