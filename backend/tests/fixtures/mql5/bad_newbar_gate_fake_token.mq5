//+------------------------------------------------------------------+
//|                bad_newbar_gate_fake_token.mq5                       |
//|  Bad fixture (change `rtb-flow-generation-front`, Slice 2, task 7   |
//|  remediation) -- fires ONLY NEWBAR_GATE_MISSING: the design's        |
//|  execution.evaluate_on == closed_bar, and the text                   |
//|  "Context_IsNewBar" appears in the source, but ONLY as a substring    |
//|  of an unrelated identifier (`g_Context_IsNewBarFlag`) -- it is       |
//|  NEVER actually CALLED. Proves NEWBAR_GATE_MISSING is a call-shape    |
//|  regex (`Context_IsNewBar\s*\(`), not a bare substring check.         |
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
bool g_Context_IsNewBarFlag = false;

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
   g_Context_IsNewBarFlag = true;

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
