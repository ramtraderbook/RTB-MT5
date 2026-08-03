//+------------------------------------------------------------------+
//|                     bad_handle_release_mismatch.mq5                |
//|  Bad fixture (change `rtb-flow-generation-front`, Slice 2, task    |
//|  7 remediation) -- fires ONLY HANDLE_RELEASE_UNMATCHED (warn):      |
//|  two indicator handles created (iMA, iRSI), only ONE released, so   |
//|  release_count (1) > 0 but does not match creation_count (2).       |
//|  HANDLE_NOT_RELEASED must NOT fire here (release_count > 0).        |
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
   // Only releases g_ma_handle -- g_rsi_handle is deliberately leaked.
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
      if(!Trade_OpenLong(g_ctx, lot, 0.0, 0.0))
         return;
     }
   else if(ma_buffer[0] < ma_buffer[1])
     {
      if(!Trade_OpenShort(g_ctx, lot, 0.0, 0.0))
         return;
     }
  }
