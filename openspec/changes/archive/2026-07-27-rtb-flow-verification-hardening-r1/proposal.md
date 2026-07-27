# Proposal: RTB-Flow verification-pipeline hardening (cross-agent Judgment Day round 1)

## Intent

Close the 14 defects a six-way cross-agent Judgment Day audit confirmed against
the RTB-Flow verification pipeline (slices 1-3) at `main@b0cafefc`. Every defect
in scope was reproduced with an executable probe or a direct code proof before
being accepted; eight further claims from the same audits were refuted and are
explicitly out of scope (see "Refuted" below) so no effort is spent on them.

## Why now

Two prior hardening rounds closed the verification-pipeline bypasses and the
schema/minting integrity gaps. This round is the first to cross INDEPENDENT
auditors rather than two blind judges of the same model, and that is what
surfaced the remaining set: three static-check evasions that no single-model
round had found, plus a contract violation in the condition-tolerance ceiling.

Two failure classes are represented, and they are different in kind:

- **Group A — a bad strategy passes the gate.** The static validator accepts
  source it is contracted to reject. This is a safety-surface defect.
- **Group B — the pipeline reports as verified what it never observed.** The
  mint gate accepts `VERIFIED`, so a dishonest verdict mints a candidate. This
  is an evidence-integrity defect.

Neither class breaches the project's core safety invariant (no trade-mutation
capability exists to be granted), and nothing here changes that invariant.

## Scope

14 findings across four groups:

| Group | Findings | Nature |
|---|---|---|
| A — static-check evasions | A1, A2, A3, A4, A5, A6 | bad source passes |
| B — verdict honesty | B1, B2, B3, B4, B5 | unobserved reported as verified |
| C — diagnostic parser | C1 | malformed input silently coerced |
| D — artifact integrity | D1, D2, D3 | filesystem / determinism |

Five of these (A1, A2, B1, B2, B3) carry a contract decision and are designed in
`design.md` before implementation. The remaining nine are surgical and localized.

## Out of scope — refuted claims

Recorded so a later round does not re-litigate them:

- `PositionSelectBySymbol` / `PositionSelectByMagic` do not exist in MQL5. The
  real symbol-scoped selector, `PositionSelect(symbol)`, is already covered by
  `_POSITION_BYPASS_NAMES` (probe-confirmed).
- `PARAM_UNREFERENCED` does not false-positive on a macro alias: the `#define`
  line itself counts as a textual reference (probe-confirmed).
- The `usage_fn` TOCTOU window in `freeze_and_mint` is already closed by the
  final fail-closed re-hash.
- The `.search()` / `.fullmatch()` asymmetry in `_check_define_alias` is
  behaviourally inert: aliases are `\w+` identifiers, so `\bX\b` search and
  fullmatch coincide.
- `PositionSelectByTicket` being in the deny-list while the kernel uses it is
  not a defect: the static validator never scans kernel source.
- `Trade_*` trusting the caller's `ctx` is the architecture, not a defect.
- Self-declared telemetry via `Signal_Log` is a residual already documented in
  both the code and the design as out of scope; unchanged here.
- MT5 Journal line-wrapping breaking the `end=1` sentinel (C2 in the audit) is
  not reproducible without a real terminal and fails CLOSED. Deferred to the
  gated E2E path, tracked as an open question rather than fixed blind.

## Success criteria

- Every probe in `backend/tests/test_flow_staticcheck_evasion.py` that currently
  evades reports its documented FAIL code.
- The condition-tolerance model makes an explicit tolerance incapable of
  loosening matching beyond the scale-proportional cap, at any magnitude.
- Full suite green (baseline: 2998 passed, 7 deselected).
- A Judgment Day + 4R round over the resulting diff finds no fix-caused defect.
