//+------------------------------------------------------------------+
//| xauusd-h1-turtle-donchian.mq5                                    |
//| Native authorship for campaign 20260925-xauusd-h1-turtle-tech-002.|
//| Implements the operator-confirmed interpretation                  |
//| 20260925-xauusd-h1-turtle-donchian-001 revision 1: one long       |
//| Donchian breakout, gated by the 200-bar simple mean, with a fixed  |
//| ATR stop, cash-risk sizing and an opposite-channel exit.           |
//+------------------------------------------------------------------+
// RTB_DEPENDENCY SMA200 PERIOD_H1 g_sma_handle 0 1 220

#include "../Include/RTB/StrategyContext.mqh"
#include "../Include/RTB/PositionOwnership.mqh"
#include "../Include/RTB/RiskSizing.mqh"
#include "../Include/RTB/TradeManagement.mqh"
#include "../Include/RTB/SignalLogger.mqh"

input long   InpMagicNumber     = 20260925;
input int    InpMaxPositions    = 1;
input double InpRiskPerTrade    = 50.0;
input double InpFixedLot        = 0.01;
input bool   InpDiagnosticMode  = true;

//--- Design parameters (frozen plan: none of these is optimised).
input int    InpEntryChannelBars = 20;
input int    InpExitChannelBars  = 20;
input int    InpSmaPeriod        = 200;
input int    InpAtrPeriod        = 20;
input double InpStopAtrMultiple  = 2.0;

SStrategyContext g_ctx;
int g_sma_handle = INVALID_HANDLE;

//--- The design declares no lot floor and a 100.0 ceiling, so the floor passed
//--- to the sizing helper is 0.0, which RiskSizing.mqh reads as "no design
//--- clamp"; the broker's own volume minimum, maximum and step always apply.
const double DESIGN_MIN_LOT = 0.0;
const double DESIGN_MAX_LOT = 100.0;

int OnInit()
  {
   if(InpEntryChannelBars < 1 || InpExitChannelBars < 1 || InpAtrPeriod < 1
      || InpSmaPeriod < 2 || !(InpStopAtrMultiple > 0.0))
      return INIT_PARAMETERS_INCORRECT;

   if(!Context_Init(g_ctx, InpMagicNumber, _Symbol, PERIOD_H1,
                    InpMaxPositions, InpDiagnosticMode))
      return INIT_FAILED;

   g_sma_handle = iMA(_Symbol, PERIOD_H1, InpSmaPeriod, 0, MODE_SMA, PRICE_CLOSE);
   if(g_sma_handle == INVALID_HANDLE)
      return INIT_FAILED;

   return INIT_SUCCEEDED;
  }

void OnDeinit(const int reason)
  {
   if(g_sma_handle != INVALID_HANDLE)
      IndicatorRelease(g_sma_handle);
  }

//+------------------------------------------------------------------+
//| Simple arithmetic mean of True Range over the last `period`       |
//| CLOSED bars, counted from shift 1. Deliberately NOT MetaTrader's   |
//| smoothed iATR: the confirmed interpretation says ATR20 is a simple |
//| mean of True Range, and Wilder's recursion is a different number.  |
//| `value` is only meaningful when the function returns true.         |
//+------------------------------------------------------------------+
bool AtrSimpleMean(const int period, double &value)
  {
   double sum = 0.0;
   for(int shift = 1; shift <= period; shift++)
     {
      const double high = iHigh(_Symbol, PERIOD_H1, shift);
      const double low  = iLow(_Symbol, PERIOD_H1, shift);
      const double prev = iClose(_Symbol, PERIOD_H1, shift + 1);
      if(!MathIsValidNumber(high) || !MathIsValidNumber(low) || !MathIsValidNumber(prev))
         return false;
      if(high <= 0.0 || low <= 0.0 || prev <= 0.0 || low > high)
         return false;
      double true_range = high - low;
      const double gap_up = high - prev;
      const double gap_down = prev - low;
      if(gap_up > true_range)
         true_range = gap_up;
      if(gap_down > true_range)
         true_range = gap_down;
      sum = sum + true_range;
     }
   value = sum / period;
   return MathIsValidNumber(value) && value > 0.0;
  }

//+------------------------------------------------------------------+
//| Highest High over `count` closed bars STRICTLY OLDER than the bar  |
//| under evaluation, i.e. shifts 2 .. count+1. Shift 1 -- the bar whose|
//| close is the breakout candidate -- is excluded, so the comparison   |
//| is strict and never against the bar itself.                        |
//+------------------------------------------------------------------+
bool ChannelHigh(const int count, double &value)
  {
   const int index = iHighest(_Symbol, PERIOD_H1, MODE_HIGH, count, 2);
   if(index < 2)
      return false;
   const double level = iHigh(_Symbol, PERIOD_H1, index);
   if(!MathIsValidNumber(level) || level <= 0.0)
      return false;
   value = level;
   return true;
  }

//+------------------------------------------------------------------+
//| Lowest Low over the same shift range as ChannelHigh() above.       |
//+------------------------------------------------------------------+
bool ChannelLow(const int count, double &value)
  {
   const int index = iLowest(_Symbol, PERIOD_H1, MODE_LOW, count, 2);
   if(index < 2)
      return false;
   const double level = iLow(_Symbol, PERIOD_H1, index);
   if(!MathIsValidNumber(level) || level <= 0.0)
      return false;
   value = level;
   return true;
  }

