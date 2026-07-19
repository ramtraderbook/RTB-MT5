# mt5-readonly-client Specification

## Purpose

Provide read-only access to an MT5 terminal (connection, account, history/deals, market/symbols, positions/orders) plus an MCP server skeleton exposing only read tools. Adapted from ariadng/metatrader-mcp-server, stripped of write/trade behavior.

## Requirements

### Requirement: Read-Only Client Surface

The client MUST expose only read operations: connect/status, account info, history/deals query, market/symbols listing, and open positions/orders listing.

#### Scenario: Read account and history

- GIVEN a connected MT5 terminal
- WHEN the client requests account info and deal history for a date range
- THEN both calls return data without any write side effect

#### Scenario: Read market symbols and open positions

- GIVEN a connected MT5 terminal
- WHEN the client lists symbols and open positions/orders
- THEN both return current read-only snapshots

### Requirement: No Write/Trade Methods Exist

The client module MUST NOT define, import, or expose any method that places, modifies, or closes an order/position.

#### Scenario: Trade method absent

- GIVEN the client class/module
- WHEN inspected for methods matching order placement, modification, or closing
- THEN no such method exists (not merely disabled)

### Requirement: MCP Server Skeleton Exposes Only Read Tools

The MCP server skeleton MUST register only tools backed by read operations.

#### Scenario: Tool registry contains only read tools

- GIVEN the MCP server skeleton is started
- WHEN its tool registry is enumerated
- THEN every registered tool maps to a read-only client method
