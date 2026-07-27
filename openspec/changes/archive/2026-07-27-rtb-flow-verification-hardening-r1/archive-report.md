# Archive Report — RTB-Flow Verification Hardening R1

- **status:** archived, with a recorded discrepancy
- **change:** `rtb-flow-verification-hardening-r1`
- **archived:** 2026-07-27
- **method:** RETROACTIVE — moved by hand, not through the `sdd-archive` phase agent.

## Why this was archived by hand

The change reached `main` without its SDD cycle being closed. This report
exists so the archive does not silently imply a full `sdd-archive` run
happened.

## Completion evidence

- `tasks.md`: **87 tasks ticked, 2 left open** — see the discrepancy below.
- Implementation is on `main`; the hardening rounds are described in
  `docs/ROADMAP.md`'s RTB-Flow section.

## Delta specs

**None pending.** This change carries no `specs/` folder, so no spec merge
was required or performed by this archival.

## Discrepancies — READ THIS BEFORE TRUSTING THE TICK COUNT

Two checkboxes remain UNTICKED, and they were deliberately left that way
rather than tidied up at archive time:

1. `tasks.md:214` — "Judgment Day + 4R over the resulting diff reports no
   fix-caused defect."
2. `tasks.md:350` — "Judgment Day + 4R over the round-2 diff reports no
   fix-caused defect **(next round, if any)**."

Both are review GATES, not implementation work; every implementation task
is ticked. Item 2 is explicitly conditional on a round that was never run.
Judgment Day rounds 1 and 2 were in fact run against the RTB-Flow
verification pipeline (session records dated 2026-07-25 and 2026-07-26),
but this archival did NOT verify that those runs correspond exactly to the
diffs these two boxes name, so the boxes were not ticked on that basis.

Note also that both boxes ask for "Judgment Day + 4R" together. That
contradicts the current orchestrator rule, under which Judgment Day
REPLACES the 4R lenses for a target and the two must never run on the same
target. These task lines predate that rule; they are left verbatim as the
historical record rather than edited.
