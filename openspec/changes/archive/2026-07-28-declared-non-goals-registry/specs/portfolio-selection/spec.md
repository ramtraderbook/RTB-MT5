# Delta for portfolio-selection

## ADDED Requirements

### Requirement: Declared Scope Boundary — Not a Live Portfolio Pipeline

`rtb.portfolio` is an observer library: it computes advisory weights from
stored deals and is driven only from demonstration drivers and tests.
Live and large-N portfolio construction is a settled non-goal and MUST be
recorded in `docs/NON-GOALS.md` with its rationale and reversal
condition. It MUST NOT be pinned by a test asserting that the package
stays unwired.

The recorded rationale MUST be the honest one — `rtb.portfolio` is not
wired into `rtb.orchestrator` — and MUST NOT restate the superseded
premise that no orchestrator exists, which has been false since Phase 9a
(`docs/ROADMAP.md`, "Status correction (`phase-8-round2`)"). A non-goal
resting on a premise known to be stale is not a decision anyone can act
on.

One boundary in this area is NOT a non-goal and is not open to reversal:
computed weights are advisory output only. Trade execution of an
allocation remains forbidden by the safety invariant, independently of
whether live construction is ever built.

#### Scenario: The package is reachable only from drivers and tests

- GIVEN the `rtb.portfolio` package
- WHEN its importers under `backend/src/` are enumerated
- THEN nothing outside `rtb.portfolio` itself imports it
- AND its only callers are the demonstration driver and unit tests under `backend/tests/`

#### Scenario: Advisory weights carry no execution path

- GIVEN a computed `PortfolioAllocation`
- WHEN the allocation is produced
- THEN it is returned as advisory output only
- AND no code path places, modifies, or closes any order from it, per the safety invariant
