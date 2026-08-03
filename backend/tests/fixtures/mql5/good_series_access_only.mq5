//+------------------------------------------------------------------+
//|                       good_series_access_only.mq5                  |
//|  Good fixture (change `rtb-flow-generation-front`, Slice 2, task    |
//|  5 remediation) -- uses ONLY series-access natives (iClose()), no   |
//|  handle-returning indicator constructor at all, and no               |
//|  IndicatorRelease() call. Must NOT raise HANDLE_NOT_RELEASED --      |
//|  proves `_INDICATOR_HANDLE_CREATE_PATTERN` no longer false-positives |
//|  on series-access natives.                                          |
//+------------------------------------------------------------------+
#include "../Include/RTB/StrategyContext.mqh"
#include "../Include/RTB/PositionOwnership.mqh"
#include "../Include/RTB/RiskSizing.mqh"
#include "../Include/RTB/TradeManagement.mqh"
#include "../Include/RTB/SignalLogger.mqh"

input long   InpMagicNumber    = 20260001;
input int    InpMaxPositions   = 1;
input double InpRiskPerTrade   = 50.0;
input double InpFixedLot       = 0.10;
input bool   InpDiagnosticMode = false;

input int FastPeriod = 10;

SStrategyContext g_ctx;

int OnInit()
  {
   if(!Context_Init(g_ctx, InpMagicNumber, _Symbol, PERIOD_M15, InpMaxPositions, InpDiagnosticMode))
      return INIT_FAILED;

   return INIT_SUCCEEDED;
  }

void OnDeinit(const int reason)
  {
  }

void OnTick()
  {
   if(!Context_IsNewBar(g_ctx))
      return;

   const double close_0 = iClose(_Symbol, PERIOD_M15, 0);
   const double close_lag = iClose(_Symbol, PERIOD_M15, FastPeriod);

   const double lot = InpFixedLot;

   if(close_0 > close_lag)
     {
      if(!Trade_OpenLong(g_ctx, lot, 0.0, 0.0))
         return;
     }
   else if(close_0 < close_lag)
     {
      if(!Trade_OpenShort(g_ctx, lot, 0.0, 0.0))
         return;
     }
  }
