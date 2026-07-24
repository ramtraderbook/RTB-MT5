//+------------------------------------------------------------------+
//|                              bad_trade_bypass.mq5                  |
//|  Bad fixture (change `rtb-flow-generation-front`, Slice 2, task    |
//|  1.6) -- fires ONLY TRADE_BYPASS: opens positions directly via a   |
//|  raw CTrade instance instead of the kernel's Trade_OpenLong/       |
//|  Trade_OpenShort wrappers. This file legitimately contains real    |
//|  MT5 trade-mutation call literals -- it lives OUTSIDE              |
//|  backend/src/rtb (backend/tests/fixtures/mql5/), so it is exempt   |
//|  from the whole-tree forbidden-literal source scan, which only     |
//|  ever walks backend/src/rtb.                                       |
//+------------------------------------------------------------------+
#include <Trade\Trade.mqh>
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
int g_ma_handle = INVALID_HANDLE;
CTrade g_trade;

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

   const double lot = InpFixedLot;

   g_trade.SetExpertMagicNumber(InpMagicNumber);
   if(ma_buffer[0] > ma_buffer[1])
     {
      g_trade.Buy(lot, _Symbol, 0.0, 0.0, 0.0);
     }
   else if(ma_buffer[0] < ma_buffer[1])
     {
      g_trade.Sell(lot, _Symbol, 0.0, 0.0, 0.0);
     }
  }
