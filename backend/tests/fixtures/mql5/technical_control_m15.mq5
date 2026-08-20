//+------------------------------------------------------------------+
//|                                 flow-signal-logging-fixture.mq5   |
//|  Instrumented fixture for the GATED real-terminal RTB-Flow E2E.    |
//|                                                                    |
//|  `good.mq5` is the canonical static-check fixture: it includes     |
//|  SignalLogger.mqh but never calls Signal_Log(), so a diagnostic    |
//|  run against it emits zero SIGNAL_EVAL records and every           |
//|  structured acceptance example lands on NOT_OBSERVED. That is      |
//|  correct for a static-check fixture and `good.mq5` must not be     |
//|  modified in place -- so the semantic stage gets its own fixture   |
//|  here, which actually EMITS the evidence the stage is built to     |
//|  read.                                                             |
//|                                                                    |
//|  The declared claim this fixture is paired with (see               |
//|  `_minimal_design()` in test_flow_generation_live.py /             |
//|  test_flow_verification_live.py) is deliberately the simplest one  |
//|  that is genuinely machine-checkable:                              |
//|                                                                    |
//|      ma_cross_up == 1  =>  signal is long (and not short)          |
//|                                                                    |
//|  `ma_cross_up` is emitted as a 0/1 reading rather than a raw MA    |
//|  delta on purpose. A continuous delta would have to be matched     |
//|  against a tolerance window, which makes the example's verdict a   |
//|  function of how wide that window is rather than of the declared   |
//|  rule. With only two possible readings, 0 and 1, the expectation   |
//|  of 1.0 matches exactly and the alternative sits a full unit away  |
//|  -- far outside any tolerance in play -- so the verdict tests the  |
//|  logic and nothing else. (That is a property of the 0/1 ENCODING.  |
//|  The paired design also declares a `unit_interval` condition       |
//|  scale, but that declaration drives the schema_version=2           |
//|  registration requirement, not the matching -- see the live        |
//|  tests' own `_minimal_design()` comment.)                          |
//|                                                                    |
//|  Closed-bar discipline is real here, not asserted: CopyBuffer()    |
//|  starts at index 1, so the forming bar (index 0) is never read,    |
//|  and the emitted `shift=1` is the shift actually evaluated. That   |
//|  is what keeps `_check_anti_lookahead()` honest -- the telemetry   |
//|  reports the code's real behaviour rather than a constant chosen   |
//|  to satisfy the check.                                             |
//|                                                                    |
//|  Lives OUTSIDE backend/src/rtb -- see test_flow_kernel_layout.py.  |
//+------------------------------------------------------------------+
// RTB_DEPENDENCY SMA PERIOD_M15 g_ma_handle 0 1 10

#include "../Include/RTB/StrategyContext.mqh"
#include "../Include/RTB/PositionOwnership.mqh"
#include "../Include/RTB/RiskSizing.mqh"
#include "../Include/RTB/TradeManagement.mqh"
#include "../Include/RTB/SignalLogger.mqh"

input long   InpMagicNumber    = 20260002;
input int    InpMaxPositions   = 1;
input double InpRiskPerTrade   = 50.0;
input double InpFixedLot       = 0.10;
input bool   InpDiagnosticMode = false;

input int FastPeriod = 10;

SStrategyContext g_ctx;
int g_ma_handle = INVALID_HANDLE;

int OnInit()
  {
   if(!Context_Init(g_ctx, InpMagicNumber, _Symbol, PERIOD_M15, InpMaxPositions, InpDiagnosticMode))
      return INIT_FAILED;

   g_ma_handle = iMA(_Symbol, PERIOD_M15, FastPeriod, 0, MODE_SMA, PRICE_CLOSE);
   if(g_ma_handle == INVALID_HANDLE)
      return INIT_FAILED;

   return INIT_SUCCEEDED;
  }

void OnDeinit(const int reason)
  {
   if(g_ma_handle != INVALID_HANDLE)
      IndicatorRelease(g_ma_handle);
  }

void OnTick()
  {
   if(!Context_IsNewBar(g_ctx))
      return;

   //--- Start at index 1: the forming bar (index 0) is never read, so
   //--- every value below comes from a CLOSED bar and the `shift=1`
   //--- reported in the payload is the shift genuinely evaluated.
   double ma_buffer[];
   ArraySetAsSeries(ma_buffer, true);
   if(CopyBuffer(g_ma_handle, 0, 1, 2, ma_buffer) < 2)
      return;

   const double ma_closed = ma_buffer[0];   // shift 1 -- last closed bar
   const double ma_prior  = ma_buffer[1];   // shift 2 -- the bar before it
   const double lot = InpFixedLot;

   const double ma_cross_up = (ma_closed > ma_prior) ? 1.0 : 0.0;

   string signal_label = "none";
   if(ma_closed > ma_prior)
      signal_label = "long";
   else if(ma_closed < ma_prior)
      signal_label = "short";

   //--- Emitted BEFORE the trade call, so `own_count` is the position
   //--- state the decision was actually taken against.
   Signal_Log(g_ctx, "SIGNAL_EVAL",
              StringFormat("bar_time=%s;shift=1;signal=%s;own_count=%d;max_positions=%d;"
                           "lot=%.2f;ma_cross_up=%.1f",
                           TimeToString(iTime(_Symbol, PERIOD_M15, 1), TIME_DATE | TIME_SECONDS),
                           signal_label,
                           Ownership_CountOwn(g_ctx),
                           g_ctx.max_positions,
                           lot,
                           ma_cross_up));

   if(ma_closed > ma_prior)
     {
      if(!Trade_OpenLong(g_ctx, lot, 0.0, 0.0))
         return;
     }
   else if(ma_closed < ma_prior)
     {
      if(!Trade_OpenShort(g_ctx, lot, 0.0, 0.0))
         return;
     }
   else
     {
      if(Trade_CloseAllOwn(g_ctx) < 1)
         return;
     }
  }
