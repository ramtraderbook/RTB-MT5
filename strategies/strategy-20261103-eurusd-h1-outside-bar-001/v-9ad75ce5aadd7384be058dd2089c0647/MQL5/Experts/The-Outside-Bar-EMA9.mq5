#property strict

// RTB_DEPENDENCY ema_closed PERIOD_CURRENT g_ema_handle 0 1 300
// RTB_DEPENDENCY ema_previous PERIOD_CURRENT g_ema_handle 0 2 300
#include "../Include/RTB/StrategyContext.mqh"
#include "../Include/RTB/PositionOwnership.mqh"
#include "../Include/RTB/RiskSizing.mqh"
#include "../Include/RTB/TradeManagement.mqh"
#include "../Include/RTB/SignalLogger.mqh"

input long InpMagicNumber = 2026110301;
input int InpMaxPositions = 1;
input double InpRiskPerTrade = 50.0;
input double InpFixedLot = 0.10;
input bool InpDiagnosticMode = false;
input int InpEMAPeriod = 9;
input double InpMinEmaDistancePips = 5.0;
input double InpMinSlopeDegrees = 30.0;

SStrategyContext g_ctx;
int g_ema_handle = INVALID_HANDLE;
bool g_exit_requested = false;

int OnInit()
  {
   if(InpEMAPeriod < 2
      || !MathIsValidNumber(InpRiskPerTrade) || InpRiskPerTrade <= 0.0
      || !MathIsValidNumber(InpMinEmaDistancePips) || InpMinEmaDistancePips < 0.0
      || !MathIsValidNumber(InpMinSlopeDegrees)
      || InpMinSlopeDegrees < 0.0 || InpMinSlopeDegrees >= 90.0)
      return INIT_PARAMETERS_INCORRECT;
   if(!Context_Init(g_ctx, InpMagicNumber, _Symbol, _Period,
                    InpMaxPositions, InpDiagnosticMode))
      return INIT_FAILED;

   g_ema_handle = iMA(_Symbol, PERIOD_CURRENT, InpEMAPeriod, 0, MODE_EMA, PRICE_CLOSE);
   if(g_ema_handle == INVALID_HANDLE)
      return INIT_FAILED;
   return INIT_SUCCEEDED;
  }

void OnDeinit(const int reason)
  {
   if(g_ema_handle != INVALID_HANDLE)
      IndicatorRelease(g_ema_handle);
  }

