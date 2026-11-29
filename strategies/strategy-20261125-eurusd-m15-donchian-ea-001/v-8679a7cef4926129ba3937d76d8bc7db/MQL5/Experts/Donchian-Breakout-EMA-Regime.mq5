#property strict
#include "../Include/RTB/StrategyContext.mqh"
#include "../Include/RTB/PositionOwnership.mqh"
#include "../Include/RTB/RiskSizing.mqh"
#include "../Include/RTB/TradeManagement.mqh"
#include "../Include/RTB/SignalLogger.mqh"

// Donchian breakout with EMA bias and regime filter (donchian-breakout-ema-regime), revision 1.
// Chart symbol, timeframe and evaluation window agnostic.
// Evaluated once per new chart bar on closed bars (1 = signal bar).
// Channel: HH = max(High[2..channel_bars+1]), LL = min(Low[2..channel_bars+1]) (signal bar excluded).
// BUY: Close[1] > HH and Close[1] > EMA(ema_period)[1]; SELL: Close[1] < LL and Close[1] < EMA[1].
// Excluded regimes: RANGING (ADX(adx_period)[1] < adx_min) and
// VOLATILE (ATR[1] > vol_ratio_x10/10 * mean(ATR[1..100])).
// Market entry at the open of the next bar. SL = Close[1] -/+ atr_stop_x10/10 * ATR[1];
// TP = entry +/- rr_x10/10 * |entry - SL|. Exits only by SL/TP.
// One position at a time, cooldown_bars bars after each entry.
// Lot sized from the dispatch quote for InpRiskPerTrade. Costs, gaps and slippage can exceed it.

// RTB_DEPENDENCY EMA PERIOD_CURRENT g_ema 0 1 1
// RTB_DEPENDENCY ATR PERIOD_CURRENT g_atr 0 1 100
// RTB_DEPENDENCY ADX PERIOD_CURRENT g_adx 0 1 1

input long InpMagicNumber = 2026112551;
input int InpMaxPositions = 1;
input double InpRiskPerTrade = 50.0;
input double InpFixedLot = 0.0;
input bool InpDiagnosticMode = false;
input int channel_bars = 32;
input int ema_period = 100;
input int atr_period = 14;
input int atr_stop_x10 = 18;
input int rr_x10 = 15;
input int cooldown_bars = 16;
input int adx_period = 14;
input int adx_min = 20;
input int vol_ratio_x10 = 20;

SStrategyContext g_ctx;
int g_ema = INVALID_HANDLE;
int g_atr = INVALID_HANDLE;
int g_adx = INVALID_HANDLE;
bool g_uncertain = false;
int g_bars_since_entry = 1000000;

int OnInit()
  {
   if(InpMaxPositions != 1 || InpFixedLot != 0.0 || !MathIsValidNumber(InpRiskPerTrade) || InpRiskPerTrade <= 0.0 || InpRiskPerTrade > 50.0)
      return INIT_PARAMETERS_INCORRECT;
   if(channel_bars < 2 || channel_bars > 500 || ema_period < 2 || ema_period > 1000 || atr_period < 2 || atr_period > 500
      || atr_stop_x10 < 1 || atr_stop_x10 > 200 || rr_x10 < 1 || rr_x10 > 200 || cooldown_bars < 0 || cooldown_bars > 1000
      || adx_period < 2 || adx_period > 500 || adx_min < 0 || adx_min > 100 || vol_ratio_x10 < 1 || vol_ratio_x10 > 200)
      return INIT_PARAMETERS_INCORRECT;
   if(PeriodSeconds(_Period) <= 0)
      return INIT_PARAMETERS_INCORRECT;
   if(!Context_Init(g_ctx, InpMagicNumber, _Symbol, _Period, InpMaxPositions, InpDiagnosticMode))
      return INIT_FAILED;
   g_ema = iMA(_Symbol, _Period, ema_period, 0, MODE_EMA, PRICE_CLOSE);
   if(g_ema == INVALID_HANDLE) return INIT_FAILED;
   g_atr = iATR(_Symbol, _Period, atr_period);
   if(g_atr == INVALID_HANDLE) return INIT_FAILED;
   g_adx = iADX(_Symbol, _Period, adx_period);
   if(g_adx == INVALID_HANDLE) return INIT_FAILED;
   return INIT_SUCCEEDED;
  }

