# Declared non-goals

This file preserves detailed rationale for things this codebase **deliberately
does not do**. Each entry was a decision, not an oversight. This file is the
canonical home of conditional exclusions; open deferrals live in the
[project status register](DEFERRED_WORK.md).

## How to read this file

An omission listed here has already been argued and settled. Re-raising
one as a defect is only useful when accompanied by **the condition that
changed** — every entry names its own reversal condition for exactly that
purpose. An entry that is simply re-discovered ("the API has no
pagination") is not new information; it is this file, restated.

The reverse is equally true: **nothing here is protected.** These are
decision records, not invariants, and no test pins them. That is
intentional. A test asserting "pagination does not exist" would convert a
*not yet* into a *never* and would have to be deleted by the very change
that implements it. The safety invariant (`CLAUDE.md`, "The safety
invariant") is the opposite kind of statement — that one *is* structurally
enforced and pinned by a source scan. Do not model this file on it.

Each entry states what is not built, where the current behavior actually
lives (so the claim can be checked rather than believed), why the omission
was chosen, and what would reopen it.

---

## 1. Pagination on the web API's list endpoints

**Not built for campaign, candidate, package, and audit lists.** Those v1
list endpoints return complete result sets. No `limit`, `offset`, `page`, or
cursor parameter exists on them. `GET /operator-jobs` is the exception: it
uses keyset pagination and supports `state` and `candidate` filtering.

**Where the behavior lives.** `backend/src/rtb/api/routes/campaigns.py`
(`list_campaigns`, `list_campaign_candidates`) and
`backend/src/rtb/api/routes/packages.py` (`list_approved_packages`,
`list_audits_for_package`, `list_audit_results`) declare only dependencies
and, where applicable, a path parameter. `backend/src/rtb/api/routes/jobs.py`
(`list_operator_jobs`) owns the paginated and filtered exception.

**Why deliberate.** The API is single-user, loopback-bound, and reads a
small local SQLite database. Pagination would add a protocol surface,
an ordering contract, and a stability guarantee across pages — for a
consumer (`frontend/`) that renders whole lists anyway.

**What would reopen it.** A campaign, candidate, package, or audit list growing
past what one response and one render can carry comfortably — realistically, a
campaign with thousands of candidates — or a second consumer that cannot hold a
full result set.

**Also declared in.** `openspec/specs/storage-list-queries/spec.md`,
scenario "No pagination or filtering required in v1" (repository layer);
`openspec/specs/web-api/spec.md`, requirement "Declared v1 Scope
Boundaries" (HTTP layer).

---

## 2. IPv6 `[::1]` in the API's `Host` allow-list

**Not built.** The `TrustedHostMiddleware` allow-list carries the two
IPv4/name loopback forms and no IPv6 literal.

**Where the behavior lives.** `backend/src/rtb/api/app.py` —
`allowed_hosts=["127.0.0.1", "localhost"]`. The listener itself binds
`backend/src/rtb/api/__main__.py`'s `_LOOPBACK_HOST = "127.0.0.1"`.

**Why deliberate — two reasons, and the second is the decisive one.**
First, the allow-list can only be reached over a connection the server
accepted, and the server never accepts an IPv6 connection. Second, and
independent of the first: `TrustedHostMiddleware` extracts the host as
`headers.get("host", "").split(":")[0]`, which mangles any bracketed IPv6
literal — `[::1]:8000` reduces to `[`. An `[::1]` entry could therefore
never match anything. It would be a line that looks like configuration
and does nothing, which is worse than its absence.

**What would reopen it — and the obvious fix is not the fix.** Binding
`::1`, dual-stack, or any non-`127.0.0.1` address reopens this, because
`Host` handling and the bind address are one decision expressed in two
files. But do not close it by adding `[::1]` to the list. By the
extraction rule above, a literal-addressed request
(`http://[::1]:8000/`) arrives as `Host: [::1]:8000`, is reduced to `[`,
and is rejected with 400. The value compared against the list is `[`, not
`[::1]`, so the entry anyone would naturally add cannot match: admitting
that request needs either an entry that literally equals `[`, or `*`,
which sets `allow_any` and skips host checking altogether. Neither is a
loopback allow-list — one is a typo, the other is the absence of a
check. Meanwhile a client reaching
the same server *by name* sends `Host: localhost` and passes today,
address family being no input at all. So the real work behind this
non-goal is host parsing that understands bracketed literals — replacing
or fronting the middleware — and whoever binds IPv6 owns it, in the same
change.

**Also declared in.** `openspec/specs/web-api/spec.md`, requirements
"Host-Header Restriction to Loopback Names" and "Declared v1 Scope
Boundaries".

---

## 3. Terminal-id attribution in 5xx log lines

**Not built.** A mapped exception is logged server-side as
`method path -> status ExceptionType: detail`. No field of that record
carries the terminal id.

**One qualification, because the absence is not total.** `detail` is
`str(exc)`, and the log always receives the full exception even when the
HTTP response body is genericized — `public_detail` replaces the body,
never the log line. So a `TerminalNotInstalledError` 503 logs its own
message, which embeds `path=...`, and `config/terminals.yaml` maps
terminal id to path one-to-one. That particular record does identify the
terminal, indirectly. What is missing is *uniform, structured*
attribution across every 5xx, not every trace of it.

**Where the behavior lives.** `backend/src/rtb/api/app.py`,
`_json_error_handler()`'s `log(...)` call.

**Why deliberate — and why the gap is narrower than it sounds.** Exactly
one endpoint names a terminal, `POST /audits/run`, and it takes
`terminal_id` in the request **body** (`AuditRunRequest`,
`backend/src/rtb/api/models.py`), never in the path. So the path is
identical for every terminal, and attribution would require the handler
to pass request-scoped context into a generic exception handler. For a
single-operator server with a handful of registered terminals, the
operator already knows which audit they just launched.

**What would reopen it.** Concurrent audits against multiple terminals
from one server, or any unattended/automated caller — at that point the
log is the only record of which terminal failed, and correlating by
timestamp stops being sound.

**Also declared in.** `openspec/specs/web-api/spec.md`, requirements
"Server-Side Logging of Full Exception Detail" and "Declared v1 Scope
Boundaries".

---

## 4. Idempotency / dedup on MLflow re-log

**Not built.** `log_candidate_run()` creates a new MLflow run on every
call. Logging the same candidate twice yields two runs.

**Where the behavior lives.** `backend/src/rtb/tracking/logger.py` —
`client.create_run(...)` is issued unconditionally; the module never
calls `search_runs` or `get_run`.

**Why deliberate — and why the omission is cheap to reverse.** The
tracking store is an observational side channel: it is written to, never
read from, by any gate or engine, and a duplicate run misleads nobody
about a candidate's actual state (the database is the source of truth).
Crucially, the identity a dedup would key on **already exists**: every
run is tagged `rtb.run_hash` with the candidate's deterministic
`rtb.storage.ingest.run_hash()` digest
(`backend/src/rtb/tracking/translate.py`, `run_tags()`). Nothing has to
be invented later — a future dedup is a lookup on a tag that is already
written, not a new identity scheme.

**What would reopen it.** Treating the tracking store as a queryable
record rather than a log — comparing runs, counting them, or driving any
decision from them. Retry-on-failure in the orchestrator's logging path
would also make duplicates routine rather than operator-caused.

**Also declared in.** `openspec/specs/experiment-tracking/spec.md`,
requirements "Deterministic run identity via `run_hash()`" (the tag) and
"Declared Scope Boundary — Re-Log Deduplication" (the omission).

---

## 5. Live / large-N portfolio construction

**Not built.** `rtb.portfolio` is an observer library. It computes
advisory weights from stored deals; it is not wired into any pipeline
and it constructs nothing at scale.

**Where the behavior lives.** Nothing under `backend/src/` imports
`rtb.portfolio` except `rtb.portfolio` itself. Its only callers are the
demonstration driver and unit tests under `backend/tests/`
(`test_portfolio_demo.py`, `backend/tests/portfolio/`).

**Why deliberate.** Two reasons, and the honest one matters. The stated
reason is scope: allocation across a handful of approved packages is a
different problem from allocation across hundreds. The load-bearing
reason is that the package is simply **not wired into the orchestrator** —
so "live" is not a tuning question, it is an integration that has not
been built. (The earlier justification, "no orchestrator exists", has
been false since Phase 9a; see `docs/archive/roadmap-history.md`, "Status correction
(`phase-8-round2`)".)

**What would reopen it.** A decision to have `rtb.orchestrator` consume
allocations. Note the hard boundary that survives any such decision:
weights remain **advisory output only** — trade execution of an
allocation is forbidden by the safety invariant, and that is not a
non-goal in this file's sense. It is not up for reversal.

**Also declared in.** `openspec/specs/portfolio-selection/spec.md`,
requirements "Demonstration driver with real linkage" and "Declared Scope
Boundary — Not a Live Portfolio Pipeline".

---

## 6. An amendable campaign robustness-config pin

**Not built.** A campaign's canonical robustness config
(`campaign_robustness_configs`) is written once and is never amendable
afterwards -- not even while no candidate has yet advanced under it. A
campaign pinned to a config that no candidate can use is recovered by
creating a NEW campaign, and by nothing else.

**One qualification, because WHEN the pin happens changed and the
non-goal did not.** The row used to be written only on the first drive,
by whichever candidate happened to go first, with nobody declaring it and
nobody told it had happened. It can now be DECLARED at campaign creation
instead -- `CampaignRepository.create(robustness_config=...)`, exposed as
`POST /campaigns`. That is the same INSERT at an explicit moment, on the
same table with the same `UNIQUE(campaign_id)` and write-once triggers;
no schema change was involved. A campaign created without one still binds
on first drive, unchanged. What the operator gains is knowing, not
amending: the pin is still write-once and a badly chosen grid still costs
the campaign. This entry is about amendability, and amendability is still
not built.

**Where the behavior lives.**
`backend/src/rtb/storage/campaigns.py` --
`CampaignRobustnessConfigRepository.put_once()` (the write-once row) and
`CampaignRepository.create()`'s optional `robustness_config` argument
(the declared-at-creation path, whose HTTP surface is
`backend/src/rtb/api/routes/campaigns.py`'s `POST /campaigns`);
`backend/src/rtb/orchestrator/driver.py` --
`run_candidate_pipeline()`'s "Residual A closure" comment, which states
why the row exists at all: the robustness gates each bind their own
caller-supplied config against it, so a caller cannot pass an inflated
`per_trade_cost`/`slippage_max` and still pass a gate. The preflight that
keeps an unusable config from BECOMING canonical is
`driver.verify_robustness_config_usable()`.

**Why deliberate.** The wedge this would close is already closed from the
other side. Change `campaign-robustness-config-preflight` refuses a drive
whose `optimization` or `sensitivity` section provably cannot build a grid
for the candidate's own params, BEFORE the pin; change
`orchestrator-sensitivity-reachable-params` then extended the
`sensitivity` half to every point of the optimization grid the gate may
select, closing the channel where a declared perturbation bound only
became unsatisfiable once optimization had moved the base -- so the config
that used to wedge campaigns can no longer become canonical in the first
place. What remains is narrower: the pin is CAMPAIGN-wide while that check is
CANDIDATE-specific, so a campaign whose first driven candidate carries
float params pins a float-step config cleanly, and a later candidate with
int params is refused while the campaign stays unusable. Making the row
amendable would trade a bounded, disclosed inconvenience for a reopened
gate-binding invariant -- the write-once property is exactly what stops a
caller from swapping in a friendlier config between gates.

**What would reopen it.** Evidence that the residual actually bites: a
campaign wedged this way in real operation, rather than in argument. The
narrower fix if it does -- amend only while `put_once`'s row has no
candidate that has advanced past `BACKTESTED` under it -- is a smaller
change than full amendability and should be preferred over it.

**Also declared in.** `backend/src/rtb/orchestrator/errors.py`
(`UnusableRobustnessConfigError`) and
`driver.verify_robustness_config_usable()`, both of which state the same
residual at the point where a reader would need it.


---

## 7. A fourth `SignalDecision` member

**Not built.** `SignalDecision` (the class declaration itself, in
`backend/src/rtb/flow/diagnostics.py` -- named by class, not line number,
so this citation cannot rot as the module grows) remains exactly
three-valued: `none`, `long`, `short`. Change
`rtb-flow-exit-verification` added an exit-verification vocabulary
(`AcceptanceExample.expected_exit`, the optional reserved `exit`
SIGNAL_EVAL key, `ExampleVerdict.EXIT_UNOBSERVED`) entirely alongside this
enum, never inside it -- a bar on which the EA closes a position via
`Trade_CloseAllOwn` still evaluates to `signal=none`, exactly as before
(`openspec/specs/flow-kernel-trade-surface/spec.md`, "Exit Signal
Vocabulary Stays Unchanged (Non-Goal)").

**Where the behavior lives.** `backend/src/rtb/flow/diagnostics.py`'s
`SignalDecision` class declaration itself, and every call site that
matches on it (`rtb.flow.semantics._verdict_for_matches`, which checks
`record.signal is SignalDecision.LONG/.SHORT` and, independently, `record.
exit_reported` -- two separate fields on `SignalEvalRecord`, never one
combined vocabulary).

**Why deliberate.** `signal` answers "did the EA open a new position on
this bar, and in which direction" -- a claim about ENTRY. `exit` answers
an orthogonal question, "did the EA's exit rule actually fire on this
bar" -- a claim about EXIT, and unlike a direction, "exit" is not
naturally three-valued: there is no long-exit/short-exit distinction the
kernel's aggregate telemetry (`own_count`, no per-position identity) could
even express. A single boolean reserved key is the smallest vocabulary
that carries exactly this one claim, without overloading `signal` with a
second, unrelated axis of meaning it was never designed to carry.

**What would reopen it.** A design family that needs an exit claim
distinguishable PER DIRECTION -- e.g. "close only the short leg" on a
hedging surface where both a long and a short position may be open
simultaneously. `exit_reported: bool | None` cannot express that: it is
one channel, not one per direction. Reopening this would mean either a
second reserved key (`exit_long`/`exit_short`) or widening `SignalDecision`
itself -- and the latter is the change this non-goal exists to flag before
someone reaches for it by habit.

**Also declared in.**
`openspec/specs/flow-kernel-trade-surface/spec.md`, requirement "Exit
Signal Vocabulary Stays Unchanged (Non-Goal)".

---

## Maintaining this register

**Adding an entry.** A non-goal belongs here once it has been *decided* —
argued somewhere durable (an SDD proposal, a review verdict, a roadmap
status correction) rather than merely not-done-yet. Undone work with no
decision behind it is a roadmap item, not a non-goal.

**Retiring an entry.** The change that implements a non-goal deletes its
entry here in the same commit, and updates the spec requirement that
declares it. An entry left behind after implementation is worse than no
entry: it asserts an absence that no longer holds.

**Correcting an entry.** If the stated rationale turns out to be false —
as happened to entry 5 — correct the rationale and keep the decision, or
withdraw the decision. Do not leave a live entry resting on a premise
that is known to be stale.

## Further conditional exclusions

These exclusions came from the former status register. Each needs its reopening condition and
separate authorization; none has an implied priority. Source codes refer to the
[historical register](archive/deferred-work-history.md).

| ID | Topic | Reopening condition / qualification | Source |
| --- | --- | --- | --- |
| N8 | Production static hosting/preview-proxy and OpenAPI type codegen | New explicit delivery/client requirement; generic old claims that charts or pagination do not exist are superseded. | S8, Phase 8b |
| N9 | MLflow dependency weight, Model Registry, SQLite tracking backend, automatic campaign instrumentation | New explicit tracking requirement. Tracking integration exists but is opt-in; missing-orchestrator rationale is obsolete. | S8, Phase 8c status correction |
| N10 | Per-asset concentration/turnover constraints and walk-forward portfolio rebalancing | Explicit advisory portfolio scope and evidence of need; no trade execution. | S8, Phase 8d |
| N11 | Every verified example must clear the distinct-bar floor | Data-informed policy decision; the current shared predicate requires any qualifying example. | S8, evidence-floor followup; backend/src/rtb/flow/semantics.py |
| N12 | Real simultaneous-opposing-position hedging proof | Separately authorized genuine evidence; do not infer today's account/trade state from historical notes or authorize orders. | S8, gated-E2E residual |
| N13 | Retroactive SDD artifacts for four shipped fix rounds | Optional bookkeeping request only; roadmap remains historical evidence. | S8, migration-attestation bookkeeping note |
| N14 | New engines/platforms/agents, another state machine/analytics DB, unmeasured multisymbol/parallelism, complex statistics without demonstrated need | A separately authorized, evidence-backed proposal; these are not automatic later stages. | S6; Engram #7882 |

**Not backlog and not relaxed by any register or document:** research order execution, weakening acceptance to obtain approval, OOS replay/gaming, security removal merely as excessive, arbitrary retry reductions or shorter test windows to avoid inconclusive evidence.