void OnTick()
  {
   if(!Context_IsNewBar(g_ctx))
      return;

   int own_positions = 0;
   int own_pending = 0;
   if(!Trade_ReadOwnBook(g_ctx, own_positions, own_pending))
      return;

   MqlRates bars[];
   double ema[];
   ArraySetAsSeries(bars, true);
   ArraySetAsSeries(ema, true);
   if(CopyRates(_Symbol, _Period, 1, 2, bars) != 2)
      return;
   if(CopyBuffer(g_ema_handle, 0, 1, 2, ema) != 2)
      return;
   if(!MathIsValidNumber(ema[0]) || !MathIsValidNumber(ema[1])
      || ema[0] <= 0.0 || ema[1] <= 0.0)
      return;

   // One pip is ten points on 3/5-digit quotes, otherwise one point.
   const double pip = (_Digits == 3 || _Digits == 5) ? _Point * 10.0 : _Point;
   if(!MathIsValidNumber(pip) || pip <= 0.0)
      return;

   // bars[0] is the closed key candle, bars[1] the candle before it.
   const bool outside = bars[0].high > bars[1].high && bars[0].low < bars[1].low;
   const bool close_break_up = bars[0].close > bars[1].high;
   const bool close_break_down = bars[0].close < bars[1].low;
   const bool clear_above_ema = bars[0].low > ema[0];
   const bool clear_below_ema = bars[0].high < ema[0];
   const double distance_up_pips = (bars[0].high - ema[0]) / pip;
   const double distance_down_pips = (ema[0] - bars[0].low) / pip;
   const bool distance_up_ok = distance_up_pips >= InpMinEmaDistancePips;
   const bool distance_down_ok = distance_down_pips >= InpMinEmaDistancePips;
   // Slope angle: one pip of EMA change per bar is 45 degrees.
   const double slope_degrees = MathArctan((ema[0] - ema[1]) / pip) * 180.0 / M_PI;
   const bool steep_up = slope_degrees > InpMinSlopeDegrees;
   const bool steep_down = slope_degrees < -InpMinSlopeDegrees;

   const bool buy_setup = outside && close_break_up && clear_above_ema
                          && distance_up_ok && steep_up;
   const bool sell_setup = outside && close_break_down && clear_below_ema
                           && distance_down_ok && steep_down;

   // Candlestick reversal patterns on the closed key candle.
   const bool bearish_engulfing = bars[1].close > bars[1].open
                                  && bars[0].close < bars[0].open
                                  && bars[0].open >= bars[1].close
                                  && bars[0].close < bars[1].open;
   const bool bullish_engulfing = bars[1].close < bars[1].open
                                  && bars[0].close > bars[0].open
                                  && bars[0].open <= bars[1].close
                                  && bars[0].close > bars[1].open;
   const bool bearish_reversal = bearish_engulfing || (outside && close_break_down);
   const bool bullish_reversal = bullish_engulfing || (outside && close_break_up);

   const bool had_position = own_positions > 0;
   const bool flat_book = own_positions == 0 && own_pending == 0;
   if(!had_position)
      g_exit_requested = false;

   int position_side = -1;
   bool side_known = false;
   if(had_position)
     {
      STradeStopSnapshot snapshot;
      if(own_positions == 1 && Trade_ReadOwnStopAt(g_ctx, 0, snapshot))
        {
         position_side = (int)snapshot.side;
         side_known = true;
        }
     }
   const bool reversal_against = side_known
                                 && ((position_side == POSITION_TYPE_BUY && bearish_reversal)
                                     || (position_side == POSITION_TYPE_SELL && bullish_reversal));
   if(reversal_against)
      g_exit_requested = true;

   bool exit_done = false;
   bool exit_blocked = false;
   const bool exit_pending = g_exit_requested;
   if(g_exit_requested)
     {
      if(Trade_CloseAllOwn(g_ctx) == own_positions)
        {
         int remaining_positions = 0;
         int remaining_pending = 0;
         if(Trade_ReadOwnBook(g_ctx, remaining_positions, remaining_pending)
            && remaining_positions == 0)
           {
            exit_done = true;
            g_exit_requested = false;
           }
        }
      if(!exit_done)
         exit_blocked = true;
     }

   double lot = 0.0;
   double stop = 0.0;
   bool risk_ok = false;
   string signal = "none";
   if(flat_book && !exit_pending && (buy_setup || sell_setup))
     {
      MqlTick quote;
      if(SymbolInfoTick(_Symbol, quote)
         && MathIsValidNumber(quote.ask) && MathIsValidNumber(quote.bid)
         && quote.ask > 0.0 && quote.bid > 0.0 && quote.ask >= quote.bid)
        {
         if(buy_setup)
           {
            stop = bars[0].low;
            if(MathIsValidNumber(stop) && stop > 0.0 && stop < quote.bid)
              {
               lot = Risk_LotForCashRisk(g_ctx, InpRiskPerTrade, (quote.ask - stop) / _Point);
               if(lot > 0.0)
                 {
                  risk_ok = true;
                  signal = "long";
                 }
              }
           }
         else if(sell_setup)
           {
            stop = bars[0].high;
            if(MathIsValidNumber(stop) && stop > quote.ask)
              {
               lot = Risk_LotForCashRisk(g_ctx, InpRiskPerTrade, (stop - quote.bid) / _Point);
               if(lot > 0.0)
                 {
                  risk_ok = true;
                  signal = "short";
                 }
              }
           }
        }
     }

   Signal_Log(g_ctx, "SIGNAL_EVAL",
              StringFormat("bar_time=%s;shift=1;signal=%s;own_count=%d;max_positions=%d;lot=%.8f;exit=%d;outside=%d;close_break_up=%d;close_break_down=%d;clear_above_ema=%d;clear_below_ema=%d;distance_up_ok=%d;distance_down_ok=%d;steep_up=%d;steep_down=%d;buy_setup=%d;sell_setup=%d;bearish_reversal=%d;bullish_reversal=%d;flat_book=%d;risk_ok=%d;had_position=%d;side_known=%d;reversal_against=%d;exit_pending=%d;exit_blocked=%d;ema_current=%.10f;ema_previous=%.10f;slope_degrees=%.6f;distance_up_pips=%.6f;distance_down_pips=%.6f",
                           TimeToString(bars[0].time, TIME_DATE | TIME_SECONDS),
                           signal, own_positions, InpMaxPositions, lot, (int)exit_done,
                           (int)outside, (int)close_break_up, (int)close_break_down,
                           (int)clear_above_ema, (int)clear_below_ema,
                           (int)distance_up_ok, (int)distance_down_ok,
                           (int)steep_up, (int)steep_down, (int)buy_setup, (int)sell_setup,
                           (int)bearish_reversal, (int)bullish_reversal,
                           (int)flat_book, (int)risk_ok, (int)had_position, (int)side_known,
                           (int)reversal_against, (int)exit_pending, (int)exit_blocked,
                           ema[0], ema[1], slope_degrees, distance_up_pips, distance_down_pips));

   if(signal == "long")
     {
      if(!Trade_OpenLong(g_ctx, lot, stop, 0.0))
         return;
     }
   else if(signal == "short")
     {
      if(!Trade_OpenShort(g_ctx, lot, stop, 0.0))
         return;
     }
  }
