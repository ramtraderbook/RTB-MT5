# Delta for Research Orchestrator Driver

## ADDED Requirements

### Requirement: The Driver Pins a Campaign's Tick Dataset When a Terminal Directory Is Declared

`run_candidate_pipeline()` MUST accept an optional, keyword-only
`tick_pin_terminal_dir` parameter defaulting to `None`.

When it is `None`, the driver MUST behave exactly as it does without this
feature: no filesystem access for pinning, no snapshot taken, and no
`campaign_tick_datasets` row written or read.

When a directory is declared, the driver MUST take a snapshot of that
directory's price caches for the candidate's own symbol — the same symbol
its backtests are bound to — and MUST pin it write-once for the campaign
via `CampaignTickDatasetRepository.put_once()`, once per drive, after the
existing robustness-config binding and before the dispatch loop.

A snapshot refusal or a pin mismatch MUST propagate and MUST stop the
drive before any candidate state is advanced.

#### Scenario: Omitting the parameter changes nothing

- GIVEN a driver call that does not declare a terminal directory
- WHEN the pipeline runs
- THEN no tick-dataset row exists for the campaign
- AND the drive proceeds exactly as before

#### Scenario: The first drive pins, a later identical drive verifies

- GIVEN a driver call declaring a terminal directory
- WHEN the campaign is driven twice against an unchanged dataset
- THEN exactly one tick-dataset row exists for that campaign and symbol

#### Scenario: A drive against a moved dataset stops before advancing state

- GIVEN a campaign already pinned to a dataset
- WHEN a later drive observes different cache contents
- THEN `TickDatasetMismatchError` propagates out of the driver
- AND the candidate's persisted state is unchanged
