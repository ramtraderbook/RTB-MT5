#property strict

// RTB_DEPENDENCY ema_slow_high_1 PERIOD_CURRENT g_ema_slow_high_handle 0 1 200
// RTB_DEPENDENCY ema_slow_low_1 PERIOD_CURRENT g_ema_slow_low_handle 0 1 200
// RTB_DEPENDENCY ema_fast_low_1 PERIOD_CURRENT g_ema_fast_low_handle 0 1 200
// RTB_DEPENDENCY ema_fast_high_1 PERIOD_CURRENT g_ema_fast_high_handle 0 1 200
// RTB_DEPENDENCY rsi_closed PERIOD_CURRENT g_rsi_handle 0 1 200
// RTB_DEPENDENCY rsi_oldest PERIOD_CURRENT g_rsi_handle 0 10 200
#include "../Include/RTB/StrategyContext.mqh"
#include "../Include/RTB/PositionOwnership.mqh"
#include "../Include/RTB/RiskSizing.mqh"
#include "../Include/RTB/TradeManagement.mqh"
#include "../Include/RTB/SignalLogger.mqh"

input long InpMagicNumber = 2026110405;
input int InpMaxPositions = 1;
input double InpRiskPerTrade = 50.0;
input double InpFixedLot = 0.10;
input bool InpDiagnosticMode = false;
input int InpEmaSlowPeriod = 20;
input int InpEmaFastPeriod = 10;
input int InpRsiPeriod = 10;
input double InpRsiHigh = 55.0;
input double InpRsiLow = 45.0;
input double InpSlOffsetPips = 12.0;
input double InpMinStopPips = 5.0;



SStrategyContext g_ctx;
int g_ema_slow_high_handle = INVALID_HANDLE;
int g_ema_slow_low_handle = INVALID_HANDLE;
int g_ema_fast_low_handle = INVALID_HANDLE;
int g_ema_fast_high_handle = INVALID_HANDLE;
int g_rsi_handle = INVALID_HANDLE;
bool g_exit_requested = false;

int OnInit()
  {
   // The method is defined for H1 and higher chart timeframes only.
   if(PeriodSeconds(_Period) < 3600)
      return INIT_PARAMETERS_INCORRECT;
   if(InpEmaSlowPeriod < 2 || InpEmaFastPeriod < 2 || InpRsiPeriod < 2
      || !MathIsValidNumber(InpRiskPerTrade) || InpRiskPerTrade <= 0.0
      || !MathIsValidNumber(InpRsiHigh) || !MathIsValidNumber(InpRsiLow)
      || InpRsiLow <= 0.0 || InpRsiHigh >= 100.0 || InpRsiLow >= InpRsiHigh
      || !MathIsValidNumber(InpSlOffsetPips) || InpSlOffsetPips < 0.0
      || !MathIsValidNumber(InpMinStopPips) || InpMinStopPips <= 0.0)
      return INIT_PARAMETERS_INCORRECT;
   if(!Context_Init(g_ctx, InpMagicNumber, _Symbol, _Period,
                    InpMaxPositions, InpDiagnosticMode))
      return INIT_FAILED;

   g_ema_slow_high_handle = iMA(_Symbol, PERIOD_CURRENT, InpEmaSlowPeriod, 0, MODE_EMA, PRICE_HIGH);
   g_ema_slow_low_handle = iMA(_Symbol, PERIOD_CURRENT, InpEmaSlowPeriod, 0, MODE_EMA, PRICE_LOW);
   g_ema_fast_low_handle = iMA(_Symbol, PERIOD_CURRENT, InpEmaFastPeriod, 0, MODE_EMA, PRICE_LOW);
   g_ema_fast_high_handle = iMA(_Symbol, PERIOD_CURRENT, InpEmaFastPeriod, 0, MODE_EMA, PRICE_HIGH);
   g_rsi_handle = iRSI(_Symbol, PERIOD_CURRENT, InpRsiPeriod, PRICE_CLOSE);
   if(g_ema_slow_high_handle == INVALID_HANDLE || g_ema_slow_low_handle == INVALID_HANDLE
      || g_ema_fast_low_handle == INVALID_HANDLE || g_ema_fast_high_handle == INVALID_HANDLE
      || g_rsi_handle == INVALID_HANDLE)
      return INIT_FAILED;
   return INIT_SUCCEEDED;
  }

