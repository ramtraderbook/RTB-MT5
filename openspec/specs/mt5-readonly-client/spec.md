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

### Requirement: Cold-Start Connect Uses Portable Mode And An Extended IPC Timeout

`connect()` MUST pass `portable=True` to the underlying MT5 initialization call and MUST use an IPC timeout longer than the library default when establishing a cold-start connection (no already-initialized terminal instance in the process). This addresses a confirmed real-terminal failure where the default timeout produced IPC error `-10005` on cold start.

#### Scenario: cold-start connect passes portable=True and an extended timeout

- GIVEN no prior MT5 initialization exists in the process (cold start)
- WHEN `connect()` is called against a research terminal
- THEN the underlying initialize call receives `portable=True` and an IPC timeout value greater than the library default

#### Scenario: cold-start connect against a slow-to-respond terminal still succeeds within the extended timeout

- GIVEN a fake/mocked initialize call that only succeeds after a delay shorter than the extended timeout but longer than the library default timeout
- WHEN `connect()` is called
- THEN the connection succeeds, since the extended timeout accommodates the delay that would otherwise produce a `-10005` IPC timeout

### Requirement: DealRecord Carries Additive Read-Only Provenance Fields

`DealRecord` MUST additionally expose `entry`, `commission`, `swap`, `fee`,
and `position_id` — fields already present in the raw `history_deals_get()`
payload but previously dropped by `get_deals()`'s mapping. No new MT5 API
call is introduced; existing `DealRecord` fields and callers are unaffected.

#### Scenario: get_deals() returns the widened fields
- GIVEN a connected MT5 terminal with closed-deal history in a date range
- WHEN `get_deals()` is called
- THEN each returned `DealRecord` includes `entry`, `commission`, `swap`, `fee`, and `position_id` alongside its existing fields, sourced from the same `history_deals_get()` call already made

#### Scenario: No new API call is introduced
- GIVEN the widened `get_deals()` implementation
- WHEN inspected
- THEN it still issues exactly one `history_deals_get()` call per invocation, mapping additional fields from the same raw response

#### Scenario: Existing callers are unaffected
- GIVEN a caller that only reads the pre-existing `DealRecord` fields
- WHEN `get_deals()` returns widened records
- THEN the caller's existing field access continues to work unchanged
