# TP normalization upgrade — operator handoff (audited kernel 1.9.0)

> **Chronology.** *Earlier note:* the kernel root declares **1.10.0** after a separate,
> source-and-test-only correction of definitive `INVALID_STOPS` rejection handling.
> Existing 1.9.0 workspaces, EX5 files and receipts remain unchanged, and at that
> point the 1.10.0 branch had **not** been native-compiled or revalidated on AUDCAD.
> *Update 2026-09-30:* the exact five-file 1.10.0 copy is now native-**compiled but
> never executed** (EX5 `5662d100…`), and a separate **TEST-ONLY spliced** copy ran
> 5/5 native cases (EX5 `01aabd35…`). That proves native MQL5 control flow — **not**
> a byte-identical production runtime, and **not** AUDCAD semantic success. The
> persisted AUDCAD semantic result remains `REFUTED`. The steps and native probe
> below describe 1.9.0 only and do not qualify 1.10.0 or authorize a new
> campaign/tester run; see the isolated-evidence section below.
>
> *Update 2026-09-30 (integrated closure — current):* a separate authorized route then built and ran ONE
> real Pivot R2 AUDCAD H1 EA on kernel `1.10.0` and published its own qualified version
> `v-f51749e20f9da32842e08ba52e8fc91c` — 4/4 own checks passed (2 compiles `0 errors / 0 warnings`,
> static clean, pre- and post-mint smokes PASS 81 trades, semantic 3/3 `VERIFIED`), visible in the React
> library. That is a **technical** closure only: no economics and no approval, the 10016 cause is still
> unknown, and the integrated-closure section below states the exact limits. The two notes above remain
> prior history.

For this historical upgrade, the audited MQL5 kernel declared `RTB_KERNEL_VERSION "1.9.0"`. One trading behavior changed:
the acceptance bound of `Trade_NormalizeLongTpDown`. Its floor snap adds up to `1e-8` tick *before*
rounding, so a raw target a few ulp below the grid point that same arithmetic selects (measured
AUDCAD `+3.33e-16`, about 3 ulp — not a different price) was snapped onto the correct tick and then
refused. The recorded AUDCAD refusal is the **PRE-ORDER** provisional TP that
`Trade_OpenLongPostFillBracket` derives from `quote.ask`; its input guard returned
`TRADE_BRACKET_REFUSED_INPUT` *before* any `Buy`, so the intended entry was never sent. The same
helper normalizes the post-fill final TP through the same function, but a failure there blocks and
closes with `reason=final_tp_invalid`, never `REFUSED_INPUT`. Acceptance is now the snap's own
travel, `tp <= raw_tp + tick_size * 1e-8`; prices farther below a grid point still round down, and
invalid or non-positive targets still refuse. Only two kernel files change — `TradeManagement.mqh`
(the bound) and `StrategyContext.mqh` (the version macro) — plus version-pinned tests and a probe
fixture.

This publishes no library version and re-qualifies nothing. Existing 1.8.0 EX5 files, compile
receipts, published records and `backend/var/` artifacts are untouched — never refreshed or
re-stamped in place. The diagnostic log's wire format is unchanged; its kernel-version field now
reads `1.9.0`, gated against the workspace's own kernel copy.

## Minimum native path to a 1.9.0 EX5

- [ ] 1. **Ask the prior-attempt memory first.** Run `check_prior_attempts` and read
  `measured_count` — not `prior_trial_count` (it counts designs that never compiled) and not the
  terminal-state counts (they miss an attempt parked past its out-of-sample look). If non-zero,
  report the date, the prior `design_id`, the shared fingerprint ("misma huella estructural", never
  "the same strategy": it ignores parameter values and direction), how it ended and the windows
  swept. Then stop for the operator in `acompañado` mode; in `desatendido`, continue only on the
  answer recorded at campaign creation, otherwise stop.
- [ ] 2. **Bind an eligible research campaign** (`bind_campaign`). Designs are campaign-scoped, and
  every design-keyed tool refuses a design registered under a different campaign.
