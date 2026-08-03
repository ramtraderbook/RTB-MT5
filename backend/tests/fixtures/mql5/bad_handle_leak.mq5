//+------------------------------------------------------------------+
//|                                bad_handle_leak.mq5                  |
//|  Bad fixture (change `rtb-flow-generation-front`, Slice 2, task    |
//|  1.9) -- fires ONLY HANDLE_NOT_RELEASED (fail): two indicator       |
//|  handles created (iMA, iRSI), IndicatorRelease() never called at   |
//|  all. HANDLE_RELEASE_UNMATCHED (warn) is deliberately guarded to    |
//|  NOT also fire here (release_count == 0) -- see                    |
//|  bad_handle_release_mismatch.mq5 for the "released SOME, but not    |
//|  matching count" case that check is actually for.                  |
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
int g_rsi_handle = INVALID_HANDLE;

int OnInit()
  {
   if(!Context_Init(g_ctx, InpMagicNumber, _Symbol, PERIOD_M15, InpMaxPositions, InpDiagnosticMode))
      return INIT_FAILED;

   g_ma_handle = iMA(_Symbol, PERIOD_M15, FastPeriod, 0, MODE_SMA, PRICE_CLOSE);
   g_rsi_handle = iRSI(_Symbol, PERIOD_M15, 14, PRICE_CLOSE);
   if(g_ma_handle == INVALID_HANDLE || g_rsi_handle == INVALID_HANDLE)
      return INIT_FAILED;

   return INIT_SUCCEEDED;
  }

void OnDeinit(const int reason)
  {
   // Deliberately never releases g_ma_handle/g_rsi_handle.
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
      if(!Trade_OpenLong(g_ctx, lot, 0.0, 0.0))
         return;
     }
   else if(ma_buffer[0] < ma_buffer[1])
     {
      if(!Trade_OpenShort(g_ctx, lot, 0.0, 0.0))
         return;
     }
  }
