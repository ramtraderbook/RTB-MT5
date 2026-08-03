//+------------------------------------------------------------------+
//|                                      flow-slice2-fixture.mq5     |
//|  BAD fixture -- fires TRADE_RESULT_UNCHECKED, three times.        |
//|                                                                   |
//|  This is `good.mq5` EXACTLY as it stood before the check landed:   |
//|  every Trade_* call a bare statement, its return value discarded.  |
//|  Kept as a fixture rather than rewritten, because the whole point  |
//|  is that this shape was the corpus-wide norm and passed clean.     |
//|  Lives OUTSIDE backend/src/rtb -- see test_flow_kernel_layout.py.  |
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

   const double lot = InpFixedLot;

   if(ma_buffer[0] > ma_buffer[1])
     {
      Trade_OpenLong(g_ctx, lot, 0.0, 0.0);
     }
   else if(ma_buffer[0] < ma_buffer[1])
     {
      Trade_OpenShort(g_ctx, lot, 0.0, 0.0);
     }
   else
     {
      Trade_CloseAllOwn(g_ctx);
     }
  }
