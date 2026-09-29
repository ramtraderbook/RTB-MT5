# TP normalization upgrade — operator handoff (audited kernel 1.9.0)

The audited MQL5 kernel now declares `RTB_KERNEL_VERSION "1.9.0"`. One trading behavior changed:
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

**Next:** live native stages and campaign driving follow their own documents —
`docs/AUTHOR_INTENT_CONFIRMATION.md` and the operator protocol in `CLAUDE.md`.