- [ ] 3. **Pick a fresh, date-first design ID and confirm the interpretation bound to it.** The ID
  is `YYYYMMDD-<symbol>-<period>-<idea>-<nnn>`. The **declared** rev. 1 strategy rules (entry, exit,
  no-trade conditions, evaluation timing, market, timeframe, sizing, risk, acceptance examples) are
  unchanged — but the kernel behavior they run on is **corrected, not behavior-preserving**, so the
  new ID and a fresh rev. 1 confirmation are still required rather than a formality. Before writing
  source, present the compact summary bound to `<new design_id>` at `rev 1` and obtain an explicit
  affirmative naming exactly that pair. Per `docs/AUTHOR_INTENT_CONFIRMATION.md`, approval binds to
  the **displayed identifier plus revision**, so no approval of the previous design transfers to a
  new one; a confirmation naming the old ID does not satisfy this. One preparation-boundary step,
  enforced by no tool.
- [ ] 4. **Register the design** (`register_strategy_design`). It scaffolds the workspace — copies
  the current kernel into `Include/RTB/`, writes `manifest.json` with `kernel_version` and
  `kernel_hashes` — and refuses to re-register an existing ID. Registration is an immutable record,
  not approval, and does not stand in for step 3. A workspace whose kernel copy no longer matches
  the kernel root is **refused rather than refreshed** (re-copying would erase which kernel its
  artifacts were built against), so a 1.9.0 EX5 comes only from a new workspace.
- [ ] 5. **Retrieve the retained authored source and verify its bytes before writing.** It is 15,094
  UTF-8 bytes, SHA-256 `f17300a3351faedc1907f827753b3769ef709c596f72a1869e751c8fd8d847cf`, held in
  the **original checkout's local source store** at
  `backend/var/strategy-library/sources/<sha256>`; the untracked
  `odd/tasks/rtbmt5-001-pivot-r2-verification.md` records its identity, not its contents.
  Neither is present in a clean snapshot. Compute the SHA-256 and byte length of the retrieved
  bytes and refuse to write on
  mismatch; leave the historic design comment those bytes carry untouched.
- [ ] 6. **Write with `write_project_file` using the bare filename** `<strategy_id>.mq5`. A `relpath`
  with a directory component is refused: write resolves under `Experts/` while read resolves under
  the design root, so `Experts/<name>.mq5` would land at `Experts/Experts/...` and report success.
- [ ] 7. **Optionally run `run_static_checks`, then compile** with `compile_project`. Static checks
  do not gate the compile; run them for findings. The authoritative static gate is the
  `freeze_and_mint` re-run.
- [ ] 8. **Verify the new artifacts.** `.rtb-verification/compile-receipt.json` carries exactly five
  keys — `schema_version` (1), `design_id`, `strategy_id`, `source_sha256`, `ex5_sha256` — and no
  kernel version and no kernel hashes. Confirm the identity fields name this design and strategy;
  match `source_sha256` to the workspace's compiled `Experts/<strategy_id>.mq5`, and `ex5_sha256` to
  the EX5 produced. Never assume `source_sha256` equals the retained authored blob: a transformed
  source compiles different bytes, and the receipt records the bytes compiled. Kernel identity lives
  separately, in the workspace's `manifest.json` (`kernel_version`, `kernel_hashes`) and its own
  `Include/RTB/StrategyContext.mqh` (`RTB_KERNEL_VERSION "1.9.0"`). Recompiling in the **same**
  workspace replaces its receipt; no historical workspace is touched.

## What the earlier native run does and does not cover

The kernel and fixture byte set ran once under the native MT5 tester on the research terminal; the
record is in the **original checkout** at
`backend/var/rtbmt5-001-20260928/tp-normalization-fix-probe/run-20260929T160903Z/evidence.json` —
AUDCAD H1, 2021-01-05 → 2021-01-06, `Model=1`, `research_01`, no campaign bound (`campaign = null`,
`out_of_sample = false`), zero problems, 16/16 declared cases matched, `no_trade_tool_called =
true`. The in-repo fixture (`OnInit` calls `Trade_NormalizeLongTpDown` among other read-only calls
— the symbol tick-size lookup, the fixed case list and its `Print` reporting; `OnTick` is empty)
opens no position and calls no trade wrapper: an **arithmetic probe, not a measurement**. That path
is ignored local provenance — a clean snapshot cannot re-verify it, and it is neither a new-strategy
EX5 nor economics evidence. It produced no 1.9.0 candidate or corrected-strategy EX5, mint, library
publication, campaign drive or OOS spend, and neither did this change.

## Gates are separate, and one historical result stands

