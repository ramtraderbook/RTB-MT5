//+------------------------------------------------------------------+
//|                  bad_function_macro_bypass.mq5                     |
//|  Bad fixture (change `rtb-flow-generation-front`, Slice 2 --         |
//|  round-2 CRITICAL remediation) -- fires ONLY                        |
//|  MACRO_FUNCTION_DEFINE: a function-like `#define NAME(...)` macro    |
//|  is a call-shape obfuscation vector that a regex cannot safely       |
//|  expand, so it is BANNED outright rather than expanded and           |
//|  re-scanned. Reproduces the PoC: a generic `EXEC(obj,fn)` wrapper    |
//|  macro can hide ANY method call -- including a trade-mutation one    |
//|  -- behind an opaque call site that never spells the real call       |
//|  shape as an adjacent literal anywhere the macro is used.            |
//+------------------------------------------------------------------+
#include "../Include/RTB/StrategyContext.mqh"
#include "../Include/RTB/PositionOwnership.mqh"
#include "../Include/RTB/RiskSizing.mqh"
#include "../Include/RTB/TradeManagement.mqh"
#include "../Include/RTB/SignalLogger.mqh"

#define EXEC(obj,fn) obj.fn(0.10, 0.0, 0.0)

input long   InpMagicNumber    = 20260001;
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

   double ma_buffer[];
   ArraySetAsSeries(ma_buffer, true);
   if(CopyBuffer(g_ma_handle, 0, 0, 3, ma_buffer) < 3)
      return;

   EXEC(g_ctx, SomeMethod);
  }
