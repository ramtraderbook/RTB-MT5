# XAUUSD-H1-BBATR revision2 preparation

## Confirmed intent and boundary
The user explicitly confirmed revision2 after concrete BUY example1890.396152→1890.40 and no-trade example finalSLdistance>20. This authorizes preparation ONLY: no campaign/database/profile/compile/tester/MCP execution, optimization, OOS, trading or publication. No commits requested. Prior native expiry2026-10-16T00:00:30.135127Z is not renewed and grants nothing to this revision.

R2 retains all R1 rules/parameters, nominalUSD50peroperation plus costs/gaps, two independent positions/nominalUSD100, and the verified empty-cache correction. Normalize entry outwards BUYceil/SELLfloor using actualSYMBOL_TRADE_TICK_SIZE. Compute3.1ATR SL from executableentry and round it outwards BUYfloor/SELLceil; recalculate volume from finalentry–SLdistance. Both original rawSLguard and finalSLdistance must remain3..20 inclusive; reject ratherthanclamp. TP remains configured pips from executableentry and must itself fit thegrid; no newTPdistancepolicy. Friday/expiry/BE/trailing/closed-bar indicators and unknown-state protections unchanged.

## Tasks
- [x] R2a: Prepared separate512-line source(actualdelta45+/8-), coherent declaration(delta32+/7-) and173-line tests. Observed2intendedRED/24pass→28focusedGREEN/64combinedGREEN; Ruff/whitespaceclean. Oldsource/declaration preserved; 9parameters/risk/execution/capabilities andexistingcondition tolerances/scales unchanged. New independent quantized example usesactualratios, notparameter echoes. Nativechecks deferred; commit not requested.
- [x] R2b: Independent64passed/Ruff/scopedwhitespace/rawsourcehash/DTOregistration/dependency-requiredstatic/Decimaloracles passed. BUY1890.40/1881.49/1900.40; SELL1768.52/1777.43/1758.52; finalSL8.91. Grids.001/.01/.05/.1/.25/idempotence/tinyfloatdrift/invalid+overflow/range/incompatibleTP covered. Existingnineparameters/risk/execution/capabilities andstrictacceptance maps preserved. No material contradiction found. These are host/source checks, not nativeMQL evidence. Commit not requested.
- [x] R2c: Exactsource/declaration identities and preparation-only boundary recorded below. No campaign, native compile/tester, broker connection, OOS, trading or publication performed/authorized. Native compile/static-runtime/semantic gate/custody/execution validation remain deferred. Commit not requested.

## New artifacts
Source: config/research-20261015-xauusd-h1-bb-atr-r2/strategy.mq5.
Typed declaration: config/strategy-20261015-xauusd-h1-bb-atr-r2-001.json.
Tests: backend/tests/test_flow_bb_atr_grid_normalization.py.
Logical interpretation XAUUSD-H1-BBATR revision2; new technical strategy_id20261015-xauusd-h1-bb-atr-r2-001, no campaign association created. Revision-specific deterministic intent prefix avoids adopting R1 intent keys. Original13bd and cachefixed d3a728 sources remain frozen.

## Prepared identity and evidence
Logical interpretation: XAUUSD-H1-BBATR revision2. Technicalstrategy_id:20261015-xauusd-h1-bb-atr-r2-001.
SourceSHA256:c6f8b0cb1cb9b97528d3c775d075a3856678cb734db67920c70e49e981d91afe.
DeclarationSHA256:39de1d8a75bfe651845f96371cdc20e6a0981c7d633a859c8d8422cbaf5b0fa3.
Original13bd69496ef8b0f51c46ee0e4143c8b8938e134e8d51ef4de1dd4aaed4fae3c7 andcachefixd3a728d014b8ddc2c02ab2a814fe25378dc37e18ddcc20ca50684d0bfdd75f40 preserved. Newsource512lines(actualmeaningfuldelta45+/8-), declaration32+/7-,173-line tests. Newquantizedacceptanceexample usesactualentry_ratio1.5000947115490992 andsl_ratio3.102367688022284, notparameter echoes; oldgrid-alignedexamples explicitly limit exactratio claim. No acceptance tolerance/scales expanded.

ObservedworkerRED2intendedfail24pass→28focusedGREEN/64combinedGREEN; independent64GREEN/Ruff/rawhash/DTO/static/Decimalchecks. No independentRED replay claimed. Nativecompilation/MT5runtime/tradecount/semanticVERIFIED/performance/librarypublication NOT established. Intentconfirmationgranted preparationONLY; any future execution needs separateexplicitnativeauthority and cannot reuse/renew prior mission authority or expiry.

## Verification policy
No native MQL harness is available/authorized. Python numeric oracles and source contracts are evidence for preparation, NOT compilation, actualMT5behavior, profitability, semanticVERIFIED or library publication. Default RDDoff with independent verifier; no globaluntrackedinventory/cleanup or unrelatedbaseline repair. Split meaningfulchangeunits ifscope exceeds boundedsource/declaration/tests; do not code-golf or weaken tests to fit.
