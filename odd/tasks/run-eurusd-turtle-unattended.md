# Run EURUSD Turtle Unattended

## Objective

Prepare and execute exactly one fresh isolated unattended EURUSD H1 Turtle/Donchian campaign through the published mission runner, reusing the approved XAUUSD pilot 006 logic with a USD 50 planned price-loss budget per trade.

## Authorized windows and decisions

- In-sample: `[2020-02-06T00:00:00Z, 2026-01-01T00:00:00Z)`.
- Final OOS holdout: `[2026-01-01T00:00:00Z, 2026-09-01T00:00:00Z)`.
- Exact logic: long-only HH20 breakout above SMA200; LL20 exit; simple-mean ATR20; fixed initial stop at `Close[1] - 2*ATR20`; no pyramiding, averaging, short entries, take profit, trailing, or stop widening.
- Planned price-loss budget: USD 50 per trade. Gaps and slippage can exceed it.
- Prior measured EURUSD Donchian-family rerun and OOS spend are explicitly authorized.
- Mode: unattended/AUTOMATIC, `funnel-v1`, `real-ticks-only`, professional OOS promotion, no screening checkpoint.

## Hard boundaries

- Preserve every existing campaign, pilot, database, report, and evidence artifact.
- Create one new isolated campaign only after the database-empty, coverage, profile, identity, budget, and configuration gates pass.
- Never mutate global `config/active-research.json`; use only confined pilot-local paths.
- No live trading, real-account authority, export, demo deployment, publication, unrelated process control, commit, or push.
- Stop and preserve evidence on the first blocking technical failure. Do not recover, retry, replace the campaign, weaken criteria, or change strategy logic without a new explicit operator decision.
- An operations session does not edit program source. Any discovered program defect is reported as a separate corrective task.

## Blocking outcomes

1. The first profile-capture command exited 1 before opening the database or launching MT5 because `doctor.__main__` passed `screening_opt_in` twice. The general defect was corrected, independently verified, committed as `4687d479`, and pushed to `origin/fix/doctor-screening-option`.
2. The post-fix command used `--capture-professional`, which successfully captured profile 1 **and created campaign row 1**. That command is the interactive campaign-creation path, not the unattended profile-only preparation path. The published unattended runner requires an empty database so its authorization step remains the sole campaign writer. This pilot database is therefore incompatible with the runner and must remain preserved; recovery requires a fresh isolated pilot/database and the profile-only Doctor route. No mission, candidate, job, Model1, Model4, or OOS execution occurred.

## Replacement authorization

The operator explicitly authorized preserving pilot `001` unchanged and creating one fresh isolated replacement pilot `002` using profile-only Doctor preparation before unattended authorization.

## Tasks

- [x] Recover and adapt the approved strategy/source and prepare one isolated EURUSD campaign declaration set.
- [x] Validate the empty database, paths, identities, exact native budget, frozen unattended authority, and prior-family artifact.
- [x] Capture and read back a fresh EURUSD professional Model4 profile for the exact train/OOS windows in replacement pilot `002` using profile-only preparation.
- [x] Correct and independently verify the general Doctor CLI duplicate-`screening_opt_in` defect in a separate code-change task before any new operational attempt.
- [x] Prepare and validate replacement pilot `002` with a fresh empty database and profile-only capture.
- [x] Independently verify the final prepared mission and publish the effective pre-launch facts.
- [x] Execute the published unattended runner exactly once and preserve its terminal stop: semantic verification `REFUTED`, process exit 1.
- [x] Audit measurements, Model1/Model4/OOS dispatch, budget/time use, process cleanup, binding isolation, database integrity, and final outcome.

## Final operational outcome

Pilot `002` stopped at semantic verification. Smoke passed with 392 trades, but one of 393 records matching the long-entry acceptance example emitted no long signal. The current telemetry does not expose which downstream prerequisite refused that bar, so the broad acceptance claim cannot be proven. No candidate, pipeline drive, Model4, or OOS dispatch occurred. Budget use was 2/16 Model1 and zero everywhere else. The database is healthy and no owned processes remain. Preserve pilot `002`; any correction requires richer branch telemetry/narrower acceptance evidence and a separately authorized successor pilot.