void OnDeinit(const int reason)
  {
   if(g_ema != INVALID_HANDLE) IndicatorRelease(g_ema);
   if(g_atr != INVALID_HANDLE) IndicatorRelease(g_atr);
   if(g_adx != INVALID_HANDLE) IndicatorRelease(g_adx);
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

   // Closed bars 1..channel_bars+1 (index 0 = bar 1 = signal bar).
   int count = channel_bars + 1;
   MqlRates bars[];
   ArraySetAsSeries(bars, true);
   if(CopyRates(_Symbol, _Period, 1, count, bars) != count) return;
   for(int k = 0; k < count; k++)
      if(!MathIsValidNumber(bars[k].close) || !MathIsValidNumber(bars[k].high) || !MathIsValidNumber(bars[k].low)
         || bars[k].low <= 0.0 || bars[k].high < bars[k].low)
         return;

   double ema[];
   if(CopyBuffer(g_ema, 0, 1, 1, ema) != 1) return;
   double atr[];
   ArraySetAsSeries(atr, true);
   if(CopyBuffer(g_atr, 0, 1, 100, atr) != 100) return;
   double adx[];
   if(CopyBuffer(g_adx, 0, 1, 1, adx) != 1) return;
   if(!MathIsValidNumber(ema[0]) || !MathIsValidNumber(adx[0]) || ema[0] <= 0.0 || adx[0] < 0.0)
      return;
   double atr_sum = 0.0;
   for(int a = 0; a < 100; a++)
     {
      if(!MathIsValidNumber(atr[a]) || atr[a] <= 0.0) return;
      atr_sum += atr[a];
     }
   double atr_mean = atr_sum / 100.0;

   int needed = MathMax(MathMax(ema_period * 2, atr_period + 100), MathMax(channel_bars + 1, adx_period * 3)) + 10;
   bool warmup_ok = Bars(_Symbol, _Period) >= needed;
   double close1 = bars[0].close;
   double hh = bars[1].high;
   double ll = bars[1].low;
   for(int c = 2; c < count; c++)
     {
      if(bars[c].high > hh) hh = bars[c].high;
      if(bars[c].low < ll) ll = bars[c].low;
     }
   bool break_long = close1 > hh;
   bool break_short = close1 < ll;
   bool trend_up = close1 > ema[0];
   bool trend_dn = close1 < ema[0];
   bool ranging = adx[0] < adx_min;
   bool volatile_regime = atr[0] > vol_ratio_x10 / 10.0 * atr_mean;
   bool regime_ok = !ranging && !volatile_regime;
   bool long_setup = warmup_ok && break_long && trend_up && regime_ok;
   bool short_setup = warmup_ok && break_short && trend_dn && regime_ok;

   int own = 0, pending = 0;
   if(!Trade_ReadOwnBook(g_ctx, own, pending) || own > 1) { g_uncertain = true; return; }
   bool cooldown_ok = g_bars_since_entry >= cooldown_bars;
   bool can_trade = own == 0 && pending == 0 && cooldown_ok && !Trade_IsBlocked();

   double stop_dist = atr_stop_x10 / 10.0 * atr[0];
   double long_sl = OnGrid(close1 - stop_dist);
   double short_sl = OnGrid(close1 + stop_dist);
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

   Signal_Log(g_ctx, "SIGNAL_EVAL", StringFormat("bar_time=%s;shift=1;signal=%s;own_count=%d;max_positions=%d;lot=%.8f;warmup_ok=%d;break_long=%d;break_short=%d;trend_up=%d;trend_dn=%d;ranging=%d;volatile=%d;regime_ok=%d;long_setup=%d;short_setup=%d;cooldown_ok=%d;can_trade=%d;sl_ok=%d;risk_ok=%d",
              TimeToString(bars[0].time, TIME_DATE | TIME_SECONDS), signal, own, InpMaxPositions, signal == "none" ? 0.0 : lot,
              warmup_ok ? 1 : 0, break_long ? 1 : 0, break_short ? 1 : 0, trend_up ? 1 : 0, trend_dn ? 1 : 0,
              ranging ? 1 : 0, volatile_regime ? 1 : 0, regime_ok ? 1 : 0, long_setup ? 1 : 0, short_setup ? 1 : 0,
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