`compile_project`, `run_static_checks`, `run_smoke`, `run_semantic` and `freeze_and_mint` are
separate gates. A compile receipt proves the on-disk bytes compiled against the hash-verified
workspace kernel copy and binds source and EX5 bytes — nothing about behavior, verdict or
economics. Static checks are advisory source-level findings, not the mint gate; smoke is one
backtest over the launcher's evidence window; semantic evaluation reports the structured examples as
VERIFIED, REFUTED, INCONCLUSIVE or NOT_APPLICABLE, and `freeze_and_mint` re-runs it authoritatively
to write a `GENERATED` candidate row — minting is not approval. No campaign limit, OOS or trading
authority is granted here; OOS spend needs explicit authorization. The historical AUDCAD result
stands as local provenance, not re-verifiable here — the recorded authoring smoke returned
`passed: false` at **27 trades against the bound 30-trade minimum**. Do not lower the floor, move
windows, or read a failing smoke as passed; a corrected kernel does not retroactively qualify the
1.8.0 artifacts.

## Isolated 1.10.0 native evidence (2026-09-30) — read the limits before reusing it

Recorded at `backend/var/rtbmt5-001-20260928/postfill-reject-probe/run-20260930T104055Z/evidence.json`
(ignored local provenance; a clean snapshot cannot re-verify it). `status: CONFIRMED`, no problems,
one compile per workspace and exactly one backtest per scenario, no retry.

| Result | Value |
|---|---|
| Declared root version / canonical kernel hashes | `1.10.0`; `StrategyContext.mqh 340d11f8…`, `TradeManagement.mqh bc7e6d96…`; canonical and historical trees unchanged before/after |
| Exact five-file 1.10.0 copy, native compiled | EX5 `5662d10048e48d8194485ef1c3de9be28c668e8f8832b650900041ca965e2ddc` — **never executed** |
| TEST-ONLY spliced copy, native executed | EX5 `01aabd3597461b0bcda5be1d3c4aef68df080c9590a4bba26a966796449453e1`; 5/5 scenarios `CONFIRMED` |
| Executed kernel splice | the one `trade.Buy` line is replaced by a fixture request site; the real guard/latch/return flow is retained, 0 added order-send tokens, reverse splice reconstructs canonical bytes |
| Case A | Injected 10016 + deal 0, ownership unchanged across the simulated request site, `REQUEST_REJECTED` both calls, **not latched** — 2 simulated sites |
| Cases B / C / D / E | B 10012 timeout latched; C 10016 + nonzero deal latched; D 10011 latched (1 site); E prior latch refuses both calls (0 sites) |
| Run shape | 5 runs, each 0 trades / 0 deals / 0 deal rows; XTIUSD H1 2024-06-03 → 04, Model1, no campaign and no OOS; canonical parsed events agreed between the two attributed journals for each case (A: 9 records; B/C/D: 6 each; E: 4) |
| Timing | ≈73 s from artifact timestamps, not a measured monotonic duration |

**Not proven, and never to be quoted as proven:** a byte-identical production binary; that a real server
returns 10016 for this request; which stop or broker constraint caused the historical rejection; any
economic, campaign, OOS or approval result. Every retcode and result deal in the executed copy is
fixture-declared (`FIXTURE_INJECTED_NEVER_BROKER`). Compile warnings for the canonical 1.10.0 root were
**not captured** here — do not state they are clean until an independent verification records them. The
original cause remains undetermined: the event-time bid and the broker's contemporaneous stop constraints
were never captured, and the 2026-09-26 profile capture is not proof about a 2024 tester event.

**Handoff — the minimum remaining native integrated-EA proof, under NEW authority only:** a fresh, immutable
1.10.0 target workspace, the same retained authored source bytes plus parameters and semantics,
`compile_project` (EX5 plus its own receipt), static checks, then that EA's own native smoke and semantic
verification over the original justified evidence window (disjoint from OOS), reporting the actual result and
request/latch telemetry. This is a bounded technical verification, not a promise that a full semantic window
is fast. The whole development/economic pipeline is not required. No old workspace is rewritten or re-stamped;
passing these checks does not itself authorize an economic drive, mint or publication.

## Integrated 1.10.0 native closure (2026-09-30) — real EA, technical checks only

