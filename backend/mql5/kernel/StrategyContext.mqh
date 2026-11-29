//+------------------------------------------------------------------+
//|                                            StrategyContext.mqh   |
//|  RTB audited kernel -- change `rtb-flow-generation-front`, Slice |
//|  1. Deliberately kept OUTSIDE `backend/src/rtb/` (the Python     |
//|  structural source-scan in `backend/tests/test_permissions.py`   |
//|  forbids trade-mutation symbols anywhere under `backend/src/rtb`;|
//|  this kernel legitimately touches them, so it lives here instead |
//|  -- design decision "Kernel under backend/mql5/kernel/, not      |
//|  src/rtb").                                                      |
//|                                                                    |
//|  Every generated EA (Slice 2) #includes this file FIRST -- it     |
//|  owns the strategy context struct every other kernel file reads   |
//|  and the fail-closed initializer / closed-bar gate every          |
//|  generated EA calls before evaluating any signal.                 |
//+------------------------------------------------------------------+
// 1.1.0 -- RiskSizing.mqh / TradeManagement.mqh gained explicit
// non-finite (NaN/Inf) guards. Behaviour of the audited kernel changed,
// so the version moves with it: `rtb.flow.diagnostics.parse_diagnostic_
// log()` refuses evidence emitted by a kernel copy whose version does
// not match the one pinned in the workspace, which is exactly how a
// stale copy is prevented from being trusted.
// 1.2.0 -- audit finding G2.2: SignalLogger.mqh's `Signal_Log()` now
// appends a fixed `end=1` sentinel as the LAST segment of every emitted
// payload, and `rtb.flow.diagnostics.parse_diagnostic_log()` requires
// it -- the diagnostic-log WIRE FORMAT changed (a truncated line that
// used to shape-match is now rejected), so the version moves with it
// for the same reason 1.1.0 did.
// 1.3.0 -- audit finding G5.3 (schema/minting hardening round): one
// `Signal_Log()` call could inject MORE THAN ONE diagnostic record --
// `event`/`payload` were caller-supplied free text, so a payload
// embedding a line break plus a second, fully fabricated `RTB|...|...`
// substring made the Python parser's line splitter see two complete
// records where only one call happened. `Signal_Log()` now sanitises
// both arguments (line breaks and the `|` field delimiter are replaced,
// never silently dropped) BEFORE appending the sentinel/formatting the
// line, so one call is now structurally guaranteed to emit at most one
// parseable record -- the diagnostic-log WIRE FORMAT changed again (a
// payload/event containing `|`, `\r`, or `\n` is no longer accepted
// verbatim), so the version moves with it for the same reason 1.1.0/
// 1.2.0 did. `rtb.flow.diagnostics.parse_diagnostic_log()` also gained
// a defense-in-depth check (finding G5.3) rejecting any line whose
// event/payload still carries one of those characters, and a reserved-
// sentinel-key check (finding G5.4, `_parse_payload()`) closing a
// separate, lower-severity hole where a DUPLICATED `end=1` sentinel let
// the first copy slip into `conditions` as a phantom `end` reading. This
// closes the STRUCTURAL forgery vector only: it does not and cannot make
// a candidate's `Signal_Log` payload VALUES truthful -- a candidate that
// calls `Signal_Log` with fabricated numbers is a residual no
// static/kernel-side measure can close, because the candidate is the
// code that runs.
// 1.4.0 -- TradeManagement.mqh gained `Trade_CloseAllOwn()`, the
// kernel's first bulk-close entry point (closes every own position via
// collect-then-close by stable ticket, continuing past an individual
// failure). Its return value is NOT a tally of server-confirmed close
// orders -- it is a post-pass recount of own positions that actually
// disappeared across the call (the pre-call snapshot size minus a
// fresh Ownership_CountOwn() recount taken after the close loop,
// clamped to >= 0). This is a behaviour-surface addition, NOT a
// diagnostic-log wire-format change --
// `rtb.flow.diagnostics.parse_diagnostic_log()` needs no update, so
// unlike 1.1.0/1.2.0/1.3.0 this bump does not move that parser's own
// acceptance logic, only the kernel-copy version pin generated code and
// `_copy_or_verify_kernel()` check against.
// 1.5.0 -- TradeManagement.mqh gained audited post-fill bracket support:
// a long opens with the caller's unchanged tick-valid SL and a conservative
// provisional TP, then finalizes exactly once from positively confirmed fill
// evidence or blocks/escalates after an attempted verified close. This changes
// the kernel behaviour surface, so existing workspace pins remain stale.
// 1.6.0 -- Post-fill bracket position resolution now explicitly selects the
// CTrade ResultDeal history record and reads DEAL_POSITION_ID through the
// checked three-argument getter before matching one checked live
// POSITION_IDENTIFIER. History visibility/getter failures, a non-positive
// identifier, ambiguous/absent matches, and foreign matches block new entries
// without a fallback. Bracket diagnostics now use named payload fields
// (`reason=...`, `deal=...`, `ticket=...`, `retcode=...`) so strict parsing
// never fails on a bare segment. This changes both kernel behaviour and the
// diagnostic payload contract, so existing workspace pins remain stale.
// 1.7.0 -- Post-fill bracket finalization now reads the exact owned position's
// live SL/TP after deriving the actual-fill TP. When that bracket already
// matches the requested SL and rounded final TP within a tiny tick-relative
// tolerance, it records a completed no-modify finalization instead of sending
// a redundant PositionModify that some servers reject as INVALID_STOPS. A
// different bracket still receives exactly one modify and requires a completed
// or no-change server retcode plus verified readback; every other outcome keeps
// the existing block-and-close path. The finalization diagnostic now records
// ticket, modified, and retcode, so workspace copies pinned before this
// behaviour and payload change remain stale.
// 1.8.0 -- Runtime-proven post-fill bracket behavior was correct, but the
// successful multi-field diagnostic payloads used spaces between `key=value`
// segments. The strict parser correctly treats semicolons as the segment
// delimiter, so it stored each successful payload tail under its first key
// (notably `ticket`) and durable actual-fill evidence could not be asserted.
// Provisional, fill, final, and finalized events now emit semicolon-delimited
// fields. This is a diagnostic wire-format correction only: event names and
// trading behavior are unchanged.
// 1.9.0 -- Trade_NormalizeLongTpDown's acceptance bound is now the snap's own
// travel: `tp <= raw_tp + tick_size * 1e-8` instead of the bare `tp <= raw_tp`.
// The floor snap adds up to 1e-8 TICK before rounding, so a raw target that
// binary representation placed a few ulp below the grid point this same
// arithmetic selects (measured AUDCAD: +3.33e-16, ~3 ulp) was snapped onto the
// correct tick and then refused. The recorded AUDCAD refusal is the PRE-ORDER
// provisional TP that Trade_OpenLongPostFillBracket derives from `quote.ask`
// and passes to this function: its input guard returns
// TRADE_BRACKET_REFUSED_INPUT BEFORE any Buy, so the intended entry was never
// sent. The same helper also normalizes the post-fill final TP through this
// function, but a failure there blocks and closes with
// `reason=final_tp_invalid`, never REFUSED_INPUT. This changes trading
// behavior, so existing workspace pins remain stale. The validity guards, the
// tick-grid output and the downward economic contract are unchanged; no flat
// or broader tolerance is introduced.
// 1.10.0 -- Trade_OpenLongPostFillBracket no longer latches EVERY non-DONE
// retcode as an unconfirmed fill. `TRADE_RETCODE_INVALID_STOPS` (10016), which
// the official return-code reference defines as the server refusing the REQUEST,
// is now classified as a definitive request rejection -- and only when it is
// ALSO proven position-free: `trade.ResultDeal() == 0` AND `Ownership_CountOwn`
// unchanged against the count recorded immediately before the request was sent.
// That outcome returns the new APPENDED `TRADE_BRACKET_REQUEST_REJECTED`, emits
// one bounded `trade_bracket_request_rejected` diagnostic (`operation`, `retcode`)
// and does NOT set the permanent block, so a later eligible bar may attempt its
// own entry instead of being refused forever. Every uncertain outcome is
// unchanged and still latches with `reason=fill_unconfirmed` and
// `TRADE_BRACKET_CLOSE_UNCONFIRMED_ESCALATED`: TIMEOUT, ERROR, a zero/local
// failure, PLACED, any other non-DONE retcode, and an INVALID_STOPS whose
// no-deal/unchanged-ownership proof is absent or contradictory. No retry is
// added inside the call, no existing block is ever cleared, and the bracket
// arithmetic, SL/TP selection, sizing and risk path are untouched. This changes
// the kernel behaviour surface (one new enum member plus a diagnostic event), so
// workspace copies pinned before it remain stale.
// 1.11.0 -- Trade_TightenOwnStop adds unique-owned-position monotonic SL
// tightening, preserving TP. Checked ticket/ownership/identifier snapshots,
// tick-grid and stop/freeze guards precede one synchronous modify; only completed
// retcode plus authenticated readback returns true. Uncertain mutation blocks
// entries without retry/close. No missing-SL installation or bulk update; native
// generated-source bypass bans remain intact. Workspace pins become stale.
// 1.12.0 -- checked owned stop placement/cancellation/status with persistent
// one-use intents, exact broker identity, synchronous RETURN pending dispatch,
// shared market/pending admission and bounded 65536-intent/128-MiB replay.
// Status may persist verified lifecycle settlement. Default empty custody grants
// no pending authority; existing workspace pins are never rewritten.
// 1.13.0 -- read-only owned stop enumeration/ticket snapshots and independent
// ticket-scoped monotonic tightening. TP and neighboring positions stay intact;
// legacy global unique-position semantics and entry uncertainty latch remain.
// Snapshot indices are transient; ticket operations reauthenticate ownership.
// 1.15.0 -- checked read-only own book, bounded two-pass broker inventory.
// False clears counts but never proves flatness; existing workspace pins stay unchanged.
// 1.17.0 -- optional checked ordinary market entries distinguish proven NO_MONEY
// rejection from authenticated fills and latched uncertainty. Legacy entry,
// close and tightening contracts stay unchanged; old workspace pins stay intact.
// 1.17.1 -- tester finalization can settle the last LIVE LIMIT as CANCELED from
// exact terminal no-fill history. The empty book and journal-bound seal remain
// mandatory; no broker request and no change to previously minted copies.
#define RTB_KERNEL_VERSION "1.17.1"