void OnDeinit(const int reason)
  {
   if(g_ema_slow_high_handle != INVALID_HANDLE)
      IndicatorRelease(g_ema_slow_high_handle);
   if(g_ema_slow_low_handle != INVALID_HANDLE)
      IndicatorRelease(g_ema_slow_low_handle);
   if(g_ema_fast_low_handle != INVALID_HANDLE)
      IndicatorRelease(g_ema_fast_low_handle);
   if(g_ema_fast_high_handle != INVALID_HANDLE)
      IndicatorRelease(g_ema_fast_high_handle);
   if(g_rsi_handle != INVALID_HANDLE)
      IndicatorRelease(g_rsi_handle);
  }

void OnTick()
  {
   if(!Context_IsNewBar(g_ctx))
      return;

   int own_positions = 0;
   int own_pending = 0;
   if(!Trade_ReadOwnBook(g_ctx, own_positions, own_pending))
      return;

   // bars[0] is the closed bar [1].
   MqlRates bars[];
   ArraySetAsSeries(bars, true);
   if(CopyRates(_Symbol, _Period, 1, 1, bars) != 1)
      return;

   double blue[], red[], blue_fast[], red_fast[], rsi[];
   ArraySetAsSeries(blue, true);
   ArraySetAsSeries(red, true);
   ArraySetAsSeries(blue_fast, true);
   ArraySetAsSeries(red_fast, true);
   ArraySetAsSeries(rsi, true);
   if(CopyBuffer(g_ema_slow_high_handle, 0, 1, 1, blue) != 1
      || CopyBuffer(g_ema_slow_low_handle, 0, 1, 1, red) != 1
      || CopyBuffer(g_ema_fast_low_handle, 0, 1, 1, blue_fast) != 1
      || CopyBuffer(g_ema_fast_high_handle, 0, 1, 1, red_fast) != 1
      || CopyBuffer(g_rsi_handle, 0, 1, 10, rsi) != 10)
      return;
   if(!MathIsValidNumber(blue[0]) || !MathIsValidNumber(red[0])
      || !MathIsValidNumber(blue_fast[0]) || !MathIsValidNumber(red_fast[0])
      || blue[0] <= 0.0 || red[0] <= 0.0)
      return;

   // SMA(10) applied to the RSI values of the closed bars [1..10].
   double rsi_sum = 0.0;
   for(int i = 0; i < 10; i++)
     {
      if(!MathIsValidNumber(rsi[i]))
         return;
      rsi_sum += rsi[i];
     }
   const double rsi_ma = rsi_sum / 10.0;

   const double pip = (_Digits == 3 || _Digits == 5) ? 10.0 * _Point : _Point;
   const double offset = InpSlOffsetPips * pip;
   const double min_stop = InpMinStopPips * pip;

   const bool rsi_above_hi = rsi[0] > InpRsiHigh;
   const bool rsi_above_ma = rsi[0] > rsi_ma;
   const bool rsi_below_lo = rsi[0] < InpRsiLow;
   const bool rsi_below_ma = rsi[0] < rsi_ma;
   const bool close_below_blue = bars[0].close < blue[0];
   const bool close_above_red = bars[0].close > red[0];

   const bool buy_setup = rsi_above_hi && rsi_above_ma && close_below_blue;
   const bool sell_setup = rsi_below_lo && rsi_below_ma && close_above_red;

   // End of the server day: the first evaluation whose server date differs from the closed bar's.
   MqlDateTime closed_day;
   MqlDateTime current_day;
   TimeToStruct(bars[0].time, closed_day);
   TimeToStruct(TimeCurrent(), current_day);
   const bool day_end = closed_day.year != current_day.year
                        || closed_day.day_of_year != current_day.day_of_year;

   const bool had_position = own_positions > 0;
   if(!had_position)
      g_exit_requested = false;

   STradeStopSnapshot snapshot;
   bool side_known = false;
   if(had_position && own_positions == 1 && Trade_ReadOwnStopAt(g_ctx, 0, snapshot))
      side_known = true;
   const bool return_signal = side_known
                              && ((snapshot.side == POSITION_TYPE_BUY && rsi_below_lo && rsi_below_ma)
                                  || (snapshot.side == POSITION_TYPE_SELL && rsi_above_hi && rsi_above_ma));
   if(day_end && return_signal)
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
            && remaining_positions == 0 && remaining_pending == 0)
           {
            exit_done = true;
            g_exit_requested = false;
            own_positions = remaining_positions;
            own_pending = remaining_pending;
           }
        }
      if(!exit_done)
         exit_blocked = true;
     }

   // Dynamic stop along the opposite slow MA line, tighten-only.
   bool trail_moved = false;
   bool trail_refused = false;
   if(side_known && !exit_pending && own_positions == 1)
     {
      double tick_size = 0.0;
      if(SymbolInfoDouble(_Symbol, SYMBOL_TRADE_TICK_SIZE, tick_size) && tick_size > 0.0)
        {
         double target = 0.0;
         if(snapshot.side == POSITION_TYPE_BUY)
           {
            target = NormalizeDouble(MathFloor((red[0] - offset) / tick_size) * tick_size, _Digits);
            if(!(target > 0.0 && target > snapshot.sl + tick_size * 0.5))
               target = 0.0;
           }
         else if(snapshot.side == POSITION_TYPE_SELL)
           {
            target = NormalizeDouble(MathCeil((blue[0] + offset) / tick_size) * tick_size, _Digits);
            if(!(snapshot.sl <= 0.0 || target < snapshot.sl - tick_size * 0.5))
               target = 0.0;
           }
         if(target > 0.0)
           {
            if(Trade_TightenOwnStopByTicket(g_ctx, snapshot.ticket, target))
               trail_moved = true;
            else
               trail_refused = true;
           }
        }
     }

   // New entries only from a book that was already flat on this bar (no reversal).
   const bool flat_book = !had_position && own_positions == 0 && own_pending == 0 && !exit_blocked;

   double lot = 0.0;
   double stop = 0.0;
   double risk_distance = 0.0;
   bool stop_ok = false;
   bool risk_ok = false;
   string signal = "none";
   if(flat_book && (buy_setup || sell_setup))
     {
      MqlTick quote;
      if(SymbolInfoTick(_Symbol, quote)
         && MathIsValidNumber(quote.ask) && MathIsValidNumber(quote.bid)
         && quote.ask > 0.0 && quote.bid > 0.0 && quote.ask >= quote.bid)
        {
         if(buy_setup)
           {
            stop = NormalizeDouble(red[0] - offset, _Digits);
            if(stop > 0.0 && stop < quote.bid && quote.ask - stop >= min_stop)
              {
               stop_ok = true;
               risk_distance = quote.ask - stop;
               lot = Risk_LotForCashRisk(g_ctx, InpRiskPerTrade, risk_distance / _Point);
               if(lot > 0.0)
                 {
                  risk_ok = true;
                  signal = "long";
                 }
              }
           }
         else if(sell_setup)
           {
            stop = NormalizeDouble(blue[0] + offset, _Digits);
            if(stop > quote.ask && stop - quote.bid >= min_stop)
              {
               stop_ok = true;
               risk_distance = stop - quote.bid;
               lot = Risk_LotForCashRisk(g_ctx, InpRiskPerTrade, risk_distance / _Point);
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
              StringFormat("bar_time=%s;shift=1;signal=%s;own_count=%d;max_positions=%d;lot=%.8f;exit=%d;rsi_above_hi=%d;rsi_above_ma=%d;rsi_below_lo=%d;rsi_below_ma=%d;close_below_blue=%d;close_above_red=%d;buy_setup=%d;sell_setup=%d;flat_book=%d;stop_ok=%d;risk_ok=%d;had_position=%d;side_known=%d;day_end=%d;return_signal=%d;exit_pending=%d;exit_blocked=%d;trail_moved=%d;trail_refused=%d;rsi=%.6f;rsi_ma=%.6f;blue=%.10f;red=%.10f;blue_fast=%.10f;red_fast=%.10f",
                           TimeToString(bars[0].time, TIME_DATE | TIME_SECONDS),
                           signal, own_positions, InpMaxPositions, lot, (int)exit_done,
                           (int)rsi_above_hi, (int)rsi_above_ma, (int)rsi_below_lo, (int)rsi_below_ma,
                           (int)close_below_blue, (int)close_above_red, (int)buy_setup, (int)sell_setup,
                           (int)flat_book, (int)stop_ok, (int)risk_ok, (int)had_position, (int)side_known,
                           (int)day_end, (int)return_signal, (int)exit_pending, (int)exit_blocked,
                           (int)trail_moved, (int)trail_refused,
                           rsi[0], rsi_ma, blue[0], red[0], blue_fast[0], red_fast[0]));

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
