//+------------------------------------------------------------------+
//| Development-only actual-fill bracket probe.                      |
//| It is never a production strategy: one 0.01-lot long attempt     |
//| proves the current audited kernel's post-fill diagnostic chain.  |
//+------------------------------------------------------------------+
#include "../Include/RTB/StrategyContext.mqh"
#include "../Include/RTB/PositionOwnership.mqh"
#include "../Include/RTB/TradeManagement.mqh"
#include "../Include/RTB/SignalLogger.mqh"

input long InpMagicNumber = 160001;
input bool InpDiagnosticMode = false;

SStrategyContext g_ctx;
bool g_attempted = false;

int OnInit()
  {
   return Context_Init(g_ctx, InpMagicNumber, _Symbol, PERIOD_H1, 1, InpDiagnosticMode)
          ? INIT_SUCCEEDED
          : INIT_FAILED;
  }

void OnTick()
  {
   if(g_attempted)
      return;

   MqlTick quote;
   const double tick_size = SymbolInfoDouble(_Symbol, SYMBOL_TRADE_TICK_SIZE);
   const double point = SymbolInfoDouble(_Symbol, SYMBOL_POINT);
   const long stops_level = SymbolInfoInteger(_Symbol, SYMBOL_TRADE_STOPS_LEVEL);
   if(!SymbolInfoTick(_Symbol, quote) || !MathIsValidNumber(quote.ask) || quote.ask <= 0.0
      || !MathIsValidNumber(tick_size) || tick_size <= 0.0
      || !MathIsValidNumber(point) || point <= 0.0)
      return;

   const double minimum_ticks = MathMax(100.0, (double)stops_level * point / tick_size + 2.0);
   const double requested_sl = MathFloor((quote.ask - minimum_ticks * tick_size) / tick_size) * tick_size;
   if(!MathIsValidNumber(requested_sl) || requested_sl <= 0.0 || requested_sl >= quote.ask)
      return;

   g_attempted = true;
   const double lot = 0.01;
   const ENUM_TRADE_BRACKET_RESULT result = Trade_OpenLongPostFillBracket(g_ctx, lot, requested_sl, 3.0);
   if(result != TRADE_BRACKET_FINALIZED)
     {
      Signal_Log(g_ctx, "post_fill_probe_outcome", StringFormat("result=%d", (int)result));
      return;
     }

   for(int index = 0; index < PositionsTotal(); index++)
     {
      const ulong ticket = PositionGetTicket(index);
      if(ticket == 0 || !Ownership_IsOwn(g_ctx, ticket))
         continue;
      Signal_Log(g_ctx, "post_fill_probe_readback",
                 StringFormat("requested_sl=%.10f;observed_sl=%.10f;observed_tp=%.10f;tick_size=%.10f;result=finalized",
                              requested_sl, PositionGetDouble(POSITION_SL), PositionGetDouble(POSITION_TP),
                              tick_size));
      return;
     }
   Signal_Log(g_ctx, "post_fill_probe_outcome", "result=finalized_position_missing");
  }
