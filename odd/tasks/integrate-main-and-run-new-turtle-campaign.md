# Integrate Main and Run New Turtle Campaign

## Objective

Fast-forward the approved unattended-mission integration into `main`, publish it without altering content, then prepare and execute exactly one new isolated XAUUSD H1 Turtle/Donchian unattended campaign through the published runner.

## Hard boundaries

- Approved commit: `da36658720a13ca120d119f2a8dbc79563506223`.
- No squash, rebase, force-push, additional integration commit, broad staging, hard reset, indiscriminate clean, or stash.
- Preserve every unrelated local modification and untracked operational artifact.
- Never reopen RTBMT5-003/004 or use their state/results as new-campaign evidence.
- Execute only `scripts/run_unattended_mission.py --config <pilot-config>` after preparation.
- Do not modify the published client during execution.
- One new campaign only; stop after any technical failure without automatic recovery or replacement campaign.

## Tasks

- [x] Verify local/remote references, ancestry, dirty-tree preservation, and delivery controls.
- [x] Fast-forward local `main`, push normally, and prove all three main references equal the approved SHA.
- [x] Recover the canonical Turtle design/source, current data coverage, terminal staging contract, and published runner configuration contract.
- [x] Prepare an isolated pilot root, empty database, new identities, finite budgets, windows, binding, workspace, and evidence configuration.
- [x] Capture and validate the professional profile through `rtb.doctor --prepare-professional-profile`; use its actual returned ID.
- [x] Validate the complete mission configuration and report dates, dispatch budgets, polling horizon, and expected duration.
- [x] Execute exactly one unattended campaign through the published runner and supervise it to a native terminal outcome or first technical stop.
- [x] Audit final processes/state/evidence, preserve all artifacts, save the consolidated Engram report, and report its ID.
