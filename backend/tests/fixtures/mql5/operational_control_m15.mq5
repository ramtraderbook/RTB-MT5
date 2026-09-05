// Operational control: enter a long on positive closed-bar MA slope; close on nonpositive slope.
// This fixed rule exercises completed trades, not profitability. Shared receipt control unchanged.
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


   //--- Emitted BEFORE the trade call, so `own_count` is the position
   //--- state the decision was actually taken against.
   Signal_Log(g_ctx, "SIGNAL_EVAL",
              StringFormat("bar_time=%s;shift=1;signal=%s;own_count=%d;max_positions=%d;"
                           "lot=%.2f;ma_cross_up=%.1f;has_own_position=%d",
                           TimeToString(iTime(_Symbol, PERIOD_M15, 1), TIME_DATE | TIME_SECONDS),
                           signal_label,
                           Ownership_CountOwn(g_ctx),
                           g_ctx.max_positions,
                           lot,
                           ma_cross_up, Ownership_CountOwn(g_ctx) > 0 ? 1 : 0));

   if(ma_closed > ma_prior)
     {
      if(!Trade_OpenLong(g_ctx, lot, 0.0, 0.0))
         return;
     }
   else if(Ownership_CountOwn(g_ctx) > 0)
     {
      const int closed = Trade_CloseAllOwn(g_ctx);
      Signal_Log(g_ctx, "SIGNAL_EVAL",
                 StringFormat("bar_time=%s;shift=1;signal=none;own_count=%d;"
                              "max_positions=%d;lot=%.2f;ma_cross_up=0.0;"
                              "has_own_position=1;exit=%d",
                              TimeToString(iTime(_Symbol, PERIOD_M15, 1),
                                           TIME_DATE | TIME_SECONDS),
                              Ownership_CountOwn(g_ctx), g_ctx.max_positions,
                              lot, closed >= 1 ? 1 : 0));
      if(closed < 1)
         return;
     }
  }
