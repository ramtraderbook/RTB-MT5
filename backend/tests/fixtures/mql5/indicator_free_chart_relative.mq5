#property strict
#include "../Include/RTB/StrategyContext.mqh"
#include "../Include/RTB/PositionOwnership.mqh"
#include "../Include/RTB/RiskSizing.mqh"
#include "../Include/RTB/TradeManagement.mqh"
#include "../Include/RTB/SignalLogger.mqh"

input long InpMagicNumber = 2026110602;
input int InpMaxPositions = 1;
input bool InpDiagnosticMode = false;
SStrategyContext g_ctx;

int OnInit()
  {
   if(!Context_Init(g_ctx, InpMagicNumber, _Symbol, _Period, InpMaxPositions, InpDiagnosticMode))
      return INIT_FAILED;
   return INIT_SUCCEEDED;
  }

void OnDeinit(const int reason)
  {
  }

void OnTick()
  {
   MqlRates bars[];
   ArraySetAsSeries(bars, true);
   int period_seconds = PeriodSeconds(_Period);
   if(period_seconds <= 0) return;
   int count = CopyRates(_Symbol, _Period, 1, 86400 / period_seconds + 7, bars);
   if(count < 2) return;
   MqlTick quote;
   if(!SymbolInfoTick(_Symbol, quote)) return;
  }