// Program-owned tester scope, never generated during EA initialization.
// Empty means no pending registry authority; lifecycle support is separate.
input string InpRTBPendingNamespace = "";
// Pending operations authenticate the observed native common root and existing
// externally provisioned genesis before FILE_COMMON access grants authority.
input string InpRTBPendingCommonRoot = "";
input string InpRTBPendingProfileSha256 = "";
// Only an admitted tester dispatch grants authority to seal a LIMIT lifecycle.
input bool InpRTBRequireLimitCompletion = false;

//+------------------------------------------------------------------+
//| SStrategyContext -- one instance per generated EA, built once in  |
//| OnInit() by Context_Init() below and passed BY REFERENCE to every |
//| other kernel function (PositionOwnership.mqh, RiskSizing.mqh,     |
//| TradeManagement.mqh, SignalLogger.mqh). Never mutated outside      |
//| Context_Init()/Context_IsNewBar() -- every other kernel function   |
//| takes it `const`.                                                  |
//+------------------------------------------------------------------+
struct SStrategyContext
  {
   long              magic;          // caller-supplied InpMagicNumber -- never defaulted
   string            symbol;         // the chart/traded symbol
   ENUM_TIMEFRAMES   tf;             // the evaluation timeframe
   int               max_positions;  // from ExecutionSettings.max_positions (design contract)
   bool              diagnostic;     // InpDiagnosticMode -- gates SignalLogger.mqh
   datetime          last_bar_time;  // internal bookkeeping for Context_IsNewBar()
  };

