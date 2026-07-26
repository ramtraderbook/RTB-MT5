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
#define RTB_KERNEL_VERSION "1.2.0"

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
