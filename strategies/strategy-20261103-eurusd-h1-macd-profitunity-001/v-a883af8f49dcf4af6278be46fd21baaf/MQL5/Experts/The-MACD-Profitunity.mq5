#property strict

// RTB_DEPENDENCY macd_main PERIOD_CURRENT g_macd_handle 0 1 300
// RTB_DEPENDENCY macd_signal PERIOD_CURRENT g_macd_handle 1 1 300
// RTB_DEPENDENCY ao_closed PERIOD_CURRENT g_ao_handle 0 1 300
// RTB_DEPENDENCY ao_previous PERIOD_CURRENT g_ao_handle 0 2 300
// RTB_DEPENDENCY ao_third PERIOD_CURRENT g_ao_handle 0 3 300
#include "../Include/RTB/StrategyContext.mqh"
#include "../Include/RTB/PositionOwnership.mqh"
#include "../Include/RTB/RiskSizing.mqh"
#include "../Include/RTB/TradeManagement.mqh"
#include "../Include/RTB/SignalLogger.mqh"

input long InpMagicNumber = 2026110321;
input int InpMaxPositions = 1;
input double InpRiskPerTrade = 50.0;
input double InpFixedLot = 0.10;
input bool InpDiagnosticMode = false;
input int InpMacdFast = 34;
input int InpMacdSlow = 89;
input int InpMacdSignal = 9;
input int InpFractalLookback = 5;

SStrategyContext g_ctx;
int g_macd_handle = INVALID_HANDLE;
int g_ao_handle = INVALID_HANDLE;
bool g_exit_requested = false;

int OnInit()
  {
   // Special condition: the timeframe is not lower than H1.
   if(PeriodSeconds(_Period) < 3600)
      return INIT_FAILED;
   if(InpMacdFast < 2 || InpMacdSlow <= InpMacdFast || InpMacdSignal < 2
      || InpFractalLookback < 1 || InpFractalLookback > 50
      || !MathIsValidNumber(InpRiskPerTrade) || InpRiskPerTrade <= 0.0)
      return INIT_PARAMETERS_INCORRECT;
   if(!Context_Init(g_ctx, InpMagicNumber, _Symbol, _Period,
                    InpMaxPositions, InpDiagnosticMode))
      return INIT_FAILED;

   g_macd_handle = iMACD(_Symbol, PERIOD_CURRENT, InpMacdFast, InpMacdSlow,
                         InpMacdSignal, PRICE_CLOSE);
   if(g_macd_handle == INVALID_HANDLE)
      return INIT_FAILED;
   g_ao_handle = iAO(_Symbol, PERIOD_CURRENT);
   if(g_ao_handle == INVALID_HANDLE)
      return INIT_FAILED;
   return INIT_SUCCEEDED;
  }

void OnDeinit(const int reason)
  {
   if(g_macd_handle != INVALID_HANDLE)
      IndicatorRelease(g_macd_handle);
   if(g_ao_handle != INVALID_HANDLE)
      IndicatorRelease(g_ao_handle);
  }