//+------------------------------------------------------------------+
//| Context_Init -- fail-closed initializer. Returns false (and       |
//| leaves `ctx` unusable) on ANY invalid input: a zero/negative       |
//| magic, an empty symbol, a non-positive max_positions, or           |
//| `tf == PERIOD_CURRENT` (0, meaning "bind to whatever the host      |
//| chart happens to be"). Callers MUST check the return value in     |
//| OnInit() and refuse to run (return INIT_FAILED) when it returns    |
//| false -- there is no "default" context this kernel will silently  |
//| construct.                                                         |
//+------------------------------------------------------------------+
bool Context_Init(SStrategyContext &ctx, const long magic, const string symbol,
                  const ENUM_TIMEFRAMES tf, const int max_positions, const bool diagnostic)
  {
   if(magic <= 0)
      return false;
   if(StringLen(symbol) == 0)
      return false;
   if(max_positions <= 0)
      return false;
   if(tf <= 0)
      return false; // reject PERIOD_CURRENT -- keeps the closed-bar gate bound to an
                     // explicit timeframe, never the host chart's own period

   ctx.magic = magic;
   ctx.symbol = symbol;
   ctx.tf = tf;
   ctx.max_positions = max_positions;
   ctx.diagnostic = diagnostic;
   ctx.last_bar_time = 0;
   return true;
  }

//+------------------------------------------------------------------+
//| Context_IsNewBar -- the closed-bar gate used whenever the design   |
//| contract's `ExecutionSettings.evaluate_on == closed_bar`. Returns  |
//| true at most once per new bar on `ctx.symbol`/`ctx.tf`; mutates    |
//| `ctx.last_bar_time` as its own bookkeeping (the ONE exception to   |
//| "never mutated outside Context_Init()" -- this is that function's |
//| own, documented, single field).                                    |
//+------------------------------------------------------------------+
bool Context_IsNewBar(SStrategyContext &ctx)
  {
   const datetime current_bar_time = iTime(ctx.symbol, ctx.tf, 0);
   if(current_bar_time == 0)
      return false; // fail closed: history/symbol not ready yet
   if(current_bar_time == ctx.last_bar_time)
      return false;

   ctx.last_bar_time = current_bar_time;
   return true;
  }
