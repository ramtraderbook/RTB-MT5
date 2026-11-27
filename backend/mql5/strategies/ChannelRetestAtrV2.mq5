#property strict
#include "../Include/RTB/StrategyContext.mqh"
#include "../Include/RTB/PositionOwnership.mqh"
#include "../Include/RTB/RiskSizing.mqh"
#include "../Include/RTB/TradeManagement.mqh"
#include "../Include/RTB/SignalLogger.mqh"

// EA05 channel breakout + support/resistance retest (channel-retest-atr), revision 2.
// Chart symbol, timeframe and evaluation window agnostic.
// Evaluated once per new chart bar on closed bars (series shift 1 = bar i = signal bar).
// BUY: a breakout bar j = i-k, k in [2, retest_wait] (smallest k first), with
//   Close[j] > L = max(High of the channel_bars bars before j);
//   every Close of bars j+1..i >= L (no close below the broken level);
//   min Low of bars j+1..i-1 <= L + retest_tol_x10/10 * ATR[i] (retest contact, wick below allowed);
//   bar i bullish (Close[i] > Open[i]) and Close[i] > High[i-1].
// SELL mirrored (Close[j] < min Low of channel_bars prior bars, closes <= L,
//   max High of j+1..i-1 >= L - tol*ATR[i], bar i bearish and Close[i] < Low[i-1]).
// Excluded regime: VOLATILE only (ATR[i] > vol_ratio_x10/10 * mean(ATR over 100 closed bars)).
// Market entry at the open of the next bar. SL = min Low(j+1..i) - sl_buffer_x10/10 * ATR[i]
// (SELL: max High + buffer); TP = entry +/- rr_x10/10 * |entry - SL|. Exits only by SL/TP.
// One position at a time, cooldown_bars bars after each entry.
// Lot sized from the dispatch quote for InpRiskPerTrade. Costs, gaps and slippage can exceed it.

// RTB_DEPENDENCY ATR PERIOD_CURRENT g_atr 0 1 100

input long InpMagicNumber = 2026112601;
input int InpMaxPositions = 1;
input double InpRiskPerTrade = 50.0;
input double InpFixedLot = 0.0;
input bool InpDiagnosticMode = false;
input int channel_bars = 32;
input int retest_wait = 10;
input int retest_tol_x10 = 3;
input int sl_buffer_x10 = 2;
input int rr_x10 = 20;
input int cooldown_bars = 10;
input int atr_period = 14;
input int vol_ratio_x10 = 20;

SStrategyContext g_ctx;
int g_atr = INVALID_HANDLE;
bool g_uncertain = false;
int g_bars_since_entry = 1000000;

int OnInit()
  {
   if(InpMaxPositions != 1 || InpFixedLot != 0.0 || !MathIsValidNumber(InpRiskPerTrade) || InpRiskPerTrade <= 0.0 || InpRiskPerTrade > 50.0)
      return INIT_PARAMETERS_INCORRECT;
   if(channel_bars < 2 || channel_bars > 500 || retest_wait < 2 || retest_wait > 100 || retest_tol_x10 < 0 || retest_tol_x10 > 50
      || sl_buffer_x10 < 0 || sl_buffer_x10 > 50 || rr_x10 < 1 || rr_x10 > 200 || cooldown_bars < 0 || cooldown_bars > 1000
      || atr_period < 2 || atr_period > 500 || vol_ratio_x10 < 1 || vol_ratio_x10 > 200)
      return INIT_PARAMETERS_INCORRECT;
   if(PeriodSeconds(_Period) <= 0)
      return INIT_PARAMETERS_INCORRECT;
   if(!Context_Init(g_ctx, InpMagicNumber, _Symbol, _Period, InpMaxPositions, InpDiagnosticMode))
      return INIT_FAILED;
   g_atr = iATR(_Symbol, _Period, atr_period);
   if(g_atr == INVALID_HANDLE) return INIT_FAILED;
   return INIT_SUCCEEDED;
  }

void OnDeinit(const int reason)
  {
   if(g_atr != INVALID_HANDLE) IndicatorRelease(g_atr);
  }