void OnTick()
  {
   if(!Context_IsNewBar(g_ctx))
      return;

   int own_positions = 0;
   int own_pending = 0;
   if(!Trade_ReadOwnBook(g_ctx, own_positions, own_pending))
      return;

   // bars[k] is the closed bar at shift k + 1.
   const int bar_count = InpFractalLookback + 4;
   MqlRates bars[];
   double macd_main[];
   double macd_signal[];
   double ao[];
   ArraySetAsSeries(bars, true);
   ArraySetAsSeries(macd_main, true);
   ArraySetAsSeries(macd_signal, true);
   ArraySetAsSeries(ao, true);
   if(CopyRates(_Symbol, _Period, 1, bar_count, bars) != bar_count)
      return;
   if(CopyBuffer(g_macd_handle, 0, 1, 1, macd_main) != 1)
      return;
   if(CopyBuffer(g_macd_handle, 1, 1, 1, macd_signal) != 1)
      return;
   if(CopyBuffer(g_ao_handle, 0, 1, 3, ao) != 3)
      return;
   if(!MathIsValidNumber(macd_main[0]) || !MathIsValidNumber(macd_signal[0])
      || !MathIsValidNumber(ao[0]) || !MathIsValidNumber(ao[1])
      || !MathIsValidNumber(ao[2]))
      return;

   // Bill Williams fractals with the terminal's default Fractals rule: the centre
   // bar is strictly beyond the two newer bars and at least equal to the two older
   // ones. A fractal is confirmed only from shift 3 (two closed bars after it).
   int upper_shift = -1;
   int lower_shift = -1;
   for(int shift = 3; shift <= InpFractalLookback + 2; shift++)
     {
      const int c = shift - 1;
      if(upper_shift < 0
         && bars[c].high > bars[c - 1].high && bars[c].high > bars[c - 2].high
         && bars[c].high >= bars[c + 1].high && bars[c].high >= bars[c + 2].high)
         upper_shift = shift;
      if(lower_shift < 0
         && bars[c].low < bars[c - 1].low && bars[c].low < bars[c - 2].low
         && bars[c].low <= bars[c + 1].low && bars[c].low <= bars[c + 2].low)
         lower_shift = shift;
     }
   const bool lower_recent = lower_shift > 0 && (upper_shift < 0 || lower_shift < upper_shift);
   const bool upper_recent = upper_shift > 0 && (lower_shift < 0 || upper_shift < lower_shift);
   const bool new_upper_fractal = upper_shift == 3;
   const bool new_lower_fractal = lower_shift == 3;

   const bool macd_above_signal = macd_main[0] > macd_signal[0];
   const bool macd_below_signal = macd_main[0] < macd_signal[0];
   const bool macd_bull = macd_above_signal && macd_main[0] > 0.0;
   const bool macd_bear = macd_below_signal && macd_main[0] < 0.0;
   // AO bar colour: green when it rises against the previous bar, red otherwise.
   const bool ao_green_reversal = ao[0] > ao[1] && ao[1] <= ao[2];
   const bool ao_red_reversal = ao[0] < ao[1] && ao[1] >= ao[2];

   const bool buy_setup = lower_recent && macd_bull && ao_green_reversal;
   const bool sell_setup = upper_recent && macd_bear && ao_red_reversal;
   const bool exit_long_signal = new_upper_fractal || (ao_red_reversal && macd_below_signal);
   const bool exit_short_signal = new_lower_fractal || (ao_green_reversal && macd_above_signal);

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
   const bool exit_against = side_known
                             && ((position_side == POSITION_TYPE_BUY && exit_long_signal)
                                 || (position_side == POSITION_TYPE_SELL && exit_short_signal));
   if(exit_against)
      g_exit_requested = true;

   bool exit_done = false;
   bool exit_blocked = false;
   bool entry_flat = flat_book;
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
            entry_flat = remaining_pending == 0;
           }
        }
      if(!exit_done)
        {
         exit_blocked = true;
         entry_flat = false;
        }
     }

   // A full opposite signal on the exit bar reverses the position.
   double lot = 0.0;
   double stop = 0.0;
   bool stops_ok = false;
   bool risk_ok = false;
   string signal = "none";
   if(entry_flat && (buy_setup || sell_setup))
     {
      MqlTick quote;
      const double min_stop = (double)SymbolInfoInteger(_Symbol, SYMBOL_TRADE_STOPS_LEVEL) * _Point;
      if(SymbolInfoTick(_Symbol, quote)
         && MathIsValidNumber(quote.ask) && MathIsValidNumber(quote.bid)
         && quote.ask > 0.0 && quote.bid > 0.0 && quote.ask >= quote.bid
         && MathIsValidNumber(min_stop) && min_stop >= 0.0)
        {
         if(buy_setup)
           {
            stop = bars[lower_shift - 1].low;
            stops_ok = MathIsValidNumber(stop) && stop > 0.0 && quote.bid - stop > min_stop;
            if(stops_ok)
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
            stop = bars[upper_shift - 1].high;
            stops_ok = MathIsValidNumber(stop) && stop - quote.ask > min_stop;
            if(stops_ok)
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
              StringFormat("bar_time=%s;shift=1;signal=%s;own_count=%d;max_positions=%d;lot=%.8f;exit=%d;lower_recent=%d;upper_recent=%d;new_upper_fractal=%d;new_lower_fractal=%d;macd_bull=%d;macd_bear=%d;macd_above_signal=%d;macd_below_signal=%d;ao_green_reversal=%d;ao_red_reversal=%d;buy_setup=%d;sell_setup=%d;exit_long_signal=%d;exit_short_signal=%d;flat_book=%d;entry_flat=%d;stops_ok=%d;risk_ok=%d;had_position=%d;side_known=%d;exit_against=%d;exit_pending=%d;exit_blocked=%d;upper_shift=%d;lower_shift=%d;macd_main=%.10f;macd_signal=%.10f;ao_closed=%.10f;ao_previous=%.10f;ao_third=%.10f",
                           TimeToString(bars[0].time, TIME_DATE | TIME_SECONDS),
                           signal, own_positions, InpMaxPositions, lot, (int)exit_done,
                           (int)lower_recent, (int)upper_recent,
                           (int)new_upper_fractal, (int)new_lower_fractal,
                           (int)macd_bull, (int)macd_bear,
                           (int)macd_above_signal, (int)macd_below_signal,
                           (int)ao_green_reversal, (int)ao_red_reversal,
                           (int)buy_setup, (int)sell_setup,
                           (int)exit_long_signal, (int)exit_short_signal,
                           (int)flat_book, (int)entry_flat, (int)stops_ok, (int)risk_ok,
                           (int)had_position, (int)side_known, (int)exit_against,
                           (int)exit_pending, (int)exit_blocked, upper_shift, lower_shift,
                           macd_main[0], macd_signal[0], ao[0], ao[1], ao[2]));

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