A separate, explicitly authorized integrated route built and ran ONE real Pivot R2 EA on kernel `1.10.0`,
and that EA's own native checks passed. Evidence:
`backend/var/rtbmt5-001-20260928/integrated-audcad-1-10-20260930/` (ignored local provenance; a clean
snapshot cannot re-verify it). The isolated section's handoff paragraph above described what was still
missing **before** this route and is kept as that prior state, now satisfied.

| Result | Value |
|---|---|
| Identities and version | campaign row 34 `20260930-audcad-h1-pivot-r2-technical-001`, design row 44 `20260930-audcad-h1-pivot-r2-design-001`, candidate row 36 `20260930-audcad-h1-pivot-r2-c001` → `GENERATED`; published `v-f51749e20f9da32842e08ba52e8fc91c`, manifest `0d6c63ef…`, `qualified: true`, kernel `1.10.0`, 4/4 own checks `passed` |
| Bytes | authored source unchanged, 15,094 B `f17300a3…`; instrumented source `ccc78292…`; EX5 `a9702dbb…` (= mint `code_sha256`); own 5-key compile receipt; workspace manifest kernel hashes equal the current kernel root |
| Native checks | 2 compiles `0 errors, 0 warnings` (551 ms, 957 ms); static no findings; pre- and post-mint smokes **PASS 81** trades (floor 30); semantic **3/3 VERIFIED**, 24,891 records, 0 structural violations, evidence floor cleared |
| Window, capital, risk, budget | AUDCAD H1 2021-01-01 → 2024-12-31 (disjoint from OOS from 2025-01-01), deposit 10,000, `fixed_cash_risk` USD 50, planned SL 6 / TP 3R — unchanged; 4/4 Model1 and 2/2 compile, **zero** Model4, final-OOS, optimization, drive admission or retry |
| Frontend | real Chromium catalogue + version-detail reload, HTTP 200, kernel 1.10, 4/4 checks passed; two screenshots in the evidence directory |

**Limits — do not overread this closure.** The 1.9.0-pinned version's reuse preview returned `incompatible`,
so it was not materialized, upgraded or linked (`evaluation_link_id: null`): the exact source travelled
through the ordinary authored-source path. The historical `INVALID_STOPS` (retcode 10016) event recurred once
per Model1 dispatch and its **cause is still unknown** — the event-time bid, broker stop and freeze levels
were never captured, no instrumentation was added, no broker fix is claimed, and `trade_bracket_blocked` was
zero throughout. The 81-trade smokes and the 24,891 semantic records are **verification-window** figures: no
profitability, robustness, Model4, OOS or `APPROVED_FOR_DEMO` claim exists, and no such run was dispatched.
Mission authorization stays un-finalized (`ACTIVE`, effect `DISPATCHED`) — not a completed mission, not a
native approval receipt. RDD stayed off/unmanaged, and no Git stage, commit or push occurred.

> *Chronology addendum 2026-09-30 (mission acknowledgement).* The "not finalized / effect `DISPATCHED`" sentence above was true when written and stays prior history.
> At **14:35 UTC** the existing `AUTHOR_VERIFIED` effect was submitted **once** via `submit_unattended_mission_result` through the production helper:
> document SHA-256 `5e31c6901f3acbfa21116052c8e13660f00fce7900a55d3ed1cdce673b00e226`, mint/result SHA-256
> `b78f8b83261ec03781cf864982d0874d21709b3cb2a6c39bd9102065c7520a66`, effect `9220b3…` `ACKNOWLEDGED`, mission still
> effectively `ACTIVE`, readiness `authoring_verified`, pending and measured `null`. That acknowledges **existing
> authoring evidence only**: **no** terminal mission approval, **no** economic or `APPROVED_FOR_DEMO` verdict,
> **no** next `PIPELINE_ADMITTED` pull, and an unchanged budget (4 Model1 dispatches, 2 compiles, zero other
> stages — no new job, compile, smoke, semantic run, probe or native regeneration). Provenance limit: the
> recorded values are **existing captured MCP response text** with one wrapper and a printed newline stripped —
> not an independent raw canonical capture, and no server cross-verification of the six digests was performed.
> This guide still covers **bounded technical evidence only**, never universal compatibility or profitability.

**Next:** live native stages and campaign driving follow their own documents —
`docs/AUTHOR_INTENT_CONFIRMATION.md` and the operator protocol in `CLAUDE.md`.
