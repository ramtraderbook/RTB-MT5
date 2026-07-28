# Archive Report: Declared Non-Goals Registry

**Date**: 2026-07-28
**Change**: declared-non-goals-registry
**Status**: Archived (terminal state reached)

## Summary

Five omissions kept resurfacing in audit rounds as if newly discovered:
unpaginated list endpoints, no IPv6 `[::1]` in the API `Host` allow-list,
no terminal-id attribution in 5xx log lines, no idempotency on MLflow
re-log, and no live/large-N portfolio construction. All five had already
been decided and already written down — which was the point. They lived
as four prose blocks inside a 900-line chronological `docs/ROADMAP.md`,
and three of the five appeared nowhere in the spec registry, so a
reviewer reading the contract found the behavior with no statement of
intent beside it.

This change created `docs/NON-GOALS.md` (5 entries), declared the three
registry-silent boundaries in their capability specs, and linked the
register from `docs/ROADMAP.md` and `CLAUDE.md`. No runtime code changed.

## Specifications Merged

Counts below were obtained by counting the merged headings, not
estimated.

### `web-api` — 1 requirement / 3 scenarios

`### Requirement: Declared v1 Scope Boundaries` covers all three
API-layer boundaries plus the bind-address/`Host`-handling coupling.
Scenarios: list endpoints return complete result sets; the allow-list
omits the IPv6 literal; a 5xx record identifies the request, not the
terminal.

### `experiment-tracking` — 1 requirement / 1 scenario

`### Requirement: Declared Scope Boundary — Re-Log Deduplication`,
including the clause that keeps the omission cheap to reverse: the
`rtb.run_hash` tag a future dedup would key on is already written on
every run, so no identity scheme has to be invented later.

### `portfolio-selection` — 1 requirement / 2 scenarios

