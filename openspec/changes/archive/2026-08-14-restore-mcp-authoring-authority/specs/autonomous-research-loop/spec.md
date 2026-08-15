# Delta for Autonomous Research Loop

## MODIFIED Requirements

### Requirement: Provider-Neutral Research Lifecycle

The external terminal/TUI agent MUST own interpretation and continuation through MCP. RTB-MT5 MUST validate and persist each supplied artifact, run unchanged deterministic generation/evaluation contracts, and MUST NOT select or invoke a provider/model. `AUTOMATIC` means the external agent continues the tool sequence until a durable stop; `STAGED` means it stops after each durable checkpoint.

(Previously: an application service accepted injected interpretation/generation dependencies and sequenced the request.)

#### Scenario: Automatic agent continuation

- GIVEN a valid automatic request and research target
- WHEN the terminal agent follows MCP outcomes
- THEN it continues until terminality, clarification, failure, or inconclusive outcome

#### Scenario: Fresh typed design

- GIVEN the agent supplies a valid design
- WHEN deterministic processing starts
- THEN registration, generation, minting, and dispatch use existing guarded contracts

#### Scenario: Staged agent pause

- GIVEN a staged request
- WHEN one stage commits
- THEN MCP returns the checkpoint and the server starts no next stage itself

#### Scenario: Boundary failure

- GIVEN invalid artifacts, exhausted generation, ambiguity, or an audit target
- WHEN a tool handles it
- THEN progression stops before forbidden effects

### Requirement: Resume Preserves Chosen Mode

The execution mode and completed artifacts MUST be persisted. Every MCP call MUST re-read them, MUST NOT repeat committed effects, and MUST leave continuation to the external agent.

(Previously: application orchestration resumed the next stage.)

#### Scenario: Resume staged request

- GIVEN a staged request with a committed design
- WHEN the agent advances it
- THEN interpretation is not repeated and only the next valid transition may commit
