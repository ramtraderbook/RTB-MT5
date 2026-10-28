# Gold Mine revision 1 — reusable EA source

`strategy.mq5` here is the authored, reusable MQL5 EA for approved **Gold Mine
revision 1** (library name Gold Mine), mission
`20261021-xauusd-h1-gold-mine-001`. It is a NEW source written from the
approved interpretation; no BB-ATR logic is copied from any earlier strategy.
`strategy-design.json` is the typed design declaration whose content is
byte-identical (as canonical JSON) to `strategy_design` in the mission's
`bundle.template.json`.

## Quick path

1. The compact preparer copies this source into the bound generation
   workspace as `<strategy_id>.mq5`, i.e. **`20261021-xauusd-h1-gold-mine-001.mq5`**
   — the authored input filename (`strategy.mq5`) is independent of the native
   write name.
2. GM-3 materializes the mission bundle; the pinned source SHA-256 is
   `6a08cc10112a51db488d2dfc742678c21041e2074a45ed924c51a1c61371a0fe`
   (recorded in `bundle.template.json`, `profile-preparation.template.json`
   and `native-authorization.json`).
3. Native compile, smoke, semantic verification and minting happen in the
   sanctioned workspace through the unattended runner — never from this
   directory. Native MT5 compilation is a later stage and is NOT claimed here.

## The declared contract

| Topic | Decision |
|---|---|
| Symbol | runtime chart symbol; no asset name anywhere in source |
| Timeframe | chart/tester timeframe, `PERIOD_CURRENT` semantics bound through `Context_Init`; the kernel input contract reserves the native input namespace (`INPUT_EXTRA` is a FAIL in `rtb.flow.staticcheck`), so the timeframe is configured through the chart binding, never a source constant or added input |
| Run identity | THIS run is XAUUSD H1, IS 2022-01-01..2024-12-31, OOS 2025, declared only in run configuration |
| Signal | BB(20, 2.0, close) + Stochastic(5, 3, 3, SMA, Low/High); once per bar on the first tick of a new bar, closed shift-1 vs shift-2 only |
| Long | bullish candle, low ≤ shift-1 lower band, %K and %D < 20, both rising |
| Short | bearish candle, high ≥ shift-1 upper band, %K and %D > 80, both falling |
| Entry | market execution at executable Ask/Bid through checked kernel `Trade_OpenLong`/`Trade_OpenShort` consumed directly in `OnTick` |
| Stop | one tick size beyond signal candle low/high, outward onto the observed tick grid; representability only, refused if not expressible — the old BB-ATR 3..20 band is deliberately absent |
| Target | shift-1 middle band passed EXACTLY as measured and must already land on the observed tick grid (representation tolerance only, never a half-tick admission); an off-grid target refuses the entry (`target_grid_ok=0`, reason `target_not_representable`) — it is never rounded, snapped or moved |
| Sizing | kernel `Risk_LotForCashRisk` at USD 50 projected price-stop risk this run, floored to the RUNTIME BROKER's own `SYMBOL_VOLUME_MIN/MAX/STEP` (design lot clamps disabled in source, 0.0 per the kernel contract), refuse (never clamp up) below the broker minimum; `risk.min_lot 0.01 / max_lot 100.0` in the design are THIS XAUUSD typed-run profile-bound declarations that GM-3 revalidates fresh against the captured profile |
| Exposure | at most one own position, no own pending exposure; no trailing, early exit, stop loosening, OCO or retry |
| Exit | broker stop/target only; no code-driven exit and no close wrapper ever called; the optional exit key is never emitted and no claim about broker release is asserted or inferred |
| Warmup | mechanical 31 bars (20+5+3+3 declared lookbacks) plus 2, no data-dependent choice, no holdout leak |
| Sensitivity | `bb_period` declared 19..21 so the test-only 19/21 dispatches run; approved base 20 stays the default and is never changed |

## Verification boundaries

Deterministic evidence (all observed, persisted in
`backend/var/missions/20261021-xauusd-h1-gold-mine-001/preparation-checks/gm2-authoring-validation.json`):
the REAL `rtb.flow.staticcheck.run_static_checks()` passes with zero FAIL
findings on this source; the REAL
`rtb.flow.validator.validate_strategy_design_for_registration()` accepts the
design; post-authored refusal controls confirm the same APIs refuse a
zero-risk design, a CTrade bypass, and a discarded closed-bar gate (these are
NOT pre-implementation RED evidence); post-authored correction controls cover
the three verified defects: an off-grid middle target (2010.005 vs exact
2010.00 at tick 0.01) is refused in both directions while the exact target
passes geometry, the broker-derived sizing contract accepts a broker-valid
0.005 lot with clamps disabled while preserving the below-budget refusal, and
no reserved exit claim is emitted anywhere; the final typed fingerprint equals
the GM-1 rough fingerprint `666e15ae…` and coverage-only read-only queries
(`mode=ro`, `query_only`) across the principal database and both October
isolated databases returned `prior_trial_count=0`, `measured_count=0`.

These Python checks do NOT compile or execute MQL5: they cannot prove native
compilation, runtime behaviour, broker compatibility or any economic
performance. Native verification remains the later, separately authorized
stage.
