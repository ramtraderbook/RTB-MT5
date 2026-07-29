# Proposal: Per-Campaign Tick-Data Pinning

## Intent

Close the last non-E2E item on the program's deferred list —
`docs/ARCHITECTURE.md` § "Still deferred": **tick data pinned per
campaign** ("a campaign's backtests always replay against the exact tick
dataset it started with, not a moving/latest dataset — still no tooling
built, documented as a forward constraint per the Phase 1 proposal").

A backtest is only reproducible against the price data it actually
replayed. MT5's Strategy Tester replays from the terminal's own on-disk
price caches under `<terminal-data-dir>/bases/` — the per-symbol tick
cache (`Model=4`, real ticks) and the per-symbol M1 history cache (every
other `Model`). Those caches are MUTABLE: the terminal re-downloads,
extends, and REVISES them from the broker whenever it is running. So two
runs of the same campaign, over the same window, with the same EA and
the same `.set` inputs, can legitimately produce different numbers
purely because the underlying dataset moved between them — and today
nothing in this codebase notices.

That is not a hypothetical. Every gate downstream of the first
backtest — OOS, walk-forward, sensitivity, Monte Carlo — treats the
earlier evidence as comparable to the later evidence. A campaign whose
dataset shifted mid-flight is silently comparing measurements taken
against two different worlds, and the write-once evidence rows preserve
that inconsistency permanently.

## Scope

### In Scope

**A tick-dataset snapshot primitive.** A new pure module,
`rtb.tester.tickdata`, that enumerates and content-hashes the price-cache
files a given terminal holds for a given symbol, and renders the result
as a canonical, deterministic JSON document plus one `sha256` over those
exact bytes.

**A write-once per-`(campaign, symbol)` pin.** Migration **020** adds a
`campaign_tick_datasets` table holding that document, guarded by the same
three write-once triggers the codebase already uses for
`campaign_robustness_configs` and `approved_packages`.
`CampaignTickDatasetRepository.put_once()` is idempotent-by-verification,
copied in shape from `CampaignRobustnessConfigRepository.put_once()`: the
first drive of a campaign PINS the dataset; every later drive RE-READS
the terminal, re-hashes, and must match — a divergence raises the typed
`TickDatasetMismatchError` and no mutation is performed.

**An opt-in orchestrator seam.** `run_candidate_pipeline()` gains one
keyword-only, `None`-by-default parameter, `tick_pin_terminal_dir`. When
`None` the driver behaves EXACTLY as it does today (byte-for-byte the
same call sequence, no filesystem access, no new row). When a directory
is declared, the pin is written/verified once per drive, immediately
after the existing robustness-config `put_once()` and before the dispatch
loop.

### Out of Scope

**Making the data itself immutable.** This codebase cannot stop MT5 from
re-downloading a month of ticks, and it cannot make the Strategy Tester
replay from an archived copy — the tester reads the terminal's own
`bases/` tree and takes no path override. What is deliverable is
DETECTION, and detection is what this change ships. The refusal is the
product: a campaign whose dataset moved stops instead of quietly
producing incomparable evidence.

**Turning the pin on by default.** The seam is opt-in for the same
reason the `tracking` seam is (driver decision D2): the driver has no
declared terminal-data-directory source today, and a mandatory
filesystem dependency would change the behaviour of every existing
caller — including the gated real-terminal E2E path, which cannot be
validated from here.

**Date-range scoping of the snapshot.** See design.md § 2.3: the snapshot
covers the symbol's WHOLE cached footprint, not just the months
overlapping the campaign window. Narrowing it would require inferring
coverage from cache filenames, and a filename this codebase fails to
parse would silently drop a file from the fingerprint — the permissive
direction.

## Why now

It is the last piece of System A's stated design that has no code behind
it, and every other reproducibility guarantee in the program
(`approved_packages` freezing, the OOS write-once lock, the robustness
config binding, migration attestation) already assumes the measurements
being frozen are comparable to one another. This is the assumption
underneath all of them, and it was the only one still unattested.

## What this change deliberately does NOT claim

The pin is an **attestation**, not a lock — the same distinction
migration 019's `schema_migrations` ledger draws. It proves that the
bytes the campaign replays against are the bytes it started with, or it
refuses. It does not, and cannot, prevent the terminal from changing
them.
