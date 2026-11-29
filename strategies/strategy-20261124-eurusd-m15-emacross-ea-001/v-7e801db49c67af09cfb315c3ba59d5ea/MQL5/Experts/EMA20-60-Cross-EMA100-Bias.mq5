#property strict
#include "../Include/RTB/StrategyContext.mqh"
#include "../Include/RTB/PositionOwnership.mqh"
#include "../Include/RTB/RiskSizing.mqh"
#include "../Include/RTB/TradeManagement.mqh"
#include "../Include/RTB/SignalLogger.mqh"

// EMA20/60 cross with EMA100 bias (emacross-ema100-bias), revision 1.
// Chart symbol, timeframe and evaluation window agnostic.
// Evaluated once per new chart bar on closed bars 1 (signal) and 2 (previous).
// BUY: EMA(ema_fast)[2] <= EMA(ema_slow)[2] and EMA(ema_fast)[1] > EMA(ema_slow)[1],
// Close[1] > EMA(ema_bias)[1], ADX(adx_period)[1] >= adx_min and
// ATR(atr_period)[1] / ATR(atr_long_period)[1] <= atr_ratio_max_x10 / 10.
// SL = Close[1] - sl_atr_x10/10 ATR[1]; TP = Close[1] + rr_x10/10 * sl_atr_x10/10 ATR[1].
// SELL symmetric. One position at a time, cooldown_bars bars after each entry,
// exits only by SL/TP (no cross-back exit). Lot sized from the dispatch quote
// (Ask - SL for BUY, SL - Bid for SELL) for InpRiskPerTrade. Costs, gaps and
// slippage can exceed the projected risk.

// RTB_DEPENDENCY EMAFAST PERIOD_CURRENT g_ema_fast 0 1 2
// RTB_DEPENDENCY EMASLOW PERIOD_CURRENT g_ema_slow 0 1 2
// RTB_DEPENDENCY EMABIAS PERIOD_CURRENT g_ema_bias 0 1 1
// RTB_DEPENDENCY ADX PERIOD_CURRENT g_adx 0 1 1
// RTB_DEPENDENCY ATR PERIOD_CURRENT g_atr 0 1 1
// RTB_DEPENDENCY ATRLONG PERIOD_CURRENT g_atr_long 0 1 1

input long InpMagicNumber = 2026112431;
input int InpMaxPositions = 1;
input double InpRiskPerTrade = 50.0;
input double InpFixedLot = 0.0;
input bool InpDiagnosticMode = false;
input int ema_fast = 20;
input int ema_slow = 60;
input int ema_bias = 100;
input int adx_period = 14;
input int adx_min = 20;
input int atr_period = 14;
input int atr_long_period = 100;
input int atr_ratio_max_x10 = 18;
input int sl_atr_x10 = 20;
input int rr_x10 = 15;
input int cooldown_bars = 12;

SStrategyContext g_ctx;
int g_ema_fast = INVALID_HANDLE;
int g_ema_slow = INVALID_HANDLE;
int g_ema_bias = INVALID_HANDLE;
int g_adx = INVALID_HANDLE;
int g_atr = INVALID_HANDLE;
int g_atr_long = INVALID_HANDLE;
bool g_uncertain = false;
int g_bars_since_entry = 1000000;

int OnInit()
  {
   if(InpMaxPositions != 1 || InpFixedLot != 0.0 || !MathIsValidNumber(InpRiskPerTrade) || InpRiskPerTrade <= 0.0 || InpRiskPerTrade > 50.0)
      return INIT_PARAMETERS_INCORRECT;
   if(ema_fast < 2 || ema_fast > 500 || ema_slow <= ema_fast || ema_slow > 1000 || ema_bias < 2 || ema_bias > 1000
      || adx_period < 2 || adx_period > 200 || adx_min < 0 || adx_min > 100
      || atr_period < 2 || atr_period > 500 || atr_long_period < 2 || atr_long_period > 1000
      || atr_ratio_max_x10 < 1 || atr_ratio_max_x10 > 200 || sl_atr_x10 < 1 || sl_atr_x10 > 200
      || rr_x10 < 1 || rr_x10 > 200 || cooldown_bars < 0 || cooldown_bars > 1000)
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
   g_adx = iADX(_Symbol, _Period, adx_period);
   if(g_adx == INVALID_HANDLE) return INIT_FAILED;
   g_atr = iATR(_Symbol, _Period, atr_period);
   if(g_atr == INVALID_HANDLE) return INIT_FAILED;
   g_atr_long = iATR(_Symbol, _Period, atr_long_period);
   if(g_atr_long == INVALID_HANDLE) return INIT_FAILED;
   return INIT_SUCCEEDED;
  }