double OnGrid(const double price)
  {
   double tick_size = SymbolInfoDouble(_Symbol, SYMBOL_TRADE_TICK_SIZE);
   if(!MathIsValidNumber(tick_size) || tick_size <= 0.0)
      tick_size = _Point;
   return NormalizeDouble(MathRound(price / tick_size) * tick_size, _Digits);
  }

void OnTick()
  {
   MqlTick tick;
   if(!SymbolInfoTick(_Symbol, tick) || tick.time <= 0 || !MathIsValidNumber(tick.bid) || !MathIsValidNumber(tick.ask) || tick.bid <= 0.0 || tick.ask < tick.bid)
      return;
   if(_Point <= 0.0 || g_uncertain) return;
   if(!Context_IsNewBar(g_ctx)) return;
   if(g_bars_since_entry < 1000000) g_bars_since_entry++;

   // Closed bars: index 0 = bar i (shift 1); index k = bar j = i-k; channel of j = indexes k+1..k+channel_bars.
   int count = retest_wait + channel_bars + 1;
   MqlRates bars[];
   ArraySetAsSeries(bars, true);
   if(CopyRates(_Symbol, _Period, 1, count, bars) != count) return;
   for(int b = 0; b < count; b++)
      if(!MathIsValidNumber(bars[b].close) || !MathIsValidNumber(bars[b].open) || !MathIsValidNumber(bars[b].high) || !MathIsValidNumber(bars[b].low)
         || bars[b].low <= 0.0 || bars[b].high < bars[b].low)
         return;

   double atr[];
   ArraySetAsSeries(atr, true);
   if(CopyBuffer(g_atr, 0, 1, 100, atr) != 100) return;
   double atr_sum = 0.0;
   for(int a = 0; a < 100; a++)
     {
      if(!MathIsValidNumber(atr[a]) || atr[a] <= 0.0) return;
      atr_sum += atr[a];
     }
   double atr_mean = atr_sum / 100.0;
   double atr_i = atr[0];
   double tol = retest_tol_x10 / 10.0 * atr_i;

   int needed = MathMax(atr_period + 100, count) + 10;
   bool warmup_ok = Bars(_Symbol, _Period) >= needed;
   bool volatile_regime = atr_i > vol_ratio_x10 / 10.0 * atr_mean;

   // BUY: most recent breakout j satisfying hold + retest.
   int k_long = 0;
   double level_long = 0.0, min_low = 0.0;
   bool any_break_long = false;
   for(int k = 2; k <= retest_wait && k_long == 0; k++)
     {
      double hh = bars[k + 1].high;
      for(int c = k + 2; c <= k + channel_bars; c++)
         if(bars[c].high > hh) hh = bars[c].high;
      if(!(bars[k].close > hh)) continue;
      any_break_long = true;
      bool held = true;
      double lo = bars[0].low;
      bool earlier_touch = false;
      for(int m = 0; m < k; m++)
        {
         if(m > 0 && bars[m].low <= hh + tol) earlier_touch = true;
         if(bars[m].close < hh) held = false;
         if(bars[m].low < lo) lo = bars[m].low;
        }
      if(held && earlier_touch)
        {
         k_long = k;
         level_long = hh;
         min_low = lo;
        }
     }
   // SELL mirrored.
   int k_short = 0;
   double level_short = 0.0, max_high = 0.0;
   bool any_break_short = false;
   for(int k = 2; k <= retest_wait && k_short == 0; k++)
     {
      double ll = bars[k + 1].low;
      for(int c = k + 2; c <= k + channel_bars; c++)
         if(bars[c].low < ll) ll = bars[c].low;
      if(!(bars[k].close < ll)) continue;
      any_break_short = true;
      bool held = true;
      double hi = bars[0].high;
      bool earlier_touch = false;
      for(int m = 0; m < k; m++)
        {
         if(m > 0 && bars[m].high >= ll - tol) earlier_touch = true;
         if(bars[m].close > ll) held = false;
         if(bars[m].high > hi) hi = bars[m].high;
        }
      if(held && earlier_touch)
        {
         k_short = k;
         level_short = ll;
         max_high = hi;
        }
     }

   bool retest_long = k_long > 0;
   bool retest_short = k_short > 0;
   bool trigger_long = bars[0].close > bars[0].open && bars[0].close > bars[1].high;
   bool trigger_short = bars[0].close < bars[0].open && bars[0].close < bars[1].low;
   bool long_setup = warmup_ok && !volatile_regime && retest_long && trigger_long;
   bool short_setup = warmup_ok && !volatile_regime && retest_short && trigger_short;

   int own = 0, pending = 0;
   if(!Trade_ReadOwnBook(g_ctx, own, pending) || own > 1) { g_uncertain = true; return; }
   bool cooldown_ok = g_bars_since_entry >= cooldown_bars;
   bool can_trade = own == 0 && pending == 0 && cooldown_ok && !Trade_IsBlocked();

   double buffer = sl_buffer_x10 / 10.0 * atr_i;
   double long_sl = OnGrid(min_low - buffer);
   double short_sl = OnGrid(max_high + buffer);
   double long_risk = tick.ask - long_sl;
   double short_risk = short_sl - tick.bid;
   double long_tp = OnGrid(tick.ask + rr_x10 / 10.0 * long_risk);
   double short_tp = OnGrid(tick.bid - rr_x10 / 10.0 * short_risk);
   double long_dist = long_risk / _Point;
   double short_dist = short_risk / _Point;
   bool sl_ok = false;
   double lot = 0.0;
   if(long_setup)
     {
      sl_ok = long_sl > 0.0 && long_sl < tick.bid && long_dist > 0.0 && long_tp > tick.ask;
      if(sl_ok && can_trade) lot = Risk_LotForCashRisk(g_ctx, InpRiskPerTrade, long_dist);
     }
   else if(short_setup)
     {
      sl_ok = short_sl > tick.ask && short_dist > 0.0 && short_tp > 0.0 && short_tp < tick.bid;
      if(sl_ok && can_trade) lot = Risk_LotForCashRisk(g_ctx, InpRiskPerTrade, short_dist);
     }
   bool risk_ok = sl_ok && can_trade && MathIsValidNumber(lot) && lot > 0.0;
   string signal = long_setup && risk_ok ? "long" : (short_setup && risk_ok ? "short" : "none");

   Signal_Log(g_ctx, "SIGNAL_EVAL", StringFormat("bar_time=%s;shift=1;signal=%s;own_count=%d;max_positions=%d;lot=%.8f;warmup_ok=%d;volatile=%d;break_long=%d;break_short=%d;retest_long=%d;retest_short=%d;trigger_long=%d;trigger_short=%d;long_setup=%d;short_setup=%d;k_long=%d;k_short=%d;cooldown_ok=%d;can_trade=%d;sl_ok=%d;risk_ok=%d",
              TimeToString(bars[0].time, TIME_DATE | TIME_SECONDS), signal, own, InpMaxPositions, signal == "none" ? 0.0 : lot,
              warmup_ok ? 1 : 0, volatile_regime ? 1 : 0, any_break_long ? 1 : 0, any_break_short ? 1 : 0,
              retest_long ? 1 : 0, retest_short ? 1 : 0, trigger_long ? 1 : 0, trigger_short ? 1 : 0,
              long_setup ? 1 : 0, short_setup ? 1 : 0, k_long, k_short,
              cooldown_ok ? 1 : 0, can_trade ? 1 : 0, sl_ok ? 1 : 0, risk_ok ? 1 : 0));

   if(signal == "long")
     {
      const ENUM_TRADE_MARKET_RESULT result = Trade_OpenLongChecked(g_ctx, lot, long_sl, long_tp);
      if(result == TRADE_MARKET_UNCERTAIN || result == TRADE_MARKET_REFUSED_BLOCKED)
         g_uncertain = true;
      if(result == TRADE_MARKET_FILLED)
         g_bars_since_entry = 0;
      return;
     }
   if(signal == "short")
     {
      const ENUM_TRADE_MARKET_RESULT sresult = Trade_OpenShortChecked(g_ctx, lot, short_sl, short_tp);
      if(sresult == TRADE_MARKET_UNCERTAIN || sresult == TRADE_MARKET_REFUSED_BLOCKED)
         g_uncertain = true;
      if(sresult == TRADE_MARKET_FILLED)
         g_bars_since_entry = 0;
      return;
     }
  }
