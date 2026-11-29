#property strict
#include "../Include/RTB/StrategyContext.mqh"
#include "../Include/RTB/PositionOwnership.mqh"
#include "../Include/RTB/RiskSizing.mqh"
#include "../Include/RTB/TradeManagement.mqh"
#include "../Include/RTB/SignalLogger.mqh"

// EMA21 pullback and previous-candle break (trendpull-ema21-pullback), revision 1 (V0).
// Chart symbol, timeframe and evaluation window agnostic.
// Evaluated once per new chart bar on closed bars (1 = signal bar), only after 210 bars.
// BUY: Close[1] > EMA(ema_bias)[1], EMA(ema_slow)[1] > EMA(ema_bias)[1],
// EMA(ema_slow)[1] > EMA(ema_slow)[6], any Low[1..4] <= EMA(ema_fast)[1] (current EMA,
// V0), Close[1] > High[2] and Close[1] > Open[1].
// SL = min(Low[1..5]) - sl_buffer_atr_x100/100 ATR[1]; risk = Close[1] - SL.
// risk > max_risk_atr_x10/10 ATR -> no trade; risk < min_risk_atr_x10/10 ATR -> SL widened
// to Close[1] - min_risk ATR. TP = Close[1] + rr_x10/10 * risk. SELL symmetric.
// One position at a time, cooldown_bars bars after each entry, exits only by SL/TP.
// Lot sized from the dispatch quote (Ask - SL for BUY, SL - Bid for SELL) for
// InpRiskPerTrade. Costs, gaps and slippage can exceed the projected risk.

// RTB_DEPENDENCY EMAFAST PERIOD_CURRENT g_ema_fast 0 1 1
// RTB_DEPENDENCY EMASLOW PERIOD_CURRENT g_ema_slow 0 1 6
// RTB_DEPENDENCY EMABIAS PERIOD_CURRENT g_ema_bias 0 1 1
// RTB_DEPENDENCY ATR PERIOD_CURRENT g_atr 0 1 1

input long InpMagicNumber = 2026112541;
input int InpMaxPositions = 1;
input double InpRiskPerTrade = 50.0;
input double InpFixedLot = 0.0;
input bool InpDiagnosticMode = false;
input int ema_fast = 21;
input int ema_slow = 50;
input int ema_bias = 200;
input int atr_period = 14;
input int rr_x10 = 20;
input int min_risk_atr_x10 = 8;
input int max_risk_atr_x10 = 35;
input int cooldown_bars = 8;
input int sl_buffer_atr_x100 = 10;

SStrategyContext g_ctx;
int g_ema_fast = INVALID_HANDLE;
int g_ema_slow = INVALID_HANDLE;
int g_ema_bias = INVALID_HANDLE;
int g_atr = INVALID_HANDLE;
bool g_uncertain = false;
int g_bars_since_entry = 1000000;

int OnInit()
  {
   if(InpMaxPositions != 1 || InpFixedLot != 0.0 || !MathIsValidNumber(InpRiskPerTrade) || InpRiskPerTrade <= 0.0 || InpRiskPerTrade > 50.0)
      return INIT_PARAMETERS_INCORRECT;
   if(ema_fast < 2 || ema_fast > 500 || ema_slow < 2 || ema_slow > 1000 || ema_bias < 2 || ema_bias > 1000
      || atr_period < 2 || atr_period > 500 || rr_x10 < 1 || rr_x10 > 200
      || min_risk_atr_x10 < 1 || min_risk_atr_x10 > 200 || max_risk_atr_x10 < min_risk_atr_x10 || max_risk_atr_x10 > 500
      || cooldown_bars < 0 || cooldown_bars > 1000 || sl_buffer_atr_x100 < 0 || sl_buffer_atr_x100 > 1000)
      return INIT_PARAMETERS_INCORRECT;
   if(PeriodSeconds(_Period) <= 0)
      return INIT_PARAMETERS_INCORRECT;
   if(!Context_Init(g_ctx, InpMagicNumber, _Symbol, _Period, InpMaxPositions, InpDiagnosticMode))
      return INIT_FAILED;
   g_ema_fast = iMA(_Symbol, _Period, ema_fast, 0, MODE_EMA, PRICE_CLOSE);
   if(g_ema_fast == INVALID_HANDLE) return INIT_FAILED;
   g_ema_slow = iMA(_Symbol, _Period, ema_slow, 0, MODE_EMA, PRICE_CLOSE);
   if(g_ema_slow == INVALID_HANDLE) return INIT_FAILED;
   g_ema_bias = iMA(_Symbol, _Period, ema_bias, 0, MODE_EMA, PRICE_CLOSE);
   if(g_ema_bias == INVALID_HANDLE) return INIT_FAILED;
   g_atr = iATR(_Symbol, _Period, atr_period);
   if(g_atr == INVALID_HANDLE) return INIT_FAILED;
   return INIT_SUCCEEDED;
  }

