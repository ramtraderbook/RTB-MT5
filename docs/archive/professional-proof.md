# Professional approval proof

> Relative links in this copy resolve from `docs/`, where the text originally lived.

This document names the vertical proof boundary for a profile-bound candidate. A
test seam may replace an external operating-system or terminal process, but it
must not replace the application composition root, driver, persistence, evidence
verification, API projection, or React consumer that causally produces the claim.

Two proofs are deliberately separate. The controlled same-candidate proof
validates software reachability through the complete persisted transition chain and is **not edge
evidence**. The opt-in Research-01 proof validates real ownership, scoped tick
identity, persistence, and fail-closed behavior; `PASS`, `REJECT`, and
`INCONCLUSIVE` are all honest technical outcomes and no approved package or
profitable strategy is required.

## Vertical feasibility matrix

| Requirement | Production producer | Persistence | Independent verifier | Test or observation | Boundary classification |
|---|---|---|---|---|---|
| MCP/TUI authoring | `rtb.mcp.__main__._bootstrap()` and `RtbMcpServer.dispatch()` | strategy design, generation attempt, seed, code authority, successful selection, candidate | generation repository rehashes source/plan/EX5 and selected attempt | production-path integration dispatches the registered MCP tools and carries the returned candidate id forward | Production composition; the TUI is represented by protocol calls because it is an external client, not application code. |
| Standard driver | `rtb.orchestrator.__main__._drive()` and `run_candidate_pipeline()` | candidate transitions and gate rows | state-machine triggers, gate repositories, and freeze authority | one candidate traverses the real state loop and every gate | Production composition; only explicit external-process adapters may be injected. |
| Professional bootstrap | `rtb.doctor.professional_capture.capture_professional_campaign()` | immutable v2 profile, true-WFO campaign config, campaign/profile binding | shared professional acceptance verifier rereads terminal/build/model/symbol/period/exact windows and nonzero coverage | controlled test injects only the MT5 observation seam; opt-in real-terminal coverage remains gated | Production composition; default tests do not claim real MT5 execution. |
| Pinned MT5 | `OwnedMt5ProfessionalBoundary`, approved research terminal, and `tick_pin_terminal_dir` | spawn origin, sealed journal/report, dataset and runtime observations | independent observer, receipt validation, owned-artifact composite rehash | gated real-terminal tests plus the deterministic owned-boundary harness | Real gated proof uses MT5; default regression substitutes only the OS/MT5 process boundary and labels it explicitly. |
| Receipts and evidence | professional reservation/claim/commit coordinators | authenticated professional attempts, causal evidence, final-OOS binding, approval summary | HMAC authority, receipt parser, canonical rehash, exact binding checks | substitution, crash, replay, foreign-origin, and zero-spawn tests | Production code and repositories. |
| Database | SQLite migrations and append/write-once repositories | the same candidate row and all referenced evidence rows | constraints, triggers, nesting-aware transactions, typed read boundaries | migration suite, crash injection, and byte-stability checks | Production SQLite; temporary database path is a fixture. |
| Read-only API | `GET /candidates/{candidate_id}/dossier` | none | response models and lineage/digest consistency projection | database bytes and row counts remain unchanged across dossier reads | Production FastAPI route; TestClient is transport-only. |
| React and Playwright | `EvaluationDossier` through the typed API client | none | runtime response guards and browser assertions | controlled proof starts the real API over the same completed SQLite database; Playwright renders that candidate and records GET-only API traffic | Production React and API; the controlled terminal execution remains an explicit boundary fixture and claims no edge. |
| Drift becomes inconclusive | profile, generation, attempt, causal, WFO, OOS, and summary validators | original append-only evidence remains unchanged | canonical identity/digest comparison at each dependent boundary | one-axis drift cases stop before OOS or project `INCONCLUSIVE` with zero redispatch | Production validation; tampering is test-only. |
| Same-candidate gate chain | standard driver state dispatch | compilation, smoke, in-sample, optimization, OOS, walk-forward, sensitivity, Monte Carlo, package freeze | every real gate and the final approved-package binding | the candidate identity minted by MCP is read from its response and asserted at every downstream projection | Production gates; deterministic tester fixtures replace only terminal executions in the default local suite. |

## Evidence authority lifecycle

Personal/local execution uses a persistent 256-bit HMAC authority without
manual setup. The first required professional operation creates it at
`%LOCALAPPDATA%\RTB-MT5\professional-evidence-authority-v1.json`; Windows DPAPI
protects the key for the current user. Creation uses exclusive file ownership,
a complete flushed write, and bounded loser reloads. Existing corrupt,
unreadable, or undecryptable state fails closed and is never silently
regenerated. Optional probes do not create the store.

`RTB_PROFESSIONAL_EVIDENCE_KEY` remains an opt-in advanced authority. Its
canonical lowercase hexadecimal form and minimum 256-bit size are validated
before use. When configured, it is the primary signer. Verification accepts
both that external authority and an existing local authority, preserving local
history after later opt-in. The API passes a configured external authority to
the Python orchestrator job; every direct and Job-Object-owned MT5/tester
boundary removes it while preserving unrelated runtime variables.

The local authority file and `research.db` form one recovery set. DPAPI recovery
normally requires the same Windows user and machine. KeePassXC or another
secret manager is optional for externally managed authority mode only.
Repository files, `.env`, command arguments, and Windows User/Machine
environment scopes remain inappropriate for an external plaintext key.

Current evidence has no key identifier. Therefore loss or replacement of an
authority that signed records makes those records unverifiable. A future
rotation design must version evidence and retain a verification keyring. Until
then, suspected compromise requires quarantining the affected database and
authority; a replacement applies only to newly produced evidence.

## Current proof evidence

- Controlled non-edge: candidate `20260804-cand-whole-path` crossed the complete
  transition chain in one SQLite database; FastAPI revalidated integrity `PASS`, and
  GET-only Playwright read that exact database/candidate.
- Research-01: a frozen frequent technical-control EA (not edge evidence)
  completed the owned profile/pin path and persisted authenticated Model1,
  decisive Model4, WFO Model4, validation, causality, and exactly-once OOS
  receipts for the same candidate. The final result was honestly
  `REJECTED_BY_GATE`/`CANDIDATE_REJECTED`; no package was created and no
  profitability claim is made.

## Gate identity rule

Compilation, smoke, in-sample, optimization, true/legacy walk-forward, sensitivity,
Monte Carlo, final OOS, and package freeze must all reference one numeric candidate row and
its immutable public candidate id. Evidence from another candidate is not a
partial success: it is `INCONCLUSIVE`, and the locked OOS look is not replayed.

## Safety boundary

The API and React dossier are SELECT-only projections. They do not import the
tester launcher, initialize MT5, create attempts, edit evidence, advance the
driver, or host an LLM/provider. Research and audit terminal toolsets still have
no order-mutation capability.
