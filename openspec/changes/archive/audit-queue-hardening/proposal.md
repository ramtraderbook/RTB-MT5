# Proposal: Close Six Findings From the Standing Audit Queue

## Intent

Six independent findings, each reproduced before anything was written,
each closed with a test that discriminates. They are batched into one
change because they are small, independent and low-risk individually;
they are reviewed as one because splitting them into six Judgment Day
cycles would have cost more than it bought.

## The six

**1. The write-containment obligation is now STRUCTURAL, not a list.**
Change `tester-write-containment` enumerated the writes into a terminal
tree by hand and got that enumeration wrong twice inside one change. An
AST gate now derives the obligation from the source: any function that
builds a path from an `ApprovedTarget` and writes to it must pass the
destination through `guard.assert_write_destination_approved`, or carry
a module-qualified exemption with a stated reason. It immediately found
a site the manual list had missed — `compile_ea`, whose protection
against a redirected tree was ordering-dependent, resting on another
check happening to run first.

**2. Walk-forward evidence is regenerated, not merely range-checked.**
The confinement guard asked only whether each window sits inside the
in-sample range. Five copies of one cherry-picked week satisfy that
perfectly. Nothing checked fold count, length, disjointness or coverage,
so forged windows drove `WALK_FORWARD_PASSED` and were persisted
verbatim. Mirrors `sensitivity_gate`'s own FIX 2: regenerate from the
campaign's immutable dates plus the now-trusted config and require exact
equality. The generator IS the definition, so comparing against it
cannot drift from it — which a hand-written "are these disjoint?"
predicate could.

**3. `position_id` survives the live audit path.** The history record
has always carried it; the adapter dropped it, leaving pairing to
attribute closes FIFO. On a HEDGING account — which this broker's is —
that reports a wrong entry ticket, entry price and duration for every
trade whose legs do not close in the order they opened, while
`pairing_ok` stays `True`. Trade duration is a legal gated metric, so an
operator gating on it got a wrong verdict with no BLOCKED signal.

This closes `pairing.py`'s deferral on its own stated terms: it said a
fix "requires a position id in the source data, which the current tester
report does not provide" — true of a backtest report, never true of the
live path. In-memory only, no migration: the `deals` table gains no
column and persisted rows keep the default `None`.

**4. `freeze_and_mint` analyses the bytes it receipts.** The receipt
hash and the statically-analysed text came from two independent reads
with nothing comparing them. This is the ONLY blocking static gate on
the mint path — `verify_static` is advisory and `verify_compile` never
runs the checks — so a source swapped between those reads and restored
yielded a matching receipt, a matching digest, and a mint bound to a
binary built from other bytes. Read once, verify, decode.

**5. The launcher refuses an already-closed campaign.** Nothing checked
it: the campaign row is read including its `state` and never looked at,
and the package referenced `CampaignState` nowhere. The `ACTIVE`
requirement lived only inside each gate, which runs AFTER that step's
dispatch — so a drive against a rejected campaign burned the full
optimization grid and pinned the robustness config before failing.
Scoped deliberately to invocation time; the driver's late detection of
an out-of-band MID-pipeline closure is genuinely un-pre-checkable and is
left exactly as it is.

**6. The registry refuses two entries naming one install.** Only ids
were unique. The dangerous shape is two entries with DIFFERENT modes:
each passes its own mode check in isolation, so no mode check anywhere
can catch the collision, and one physical terminal ends up driven by
System A while System B reads accounts from it — defeating the physical
separation the architecture rests on.

## What Judgment Day caught, and what it says about the suite

A judge found a **CRITICAL**: guarding `log_path` in `compile_ea`
refused EVERY production compile. That file lives in the JOB directory,
derived from `cwd`/`jobs_root` and never from `approved.path`, and the
shipped default jobs root is repo-relative — it can never resolve under
the research prefix. The comment written alongside it claimed "both
unlink targets sit INSIDE the terminal tree"; only `ex5_path` does.

**The full suite stayed green.** Every compile test places its job
directory under the same `tmp_path` it passes as the research prefix, so
the job dir was accidentally in-prefix and the guard never fired on a
production-shaped input. The suite was not testing the guard; it was
testing the guard under a layout production never uses. A regression
test now breaks that coincidence deliberately.

Also corrected in that round: the walk-forward guard leaked a
`rtb.walkforward` error type out of a gate whose callers catch
`CampaignError`; the exemption list matched by BARE function name across
the whole tree, silently excusing any future same-named function; and a
docstring backslash Python read as a carriage return.

## Two fixtures corrected, not two checks weakened

Both were themselves the defect the new checks exist to catch:

- `test_registry.py`'s merge-key document had the second entry INHERIT
  its `path`, naming one install under two ids. It now overrides `path`
  and still inherits and asserts `mode`, so merge-key support remains
  exactly what is under test.
- `test_mcp_launcher.py`'s `_terminal_config` used one fixed default
  path for every entry, so any registry built from two of them named one
  install twice — in one test as `research` AND `audit_readonly`, which
  is precisely the cross-mode collision fix 6 refuses.

## Verification

- 3972 backend tests pass (from 3963), `ruff check .` clean, no
  `SyntaxWarning`.
- 8/8 gated real-terminal E2E green after the merge — which mattered
  more than usual here, since the CRITICAL was on the compile path.
- Each fix carries both halves: the refusal AND the discrimination case
  proving it does not refuse healthy input.

## Deliberately not included

Whether `deals` and `baselines` should be write-once. They carry no
triggers and have never declared themselves so; constraining them is a
new mutability policy about what may be done with existing data, not the
repair of a stated guarantee. That is a maintainer decision, in the same
class as the `zero_centered` ceiling.

Deferred, traced but not exercised: two registry entries with EMPTY
paths would collide, since `normpath("") == "."`.
