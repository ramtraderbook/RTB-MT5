// Price/time-series-only professional dependency-plan control.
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
input int    FastPeriod        = 10;

SStrategyContext g_ctx;

int OnInit()
  {
   if(!Context_Init(g_ctx, InpMagicNumber, _Symbol, PERIOD_M15,
                    InpMaxPositions, InpDiagnosticMode))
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

   const double latest = iClose(_Symbol, PERIOD_M15, 1);
   const double reference = iClose(_Symbol, PERIOD_M15, FastPeriod);
   const double lot = InpFixedLot;

   if(latest > reference)
     {
      if(!Trade_OpenLong(g_ctx, lot, 0.0, 0.0))
         return;
     }
   else if(latest < reference)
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
