# Proposal: Declared Non-Goals Registry

## Intent

Five omissions keep resurfacing in audit rounds as if they were newly
discovered defects: no pagination on the web API's list endpoints, no
IPv6 `[::1]` entry in the `Host` allow-list, no terminal-id attribution
in 5xx log lines, no idempotency on MLflow re-log, and no live/large-N
portfolio construction. All five were decided deliberately. All five are
already written down.

That is precisely the problem worth fixing: **being written down did not
stop them from resurfacing.** They live as four separate prose blocks
inside `docs/ROADMAP.md` — a 900-line chronological status log — at lines
490, 548, and 614, phrased as "Still deferred (intentional / minor)" and
"Deferred (non-goals)". A reviewer reading the requirement registry
(`openspec/specs/`) or the source sees the behavior and finds no
statement of intent, because three of the five appear nowhere in the
registry at all.

This change makes the declarations findable and checkable, and does
nothing else. No runtime code changes.

## Verification performed before writing anything

Each of the five was checked against the source, not against the prose
that claims it. A non-goal is an assertion about the system; an unchecked
one is just a rumour that has been formatted.

| # | Claim | Verified against | Result |
|---|---|---|---|
| 1 | List endpoints unpaginated | `routes/campaigns.py`, `routes/packages.py` — no `limit`/`offset`/`page` on any handler | TRUE |
| 2 | No IPv6 in allow-list | `api/app.py` `allowed_hosts=["127.0.0.1", "localhost"]`; bind `_LOOPBACK_HOST = "127.0.0.1"` | TRUE |
| 3 | No terminal-id in 5xx logs | `api/app.py` `_json_error_handler()` logs method/path/status/type/detail only; `terminal_id` arrives in the POST body, so the path cannot carry it either | TRUE |
| 4 | No re-log dedup | `tracking/logger.py` issues `client.create_run(...)` unconditionally; no `search_runs`/`get_run` anywhere in the module | TRUE |
| 5 | Portfolio not live | nothing under `backend/src/` imports `rtb.portfolio` except itself | TRUE |

Also verified: **none of the five is pinned by a test today.** That is
the correct state and the change preserves it (see Decision 2).

## Decisions

### Decision 1 — one canonical register, `docs/NON-GOALS.md`

A single file, one entry per non-goal, each stating: what is not built,
where the current behavior actually lives (so the claim is checkable),
why the omission was chosen, and **the condition that would reverse it**.
The reversal condition is the load-bearing field — it is what makes a
re-raised finding either informative ("this condition now holds") or
redundant ("this is the file, restated").

The `docs/ROADMAP.md` blocks are kept, not deleted: they are dated status
entries and rewriting history is not this change's business. Each gains a
pointer to the register.

### Decision 2 — declare in the spec registry; do NOT pin with tests

Three of the five are silent in `openspec/specs/`. This change adds one
requirement per affected capability (`web-api`, `experiment-tracking`,
`portfolio-selection`) so a reviewer reading the contract finds the
intent next to the behavior. `storage-list-queries` already declares the
pagination boundary at the repository layer and needs no delta.

No test is added, and the specs say so explicitly. A test asserting
"pagination does not exist" would convert a *not yet* into a *never* and
would have to be deleted by the very change that implements it. This is
the opposite of the safety invariant, which IS structurally enforced and
source-scanned — the distinction is stated in the register so the two are
never modelled on each other.

### Decision 3 — entry 5's rationale is corrected, not repeated

`docs/ROADMAP.md` already carries a status correction: the original
justification for deferring live portfolio construction ("no orchestrator
exists") has been false since Phase 9a. The register states the honest
reason — `rtb.portfolio` is not wired into the orchestrator — and records
the superseded one. Carrying a live decision on a premise known to be
stale is how a non-goal turns back into a surprise.

## Review correction round

The first review pass (`review-reliability`, lineage
`review-e1f7c0369b0c8ec8`) returned two WARNINGs, both against this
change's own prose rather than the code — and both were the exact defect
this register exists to stop. Each was re-verified against the source
before being accepted:

1. **Entry 2 overstated the IPv6 coupling.** It claimed that without an
   allow-list entry "every IPv6 request is rejected by the middleware".
   `TrustedHostMiddleware` matches the `Host` header only; the
   connection's address family is never an input. A client reaching an
   IPv6-bound server by name sends `Host: localhost` and passes. Only a
   literal-addressed request (`Host: [::1]:8000`) is rejected. Corrected
   to state the narrower, true consequence.

2. **Entry 3 overstated the absence of terminal attribution.** It claimed
   the 5xx record "identifies the request, not the terminal behind it".
   The logged detail is `str(exc)` and `public_detail` genericizes only
   the HTTP body, so a `TerminalNotInstalledError` 503 logs a message
   embedding `path=...`, which `config/terminals.yaml` maps one-to-one to
   a terminal id. Corrected: the boundary is the absence of *uniform,
   structured* attribution, not of every trace.

The corrected tree was re-reviewed from a fresh `review/start`, since
editing after the first receipt changes the target identity.

**Round 2 found that fix 1 was itself still wrong**, in the sharper way
this repository keeps producing: the correction told a future engineer to
do something that would not work. It said an IPv6 bind must be
accompanied by "the matching entry" in the allow-list. It cannot be.
Starlette's `TrustedHostMiddleware` extracts the host as
`headers.get("host", "").split(":")[0]`, so `Host: [::1]:8000` reduces to
`[` — verified empirically — and no `[::1]` pattern can ever match it. An
`[::1]` entry would be configuration that does nothing.

This makes the non-goal **stronger**, not weaker, and entry 2 now says
so: the absence of the entry is not a missing safeguard, and the real
work behind the boundary is host parsing that understands bracketed
literals, not a list entry.

Corrections stopped there by the round cap. Round 3 returned two residual
WARNINGs about absolute phrasing, both carried as follow-ups into the
archive commit rather than fixed under an expired budget: entry 2's
"rejected with 400 whatever the list contains" (false if the list
contains `*`, which sets `allow_any` and skips host checking entirely)
and this delta's unqualified "literal-addressed requests are rejected"
(an IPv4 literal extracts cleanly and passes). **Both are now closed** —
see the archive report. All five fixes are prose-only and no claim in the
verification table above changed.

## Scope

**In:** `docs/NON-GOALS.md` (new); pointers in `docs/ROADMAP.md` and
`CLAUDE.md`; three delta specs.

**Out:** any change to runtime behavior; implementing any of the five;
adding tests that pin them; auditing for further non-goals not on the
list given.