void OnDeinit(const int reason)
  {
   if(g_ema_fast != INVALID_HANDLE) IndicatorRelease(g_ema_fast);
   if(g_ema_slow != INVALID_HANDLE) IndicatorRelease(g_ema_slow);
   if(g_ema_bias != INVALID_HANDLE) IndicatorRelease(g_ema_bias);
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

   // Closed bars 1..5 (index 0 = bar 1 = signal bar).
   MqlRates bars[];
   ArraySetAsSeries(bars, true);
   if(CopyRates(_Symbol, _Period, 1, 5, bars) != 5) return;
   for(int k = 0; k < 5; k++)
      if(!MathIsValidNumber(bars[k].close) || !MathIsValidNumber(bars[k].high) || !MathIsValidNumber(bars[k].low)
         || !MathIsValidNumber(bars[k].open) || bars[k].low <= 0.0 || bars[k].high < bars[k].low)
         return;

   double fast[];
   if(CopyBuffer(g_ema_fast, 0, 1, 1, fast) != 1) return;
   double slow[];
   ArraySetAsSeries(slow, true);
   if(CopyBuffer(g_ema_slow, 0, 1, 6, slow) != 6) return;
   double bias[];
   if(CopyBuffer(g_ema_bias, 0, 1, 1, bias) != 1) return;
   double atr[];
   if(CopyBuffer(g_atr, 0, 1, 1, atr) != 1) return;
   if(!MathIsValidNumber(fast[0]) || !MathIsValidNumber(slow[0]) || !MathIsValidNumber(slow[5])
      || !MathIsValidNumber(bias[0]) || !MathIsValidNumber(atr[0])
      || fast[0] <= 0.0 || slow[0] <= 0.0 || slow[5] <= 0.0 || bias[0] <= 0.0 || atr[0] <= 0.0)
      return;

   bool warmup_ok = Bars(_Symbol, _Period) >= 210;
   double close1 = bars[0].close;
   double open1 = bars[0].open;
   bool trend_up = close1 > bias[0] && slow[0] > bias[0];
   bool trend_dn = close1 < bias[0] && slow[0] < bias[0];
   bool slope_up = slow[0] > slow[5];
   bool slope_dn = slow[0] < slow[5];
   bool touch_long = false;
   bool touch_short = false;
   for(int t = 0; t < 4; t++)
     {
      if(bars[t].low <= fast[0]) touch_long = true;
      if(bars[t].high >= fast[0]) touch_short = true;
     }
   bool break_long = close1 > bars[1].high && close1 > open1;
   bool break_short = close1 < bars[1].low && close1 < open1;
   bool long_setup = warmup_ok && trend_up && slope_up && touch_long && break_long;
   bool short_setup = warmup_ok && trend_dn && slope_dn && touch_short && break_short;

   double lowest = bars[0].low;
   double highest = bars[0].high;
   for(int s = 1; s < 5; s++)
     {
      if(bars[s].low < lowest) lowest = bars[s].low;
      if(bars[s].high > highest) highest = bars[s].high;
     }
   double buffer = sl_buffer_atr_x100 / 100.0 * atr[0];
   double min_risk = min_risk_atr_x10 / 10.0 * atr[0];
   double max_risk = max_risk_atr_x10 / 10.0 * atr[0];
   double long_risk = close1 - (lowest - buffer);
   double short_risk = (highest + buffer) - close1;
   bool max_risk_ok_long = long_risk > 0.0 && long_risk <= max_risk;
   bool max_risk_ok_short = short_risk > 0.0 && short_risk <= max_risk;
   bool widened_long = long_risk < min_risk;
   bool widened_short = short_risk < min_risk;
   if(widened_long) long_risk = min_risk;
   if(widened_short) short_risk = min_risk;
   bool min_risk_widened = (long_setup && widened_long) || (short_setup && widened_short);

   int own = 0, pending = 0;
   if(!Trade_ReadOwnBook(g_ctx, own, pending) || own > 1) { g_uncertain = true; return; }
   bool cooldown_ok = g_bars_since_entry >= cooldown_bars;
   bool can_trade = own == 0 && pending == 0 && cooldown_ok && !Trade_IsBlocked();

   double long_sl = OnGrid(close1 - long_risk);
   double long_tp = OnGrid(close1 + rr_x10 / 10.0 * long_risk);
   double short_sl = OnGrid(close1 + short_risk);
   double short_tp = OnGrid(close1 - rr_x10 / 10.0 * short_risk);
   double long_dist = (tick.ask - long_sl) / _Point;
   double short_dist = (short_sl - tick.bid) / _Point;
   bool sl_ok = false;
   double lot = 0.0;
   if(long_setup && max_risk_ok_long)
     {
      sl_ok = long_sl > 0.0 && long_sl < tick.bid && long_dist > 0.0 && long_tp > tick.ask;
      if(sl_ok && can_trade) lot = Risk_LotForCashRisk(g_ctx, InpRiskPerTrade, long_dist);
     }
   else if(short_setup && max_risk_ok_short)
     {
      sl_ok = short_sl > tick.ask && short_dist > 0.0 && short_tp > 0.0 && short_tp < tick.bid;
      if(sl_ok && can_trade) lot = Risk_LotForCashRisk(g_ctx, InpRiskPerTrade, short_dist);
     }
   bool risk_ok = sl_ok && can_trade && MathIsValidNumber(lot) && lot > 0.0;
   string signal = long_setup && max_risk_ok_long && risk_ok ? "long" : (short_setup && max_risk_ok_short && risk_ok ? "short" : "none");

   Signal_Log(g_ctx, "SIGNAL_EVAL", StringFormat("bar_time=%s;shift=1;signal=%s;own_count=%d;max_positions=%d;lot=%.8f;warmup_ok=%d;trend_up=%d;trend_dn=%d;slope_up=%d;slope_dn=%d;touch_long=%d;touch_short=%d;break_long=%d;break_short=%d;long_setup=%d;short_setup=%d;max_risk_ok_long=%d;max_risk_ok_short=%d;min_risk_widened=%d;cooldown_ok=%d;can_trade=%d;sl_ok=%d;risk_ok=%d",
              TimeToString(bars[0].time, TIME_DATE | TIME_SECONDS), signal, own, InpMaxPositions, signal == "none" ? 0.0 : lot,
              warmup_ok ? 1 : 0, trend_up ? 1 : 0, trend_dn ? 1 : 0, slope_up ? 1 : 0, slope_dn ? 1 : 0,
              touch_long ? 1 : 0, touch_short ? 1 : 0, break_long ? 1 : 0, break_short ? 1 : 0,
              long_setup ? 1 : 0, short_setup ? 1 : 0, max_risk_ok_long ? 1 : 0, max_risk_ok_short ? 1 : 0,
              min_risk_widened ? 1 : 0, cooldown_ok ? 1 : 0, can_trade ? 1 : 0, sl_ok ? 1 : 0, risk_ok ? 1 : 0));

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
