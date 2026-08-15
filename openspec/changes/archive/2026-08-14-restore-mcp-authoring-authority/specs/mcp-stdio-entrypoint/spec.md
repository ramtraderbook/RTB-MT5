# Delta for MCP Stdio Entrypoint

## MODIFIED Requirements

### Requirement: Registered Tools Exactly Match the Terminal's Derived Toolset

The launcher MUST construct `RtbMcpServer` from the registered `TerminalConfig` without ad-hoc additions or filtering. Capability-derived factories MUST register the request lifecycle only within the research authoring surface. The launcher MUST NOT change `Capability` or `MODE_CAPABILITIES`, and audit mode MUST structurally lack every request and authoring tool.

(Previously: the research generation surface did not include request lifecycle tools.)

#### Scenario: audit_readonly terminal serves only reads

- GIVEN an `audit_readonly` terminal
- WHEN its MCP server is constructed
- THEN only `read_account`, `read_history`, and `read_market` exist
- AND request, authoring, verify, mint, and trade tools are not registered

#### Scenario: research terminal serves request and generation tools

- GIVEN a `research` terminal with required contexts
- WHEN its MCP server is constructed
- THEN request lifecycle, existing authoring, verification, and mint tools are reachable
- AND declaration-only analysis tools remain inert

#### Scenario: Mode permissions remain unchanged

- GIVEN either launcher mode is used
- WHEN `Capability` and `MODE_CAPABILITIES` are inspected
- THEN they are unchanged and the no-trade boundary remains structural