void OnTick()
  {
   //--- Closed-bar discipline: one decision per completed H1 bar, and the
   //--- forming bar (shift 0) is never read for a rule input.
   if(!Context_IsNewBar(g_ctx))
      return;

   const datetime evaluated_bar = iTime(_Symbol, PERIOD_H1, 1);
   const double closed_close = iClose(_Symbol, PERIOD_H1, 1);
   if(evaluated_bar == 0 || !MathIsValidNumber(closed_close) || closed_close <= 0.0)
      return;

   double sma_buffer[];
   ArraySetAsSeries(sma_buffer, true);
   if(CopyBuffer(g_sma_handle, 0, 1, 1, sma_buffer) < 1)
      return;
   const double sma_value = sma_buffer[0];
   if(!MathIsValidNumber(sma_value) || sma_value <= 0.0)
      return;

   double entry_channel = 0.0;
   double exit_channel = 0.0;
   double atr_value = 0.0;
   if(!ChannelHigh(InpEntryChannelBars, entry_channel))
      return;
   if(!ChannelLow(InpExitChannelBars, exit_channel))
      return;
   if(!AtrSimpleMean(InpAtrPeriod, atr_value))
      return;

   //--- The state the decision is taken against, read BEFORE any action.
   const int own_before = Ownership_CountOwn(g_ctx);
   const bool state_flat = own_before == 0;
   const bool state_holding = own_before > 0;

   const bool breakout = closed_close > entry_channel;
   const bool above_mean = closed_close > sma_value;
   const bool exit_channel_breach = closed_close < exit_channel;

   //--- Exit first, in the order the confirmed interpretation puts it. A
   //--- release taken on this bar is never re-entered on the same bar,
   //--- because an entry needs state_flat, which this block cannot change.
   bool release_blocked = false;
   if(state_holding && exit_channel_breach)
     {
      const int closed_now = Trade_CloseAllOwn(g_ctx);
      if(closed_now < 1)
         release_blocked = true;
     }

   //--- Entry: only from flat, only on a strict breakout above a strict mean.
   bool sizing_ok = false;
   bool long_signal = false;
   double order_lot = 0.0;
   double order_stop = 0.0;
   if(state_flat && breakout && above_mean)
     {
      const double point = SymbolInfoDouble(_Symbol, SYMBOL_POINT);
      const double ask = SymbolInfoDouble(_Symbol, SYMBOL_ASK);
      if(MathIsValidNumber(point) && point > 0.0
         && MathIsValidNumber(ask) && ask > 0.0)
        {
         //--- The stop is anchored to the CLOSED bar's close and widened by
         //--- the declared ATR multiple; sizing measures Ask to that stop so
         //--- the cash risk is what the fill actually risks.
         const int digits = (int)SymbolInfoInteger(_Symbol, SYMBOL_DIGITS);
         const double stop_level = NormalizeDouble(closed_close - (InpStopAtrMultiple * atr_value), digits);
         const double stop_distance = ask - stop_level;
         if(MathIsValidNumber(stop_level) && stop_level > 0.0 && stop_distance > 0.0)
           {
            const double stop_points = stop_distance / point;
            const double sized_lot = Risk_LotForCashRisk(g_ctx, InpRiskPerTrade, stop_points,
                                                         DESIGN_MIN_LOT, DESIGN_MAX_LOT);
            if(sized_lot > 0.0)
              {
               sizing_ok = true;
               long_signal = true;
               order_lot = sized_lot;
               order_stop = stop_level;
              }
           }
        }
     }

   //--- Act on the decision. Trade_OpenLong() refuses a non-positive volume
   //--- and refuses a position past ctx.max_positions; its return is consumed
   //--- so a refusal cannot be mistaken for an open trade. The recorded signal
   //--- is the DECISION, which stays true whether or not the broker accepted.
   if(long_signal)
     {
      if(!Trade_OpenLong(g_ctx, order_lot, order_stop, 0.0))
        {
         order_lot = 0.0;
         order_stop = 0.0;
        }
     }

   //--- Telemetry AFTER the actions. `own_count` is the position table as it
   //--- stands when this line is written; `state_flat`/`state_holding` are the
   //--- state evaluated above, and `exit` reports whether a release had
   //--- already happened by this moment -- never "no release on this bar".
   const int own_now = Ownership_CountOwn(g_ctx);
   const bool exit_occurred = state_holding && own_now < own_before;

   Signal_Log(g_ctx, "SIGNAL_EVAL",
              StringFormat("bar_time=%s;shift=1;signal=%s;own_count=%d;max_positions=%d;"
                           "lot=%.2f;state_flat=%.1f;state_holding=%.1f;"
                           "condition_breakout=%.1f;condition_above_sma=%.1f;"
                           "condition_sizing_ok=%.1f;condition_exit_channel=%.1f;"
                           "condition_release_blocked=%.1f;exit=%d",
                           TimeToString(evaluated_bar, TIME_DATE | TIME_MINUTES),
                           long_signal ? "long" : "none",
                           own_now, g_ctx.max_positions, order_lot,
                           state_flat ? 1.0 : 0.0,
                           state_holding ? 1.0 : 0.0,
                           breakout ? 1.0 : 0.0,
                           above_mean ? 1.0 : 0.0,
                           sizing_ok ? 1.0 : 0.0,
                           exit_channel_breach ? 1.0 : 0.0,
                           release_blocked ? 1.0 : 0.0,
                           exit_occurred ? 1 : 0));
  }
//+------------------------------------------------------------------+