`### Requirement: Declared Scope Boundary — Not a Live Portfolio
Pipeline`, pinning the honest rationale (`rtb.portfolio` is not wired
into the orchestrator) over the superseded one ("no orchestrator
exists", false since Phase 9a), and restating that advisory-only weights
are NOT a non-goal but the safety invariant.

### No delta for `storage-list-queries`

It already declares the pagination boundary at the repository layer
(scenario "No pagination or filtering required in v1"). Verified before
writing, so no duplicate requirement was promoted.

## Verification of promoted claims

Every literal was checked against the source before promotion, across
three review rounds:

- ✓ Five list handlers exist under the named names in
  `routes/campaigns.py` / `routes/packages.py`; no `limit`/`offset`/
  `page`/cursor parameter on any. Cross-checked independently against the
  live OpenAPI schema: 0 query parameters across all 8 routes.
- ✓ `app.py` `allowed_hosts=["127.0.0.1", "localhost"]`, `www_redirect=False`;
  `__main__.py` `_LOOPBACK_HOST = "127.0.0.1"`.
- ✓ `TrustedHostMiddleware` extracts the host as `split(":")[0]`;
  `'[::1]:8000'.split(':')[0] == '['` verified empirically.
- ✓ `_json_error_handler()` logs `str(exc)` for every mapped exception;
  `public_detail` replaces only the HTTP body. `terminal_id` arrives in
  the `POST /audits/run` body, never in the path.
- ✓ `tracking/logger.py` issues `client.create_run(...)` unconditionally;
  no `search_runs`/`get_run` in the module. `translate.run_tags()` always
  writes `rtb.run_hash`.
- ✓ Nothing under `backend/src/` imports `rtb.portfolio` except itself.
- ✓ No test pins any of the five: `TestHostHeaderHardening` would survive
  adding `[::1]`; `test_permissions.py`'s portfolio coverage pins the
  no-trade-surface invariant, not unwiredness.

## Design decision worth carrying forward

Non-goals are **decision records, not invariants, and MUST NOT be pinned
by tests.** A test asserting "pagination does not exist" converts a *not
yet* into a *never* and must be deleted by the very change that
implements it. This is the exact opposite of the safety invariant, which
IS structurally enforced and source-scanned. The register and all three
requirements say so explicitly, so the two are never modelled on each
other.

## Review Gate

- **Lineage**: `review-ac87b418e23cb2a8` (the third; each correction
  changes the target identity, so lineages `review-e1f7c0369b0c8ec8` and
  `review-7839e883cf9ac639` were superseded rather than reopened)
- **Risk tier**: medium — 1 lens, `review-reliability`
- **Status**: approved; `pre-commit` and `pre-push` gates both `allow`
- **Evidence**: 3622 passed / 8 deselected, `ruff check` clean, plus two
  independent verification paths (live OpenAPI schema and middleware
  stack; direct reproduction of the host-extraction rule)

## Correction history — the part worth reading

Every review round found this change's own prose claiming more than the
code delivers. That is the defect the register exists to stop, so the
rounds are recorded rather than smoothed over.

1. **Round 1** — entry 2 claimed that without an allow-list entry "every
   IPv6 request is rejected". `TrustedHostMiddleware` matches the `Host`
   header only; address family is never an input, so a by-name client
   passes. Entry 3 claimed the 5xx record "identifies the request, not
   the terminal"; `TerminalNotInstalledError`'s message embeds `path=`,
   which `config/terminals.yaml` maps one-to-one to a terminal id.
2. **Round 2** — the round-1 fix was itself wrong, in the sharper way:
   it instructed a future engineer to pair an IPv6 bind with "the
   matching entry". It cannot be paired. `[::1]:8000` reduces to `[` and
   no `[::1]` pattern can ever match it. This makes the non-goal
   **stronger**: the missing entry is not a missing safeguard, and the
   real work behind the boundary is host parsing that understands
   bracketed literals.
3. **Round 3** — two residual absolutes. Corrections were capped there
   and both were carried into this archive commit rather than fixed under
   an expired budget. **Both are now closed:** entry 2 no longer says
   "rejected 400 whatever the list contains" (false if the list contains
   `*`, which sets `allow_any` and skips host checking entirely), and the
   `web-api` requirement now names the bracketed IPv6 literal
   specifically, since an IPv4 literal extracts cleanly and passes.

4. **Round 4** (this archive commit) — the round-3 fix to entry 2 was
   *still* an absolute, and still wrong: an allow-list entry literally
   equal to `[` would also admit the request, through the exact-match
   branch, without `allow_any`. Fixed by dropping the absolute framing
   entirely and stating the mechanism instead: the value compared against
   the list is `[`, not `[::1]`, so admitting the request needs either an
   entry equal to `[` or `*` — one a typo, the other the absence of a
   check. This enumeration IS exhaustive, because the wildcard branch
   yields no third case: constructor assertions restrict wildcard
   patterns to `*` or `*.suffix`, and the one-character host `[` cannot
   end with any `.suffix`.

Four rounds, four overclaims, each smaller than the last and each in the
same sentence. The lesson is in the shape, not the content: three of the
four fixes tried to *narrow an absolute*, and each narrower absolute was
refuted by a more degenerate case. The fix that held stopped enumerating
and stated the mechanism. Worth remembering the next time a claim in this
repository needs correcting.

The registry text promoted here is the corrected text, not the reviewed
one — the prose fixes above are the only difference, and every one of
them narrows a claim rather than widening it. Note that the round-4
sentence lives only in `docs/NON-GOALS.md`; it was never part of the
promoted `web-api` requirement, so no permanent registry text ever
carried it.

## Implementation Status

- 12 tasks, all complete
- Commits: `7e0bd75e` (change), `3a0f9922` (merge to main), plus this
  archive commit
- Follow-up carried forward from the register itself: the retirement rule
  — a change that implements any of the five deletes its entry in the
  same commit and updates the requirement that declares it.
