"""Read-only MT5 client (PR2, Phase 2 of `phase-1-foundation`).

Submodules: `connection` (DI-injected `MT5Connection`, fail-closed
`connect()`), `account` (account info read), `history` (deals/orders
history read), `market` (symbols/rates/ticks/positions/orders read),
`types` (shared read-only dataclasses).

This package MUST NEVER define, import, or expose any method that
places, modifies, or closes an order/position (see spec
`mt5-readonly-client`, requirement "No Write/Trade Methods Exist"). The
terminal registry (PR3), permissions model (PR4), and MCP server (PR5)
are out of scope here.
"""
