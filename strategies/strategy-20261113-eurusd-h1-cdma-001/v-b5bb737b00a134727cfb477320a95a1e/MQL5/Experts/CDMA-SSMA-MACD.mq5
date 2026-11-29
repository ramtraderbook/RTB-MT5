#property strict
#include "../Include/RTB/StrategyContext.mqh"
#include "../Include/RTB/PositionOwnership.mqh"
#include "../Include/RTB/RiskSizing.mqh"
#include "../Include/RTB/TradeManagement.mqh"
#include "../Include/RTB/SignalLogger.mqh"

// CDMA (cdma-ssma-macd), revision 1.
// Trend: SMMA(trend_period, close). Slow MACD: EMA(slow_fast) - EMA(slow_slow)
// of close; its balance line is an SMMA(slow_signal) computed here on the slow
// MACD main line. Fast MACD(fast_fast, fast_slow, 1): its sign is the first signal.
// BUY at bar close: fast MACD > 0, slow MACD main crosses its balance line upward
// and close > SMMA(trend); optional zone filter requires slow main > 0. SELL mirror.
// Initial stop sl_pips; lot sized for InpRiskPerTrade price-stop risk; no take
// profit; bar-close trailing at trail_pips once price moved trail_pips in favour.
// A full opposite signal closes the position and opens the reverse. One position.
// Symbol, timeframe and evaluation window agnostic.

// RTB_DEPENDENCY SMMA30 PERIOD_CURRENT g_trend_handle 0 1 1
// RTB_DEPENDENCY MACDSLOW PERIOD_CURRENT g_slow_handle 0 1 300
// RTB_DEPENDENCY MACDFAST PERIOD_CURRENT g_fast_handle 0 1 1

input long InpMagicNumber = 2026111301;
input int InpMaxPositions = 1;
input double InpRiskPerTrade = 50.0;
input double InpFixedLot = 0.0;
input bool InpDiagnosticMode = false;
input int trend_period = 30;
input int slow_fast = 25;
input int slow_slow = 50;
input int slow_signal = 15;
input int fast_fast = 6;
input int fast_slow = 12;
input int require_zone = 0;
input int sl_pips = 30;
input int trail_pips = 15;

const int SLOW_HISTORY = 300;

SStrategyContext g_ctx;
int g_trend_handle = INVALID_HANDLE;
int g_slow_handle = INVALID_HANDLE;
int g_fast_handle = INVALID_HANDLE;
bool g_uncertain = false;

int OnInit()
  {
   if(InpMaxPositions != 1 || InpFixedLot != 0.0 || !MathIsValidNumber(InpRiskPerTrade) || InpRiskPerTrade <= 0.0 || InpRiskPerTrade > 50.0
      || trend_period < 2 || trend_period > 200 || slow_fast < 2 || slow_fast > 200 || slow_slow < 3 || slow_slow > 300
      || slow_fast >= slow_slow || slow_signal < 2 || slow_signal > 100 || fast_fast < 2 || fast_fast > 100
      || fast_slow < 3 || fast_slow > 200 || fast_fast >= fast_slow || require_zone < 0 || require_zone > 1
      || sl_pips < 5 || sl_pips > 100 || trail_pips < 5 || trail_pips > 60)
      return INIT_PARAMETERS_INCORRECT;
   if(!Context_Init(g_ctx, InpMagicNumber, _Symbol, _Period, InpMaxPositions, InpDiagnosticMode))
      return INIT_FAILED;
   g_trend_handle = iMA(_Symbol, _Period, trend_period, 0, MODE_SMMA, PRICE_CLOSE);
   if(g_trend_handle == INVALID_HANDLE)
      return INIT_FAILED;
   g_slow_handle = iMACD(_Symbol, _Period, slow_fast, slow_slow, 9, PRICE_CLOSE);
   if(g_slow_handle == INVALID_HANDLE)
      return INIT_FAILED;
   g_fast_handle = iMACD(_Symbol, _Period, fast_fast, fast_slow, 1, PRICE_CLOSE);
   if(g_fast_handle == INVALID_HANDLE)
      return INIT_FAILED;
   return INIT_SUCCEEDED;
  }