void OnDeinit(const int reason)
  {
   if(g_ema_fast != INVALID_HANDLE) IndicatorRelease(g_ema_fast);
   if(g_ema_slow != INVALID_HANDLE) IndicatorRelease(g_ema_slow);
   if(g_ema_bias != INVALID_HANDLE) IndicatorRelease(g_ema_bias);
   if(g_adx != INVALID_HANDLE) IndicatorRelease(g_adx);
   if(g_atr != INVALID_HANDLE) IndicatorRelease(g_atr);
   if(g_atr_long != INVALID_HANDLE) IndicatorRelease(g_atr_long);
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

   MqlRates bars[];
   ArraySetAsSeries(bars, true);
   if(CopyRates(_Symbol, _Period, 1, 1, bars) != 1) return;
   if(!MathIsValidNumber(bars[0].close) || bars[0].close <= 0.0) return;

   double fast[];
   ArraySetAsSeries(fast, true);
   if(CopyBuffer(g_ema_fast, 0, 1, 2, fast) != 2) return;
   double slow[];
   ArraySetAsSeries(slow, true);
   if(CopyBuffer(g_ema_slow, 0, 1, 2, slow) != 2) return;
   double bias[];
   if(CopyBuffer(g_ema_bias, 0, 1, 1, bias) != 1) return;
   double adx[];
   if(CopyBuffer(g_adx, 0, 1, 1, adx) != 1) return;
   double atr[];
   if(CopyBuffer(g_atr, 0, 1, 1, atr) != 1) return;
   double atr_long[];
   if(CopyBuffer(g_atr_long, 0, 1, 1, atr_long) != 1) return;
   if(!MathIsValidNumber(fast[0]) || !MathIsValidNumber(fast[1]) || !MathIsValidNumber(slow[0]) || !MathIsValidNumber(slow[1])
      || !MathIsValidNumber(bias[0]) || !MathIsValidNumber(adx[0]) || !MathIsValidNumber(atr[0]) || !MathIsValidNumber(atr_long[0])
      || fast[0] <= 0.0 || slow[0] <= 0.0 || bias[0] <= 0.0 || atr[0] <= 0.0 || atr_long[0] <= 0.0)
      return;

   // index 0 is closed bar [1] (signal), index 1 is closed bar [2] (previous).
   double close1 = bars[0].close;
   bool cross_up = fast[1] <= slow[1] && fast[0] > slow[0];
   bool cross_dn = fast[1] >= slow[1] && fast[0] < slow[0];
   bool bias_up = close1 > bias[0];
   bool bias_dn = close1 < bias[0];
   bool adx_ok = adx[0] >= adx_min;
   bool ratio_ok = atr[0] / atr_long[0] <= atr_ratio_max_x10 / 10.0;
   bool long_setup = cross_up && bias_up && adx_ok && ratio_ok;
   bool short_setup = cross_dn && bias_dn && adx_ok && ratio_ok;

   int own = 0, pending = 0;
   if(!Trade_ReadOwnBook(g_ctx, own, pending) || own > 1) { g_uncertain = true; return; }
   bool cooldown_ok = g_bars_since_entry >= cooldown_bars;
   bool can_trade = own == 0 && pending == 0 && cooldown_ok && !Trade_IsBlocked();

   double stop = sl_atr_x10 / 10.0 * atr[0];
   double long_sl = OnGrid(close1 - stop);
   double long_tp = OnGrid(close1 + rr_x10 / 10.0 * stop);
   double short_sl = OnGrid(close1 + stop);
   double short_tp = OnGrid(close1 - rr_x10 / 10.0 * stop);
   double long_dist = (tick.ask - long_sl) / _Point;
   double short_dist = (short_sl - tick.bid) / _Point;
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

   Signal_Log(g_ctx, "SIGNAL_EVAL", StringFormat("bar_time=%s;shift=1;signal=%s;own_count=%d;max_positions=%d;lot=%.8f;cross_up=%d;cross_dn=%d;bias_up=%d;bias_dn=%d;adx_ok=%d;ratio_ok=%d;long_setup=%d;short_setup=%d;cooldown_ok=%d;can_trade=%d;sl_ok=%d;risk_ok=%d",
              TimeToString(bars[0].time, TIME_DATE | TIME_SECONDS), signal, own, InpMaxPositions, signal == "none" ? 0.0 : lot,
              cross_up ? 1 : 0, cross_dn ? 1 : 0, bias_up ? 1 : 0, bias_dn ? 1 : 0, adx_ok ? 1 : 0, ratio_ok ? 1 : 0,
              long_setup ? 1 : 0, short_setup ? 1 : 0, cooldown_ok ? 1 : 0, can_trade ? 1 : 0, sl_ok ? 1 : 0, risk_ok ? 1 : 0));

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