void OnDeinit(const int reason)
  {
   if(g_trend_handle != INVALID_HANDLE)
      IndicatorRelease(g_trend_handle);
   if(g_slow_handle != INVALID_HANDLE)
      IndicatorRelease(g_slow_handle);
   if(g_fast_handle != INVALID_HANDLE)
      IndicatorRelease(g_fast_handle);
  }

double OnGrid(const double price)
  {
   double tick_size = SymbolInfoDouble(_Symbol, SYMBOL_TRADE_TICK_SIZE);
   if(!MathIsValidNumber(tick_size) || tick_size <= 0.0)
      tick_size = _Point;
   return NormalizeDouble(MathRound(price / tick_size) * tick_size, _Digits);
  }

// One pip in points: 10 points on 3/5-digit quotes, otherwise one point.
double PipPoints()
  {
   return (_Digits == 3 || _Digits == 5) ? 10.0 : 1.0;
  }

void OnTick()
  {
   if(!Context_IsNewBar(g_ctx)) return;
   MqlTick tick;
   if(!SymbolInfoTick(_Symbol, tick) || tick.time <= 0 || !MathIsValidNumber(tick.bid) || !MathIsValidNumber(tick.ask) || tick.bid <= 0.0 || tick.ask < tick.bid)
      return;
   if(_Point <= 0.0) return;

   double trend[];
   ArraySetAsSeries(trend, true);
   if(CopyBuffer(g_trend_handle, 0, 1, 1, trend) != 1 || !MathIsValidNumber(trend[0]) || trend[0] <= 0.0) return;
   double fast[];
   ArraySetAsSeries(fast, true);
   if(CopyBuffer(g_fast_handle, 0, 1, 1, fast) != 1 || !MathIsValidNumber(fast[0])) return;
   double slow[];
   ArraySetAsSeries(slow, true);
   if(CopyBuffer(g_slow_handle, 0, 1, SLOW_HISTORY, slow) != SLOW_HISTORY) return;
   for(int i = 0; i < SLOW_HISTORY; i++)
      if(!MathIsValidNumber(slow[i])) return;
   MqlRates bars[];
   ArraySetAsSeries(bars, true);
   if(CopyRates(_Symbol, _Period, 1, 1, bars) != 1 || !MathIsValidNumber(bars[0].close) || bars[0].close <= 0.0) return;

   // SMMA(slow_signal) of the slow MACD main line, seeded with the SMA of the
   // oldest slow_signal values of the copied window and rolled forward to bar [1].
   double seed = 0.0;
   for(int i = SLOW_HISTORY - 1; i > SLOW_HISTORY - 1 - slow_signal; i--)
      seed += slow[i];
   double signal_line = seed / slow_signal;
   double signal_prev = signal_line;
   for(int i = SLOW_HISTORY - 1 - slow_signal; i >= 0; i--)
     {
      signal_prev = signal_line;
      signal_line = (signal_line * (slow_signal - 1) + slow[i]) / slow_signal;
     }

   bool fast_pos = fast[0] > 0.0;
   bool fast_neg = fast[0] < 0.0;
   bool slow_cross_up = slow[1] <= signal_prev && slow[0] > signal_line;
   bool slow_cross_down = slow[1] >= signal_prev && slow[0] < signal_line;
   bool trend_up = bars[0].close > trend[0];
   bool trend_down = bars[0].close < trend[0];
   bool zone_long = require_zone == 0 || slow[0] > 0.0;
   bool zone_short = require_zone == 0 || slow[0] < 0.0;
   bool long_setup = fast_pos && slow_cross_up && trend_up && zone_long;
   bool short_setup = fast_neg && slow_cross_down && trend_down && zone_short;

   int own = 0, pending = 0;
   if(!Trade_ReadOwnBook(g_ctx, own, pending) || own > 1) { g_uncertain = true; return; }
   bool held_long = false, held_short = false;
   STradeStopSnapshot snap;
   if(own == 1)
     {
      if(!Trade_ReadOwnStopAt(g_ctx, 0, snap)) { g_uncertain = true; return; }
      held_long = snap.side == POSITION_TYPE_BUY;
      held_short = snap.side == POSITION_TYPE_SELL;
     }

   double pip = PipPoints() * _Point;
   double stop_dist = sl_pips * pip;
   double long_sl = OnGrid(tick.ask - stop_dist);
   double short_sl = OnGrid(tick.bid + stop_dist);
   double long_dist = (tick.ask - long_sl) / _Point;
   double short_dist = (short_sl - tick.bid) / _Point;
   bool can_long = !held_long && pending == 0 && !g_uncertain && !Trade_IsBlocked();
   bool can_short = !held_short && pending == 0 && !g_uncertain && !Trade_IsBlocked();
   bool want_long = long_setup && can_long && long_sl > 0.0 && long_sl < tick.bid && long_dist > 0.0;
   bool want_short = short_setup && can_short && short_sl > tick.ask && short_dist > 0.0;
   double lot = want_long ? Risk_LotForCashRisk(g_ctx, InpRiskPerTrade, long_dist) : (want_short ? Risk_LotForCashRisk(g_ctx, InpRiskPerTrade, short_dist) : 0.0);
   bool risk_ok = MathIsValidNumber(lot) && lot > 0.0;
   string signal = want_long && risk_ok ? "long" : (want_short && risk_ok ? "short" : "none");
   bool reverse = (signal == "long" && held_short) || (signal == "short" && held_long);
   int held = own;

   if(reverse)
     {
      int closed = Trade_CloseAllOwn(g_ctx);
      if(closed < own) { g_uncertain = true; return; }
      int remaining = 0, remaining_pending = 0;
      if(!Trade_ReadOwnBook(g_ctx, remaining, remaining_pending) || remaining != 0) { g_uncertain = true; return; }
      own = 0;
     }

   Signal_Log(g_ctx, "SIGNAL_EVAL", StringFormat("bar_time=%s;shift=1;signal=%s;exit=%d;own_count=%d;max_positions=%d;lot=%.8f;held=%d;fast_pos=%d;fast_neg=%d;slow_cross_up=%d;slow_cross_down=%d;trend_up=%d;trend_down=%d;zone_long=%d;zone_short=%d;long_setup=%d;short_setup=%d;can_long=%d;can_short=%d;risk_ok=%d;reverse=%d", TimeToString(bars[0].time, TIME_DATE | TIME_SECONDS), signal, reverse ? 1 : 0, own, InpMaxPositions, signal == "none" ? 0.0 : lot, held, fast_pos ? 1 : 0, fast_neg ? 1 : 0, slow_cross_up ? 1 : 0, slow_cross_down ? 1 : 0, trend_up ? 1 : 0, trend_down ? 1 : 0, zone_long ? 1 : 0, zone_short ? 1 : 0, long_setup ? 1 : 0, short_setup ? 1 : 0, can_long ? 1 : 0, can_short ? 1 : 0, risk_ok ? 1 : 0, reverse ? 1 : 0));

   if(signal == "long")
     {
      const ENUM_TRADE_MARKET_RESULT result = Trade_OpenLongChecked(g_ctx, lot, long_sl, 0.0);
      if(result == TRADE_MARKET_UNCERTAIN || result == TRADE_MARKET_REFUSED_BLOCKED)
         g_uncertain = true;
      return;
     }
   if(signal == "short")
     {
      const ENUM_TRADE_MARKET_RESULT result = Trade_OpenShortChecked(g_ctx, lot, short_sl, 0.0);
      if(result == TRADE_MARKET_UNCERTAIN || result == TRADE_MARKET_REFUSED_BLOCKED)
         g_uncertain = true;
      return;
     }

   // Bar-close trailing: once price moved trail_pips in favour, keep the stop
   // trail_pips behind the current quote; tighten only.
   double trail_dist = trail_pips * pip;
   if(own == 1 && held_long && tick.bid - snap.opened >= trail_dist)
     {
      double new_sl = OnGrid(tick.bid - trail_dist);
      if(new_sl > snap.sl && new_sl < tick.bid)
        { if(!Trade_TightenOwnStopByTicket(g_ctx, snap.ticket, new_sl)) Signal_Log(g_ctx, "trail_refused", StringFormat("ticket=%I64u;sl=%.10f", snap.ticket, new_sl)); }
     }
   else if(own == 1 && held_short && snap.opened - tick.ask >= trail_dist)
     {
      double new_sl = OnGrid(tick.ask + trail_dist);
      if(new_sl < snap.sl && new_sl > tick.ask)
        { if(!Trade_TightenOwnStopByTicket(g_ctx, snap.ticket, new_sl)) Signal_Log(g_ctx, "trail_refused", StringFormat("ticket=%I64u;sl=%.10f", snap.ticket, new_sl)); }
     }
  }
