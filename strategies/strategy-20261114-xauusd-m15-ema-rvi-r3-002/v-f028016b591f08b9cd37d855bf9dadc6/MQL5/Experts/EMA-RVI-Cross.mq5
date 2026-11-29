#property strict
#include "../Include/RTB/StrategyContext.mqh"
#include "../Include/RTB/PositionOwnership.mqh"
#include "../Include/RTB/RiskSizing.mqh"
#include "../Include/RTB/TradeManagement.mqh"
#include "../Include/RTB/SignalLogger.mqh"

// EMA + RVI cross (ema-rvi-cross), revision 3.
// Signal as revision 1: EMA(fast_period) crosses EMA(slow_period) on the last closed
// bar and RVI(rvi_period) main is on the same side of its signal line.
// Stop: the farther of the local extreme (lowest low / highest high of the last
// extreme_bars closed bars moved sl_buffer_pips away) and atr_mult x ATR(atr_period).
// Session: new entries only when the broker-server hour at evaluation is within
// [session_start_hour, session_end_hour). Inside the session an opposite full signal
// closes and reverses; outside it the opposite signal only closes. Lot sized for
// InpRiskPerTrade price-stop risk; no take profit. One position.
// Revision 3: entries also require ATR[1] > vol_ratio x mean(ATR[1..vol_period]);
// at bar close, once price moved be_r x the current stop distance in favour while the
// stop is still on the losing side, the stop is moved to the entry price (tighten only).
// Symbol, timeframe and evaluation window agnostic.

// RTB_DEPENDENCY EMAFAST PERIOD_CURRENT g_fast_handle 0 1 2
// RTB_DEPENDENCY EMASLOW PERIOD_CURRENT g_slow_handle 0 1 2
// RTB_DEPENDENCY RVI PERIOD_CURRENT g_rvi_handle 0 1 1
// RTB_DEPENDENCY RVISIGNAL PERIOD_CURRENT g_rvi_handle 1 1 1
// RTB_DEPENDENCY ATR PERIOD_CURRENT g_atr_handle 0 1 100

input long InpMagicNumber = 2026111402;
input int InpMaxPositions = 1;
input double InpRiskPerTrade = 50.0;
input double InpFixedLot = 0.0;
input bool InpDiagnosticMode = false;
input int fast_period = 18;
input int slow_period = 28;
input int rvi_period = 100;
input int extreme_bars = 10;
input int sl_buffer_pips = 2;
input int atr_period = 14;
input double atr_mult = 1.5;
input int session_start_hour = 10;
input int session_end_hour = 22;
input int vol_period = 100;
input double vol_ratio = 1.0;
input double be_r = 1.0;

SStrategyContext g_ctx;
int g_fast_handle = INVALID_HANDLE;
int g_slow_handle = INVALID_HANDLE;
int g_rvi_handle = INVALID_HANDLE;
int g_atr_handle = INVALID_HANDLE;
bool g_uncertain = false;

int OnInit()
  {
   if(InpMaxPositions != 1 || InpFixedLot != 0.0 || !MathIsValidNumber(InpRiskPerTrade) || InpRiskPerTrade <= 0.0 || InpRiskPerTrade > 50.0
      || fast_period < 2 || fast_period > 300 || slow_period < 3 || slow_period > 400 || fast_period >= slow_period
      || rvi_period < 2 || rvi_period > 500 || extreme_bars < 2 || extreme_bars > 100
      || sl_buffer_pips < 0 || sl_buffer_pips > 50 || atr_period < 2 || atr_period > 200
      || !MathIsValidNumber(atr_mult) || atr_mult < 0.0 || atr_mult > 10.0
      || session_start_hour < 0 || session_start_hour > 23 || session_end_hour < 1 || session_end_hour > 24
      || session_start_hour >= session_end_hour || vol_period < 2 || vol_period > 500
      || !MathIsValidNumber(vol_ratio) || vol_ratio < 0.0 || vol_ratio > 5.0 || !MathIsValidNumber(be_r) || be_r <= 0.0 || be_r > 10.0)
      return INIT_PARAMETERS_INCORRECT;
   if(!Context_Init(g_ctx, InpMagicNumber, _Symbol, _Period, InpMaxPositions, InpDiagnosticMode))
      return INIT_FAILED;
   g_fast_handle = iMA(_Symbol, _Period, fast_period, 0, MODE_EMA, PRICE_CLOSE);
   if(g_fast_handle == INVALID_HANDLE)
      return INIT_FAILED;
   g_slow_handle = iMA(_Symbol, _Period, slow_period, 0, MODE_EMA, PRICE_CLOSE);
   if(g_slow_handle == INVALID_HANDLE)
      return INIT_FAILED;
   g_rvi_handle = iRVI(_Symbol, _Period, rvi_period);
   if(g_rvi_handle == INVALID_HANDLE)
      return INIT_FAILED;
   g_atr_handle = iATR(_Symbol, _Period, atr_period);
   if(g_atr_handle == INVALID_HANDLE)
      return INIT_FAILED;
   return INIT_SUCCEEDED;
  }

void OnDeinit(const int reason)
  {
   if(g_fast_handle != INVALID_HANDLE)
      IndicatorRelease(g_fast_handle);
   if(g_slow_handle != INVALID_HANDLE)
      IndicatorRelease(g_slow_handle);
   if(g_rvi_handle != INVALID_HANDLE)
      IndicatorRelease(g_rvi_handle);
   if(g_atr_handle != INVALID_HANDLE)
      IndicatorRelease(g_atr_handle);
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

   double fast[];
   ArraySetAsSeries(fast, true);
   if(CopyBuffer(g_fast_handle, 0, 1, 2, fast) != 2 || !MathIsValidNumber(fast[0]) || !MathIsValidNumber(fast[1])) return;
   double slow[];
   ArraySetAsSeries(slow, true);
   if(CopyBuffer(g_slow_handle, 0, 1, 2, slow) != 2 || !MathIsValidNumber(slow[0]) || !MathIsValidNumber(slow[1])) return;
   double rvi_main[];
   ArraySetAsSeries(rvi_main, true);
   if(CopyBuffer(g_rvi_handle, 0, 1, 1, rvi_main) != 1 || !MathIsValidNumber(rvi_main[0])) return;
   double rvi_signal[];
   ArraySetAsSeries(rvi_signal, true);
   if(CopyBuffer(g_rvi_handle, 1, 1, 1, rvi_signal) != 1 || !MathIsValidNumber(rvi_signal[0])) return;
   double atr[];
   ArraySetAsSeries(atr, true);
   if(CopyBuffer(g_atr_handle, 0, 1, vol_period, atr) != vol_period) return;
   double atr_sum = 0.0;
   for(int i = 0; i < vol_period; i++)
     {
      if(!MathIsValidNumber(atr[i]) || atr[i] <= 0.0) return;
      atr_sum += atr[i];
     }
   bool vol_ok = atr[0] > vol_ratio * (atr_sum / vol_period);
   MqlRates bars[];
   ArraySetAsSeries(bars, true);
   if(CopyRates(_Symbol, _Period, 1, extreme_bars, bars) != extreme_bars) return;
   double lowest = bars[0].low;
   double highest = bars[0].high;
   for(int i = 0; i < extreme_bars; i++)
     {
      if(!MathIsValidNumber(bars[i].low) || !MathIsValidNumber(bars[i].high) || bars[i].low <= 0.0 || bars[i].high < bars[i].low) return;
      if(bars[i].low < lowest) lowest = bars[i].low;
      if(bars[i].high > highest) highest = bars[i].high;
     }

   MqlDateTime now;
   TimeToStruct(tick.time, now);
   bool in_session = now.hour >= session_start_hour && now.hour < session_end_hour;

   bool cross_up = fast[1] <= slow[1] && fast[0] > slow[0];
   bool cross_down = fast[1] >= slow[1] && fast[0] < slow[0];
   bool rvi_up = rvi_main[0] > rvi_signal[0];
   bool rvi_down = rvi_main[0] < rvi_signal[0];
   bool long_setup = cross_up && rvi_up;
   bool short_setup = cross_down && rvi_down;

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

   double buffer = sl_buffer_pips * PipPoints() * _Point;
   double atr_dist = atr_mult * atr[0];
   double long_sl = OnGrid(MathMin(lowest - buffer, tick.ask - atr_dist));
   double short_sl = OnGrid(MathMax(highest + buffer, tick.bid + atr_dist));
   double long_dist = (tick.ask - long_sl) / _Point;
   double short_dist = (short_sl - tick.bid) / _Point;
   bool atr_floor_long = tick.ask - atr_dist < lowest - buffer;
   bool atr_floor_short = tick.bid + atr_dist > highest + buffer;
   bool long_sl_ok = long_sl > 0.0 && long_sl < tick.bid && long_dist > 0.0;
   bool short_sl_ok = short_sl > tick.ask && short_dist > 0.0;
   bool can_long = in_session && vol_ok && !held_long && pending == 0 && !g_uncertain && !Trade_IsBlocked();
   bool can_short = in_session && vol_ok && !held_short && pending == 0 && !g_uncertain && !Trade_IsBlocked();
   bool want_long = long_setup && can_long && long_sl_ok;
   bool want_short = short_setup && can_short && short_sl_ok;
   double lot = want_long ? Risk_LotForCashRisk(g_ctx, InpRiskPerTrade, long_dist) : (want_short ? Risk_LotForCashRisk(g_ctx, InpRiskPerTrade, short_dist) : 0.0);
   bool risk_ok = MathIsValidNumber(lot) && lot > 0.0;
   string signal = want_long && risk_ok ? "long" : (want_short && risk_ok ? "short" : "none");
   bool reverse = (signal == "long" && held_short) || (signal == "short" && held_long);
   bool exit_only = !in_session && ((held_long && short_setup) || (held_short && long_setup));
   int held = own;

   if(reverse || exit_only)
     {
      int closed = Trade_CloseAllOwn(g_ctx);
      if(closed < own) { g_uncertain = true; return; }
      int remaining = 0, remaining_pending = 0;
      if(!Trade_ReadOwnBook(g_ctx, remaining, remaining_pending) || remaining != 0) { g_uncertain = true; return; }
      own = 0;
     }

   Signal_Log(g_ctx, "SIGNAL_EVAL", StringFormat("bar_time=%s;shift=1;signal=%s;exit=%d;own_count=%d;max_positions=%d;lot=%.8f;held=%d;cross_up=%d;cross_down=%d;rvi_up=%d;rvi_down=%d;long_setup=%d;short_setup=%d;in_session=%d;vol_ok=%d;atr_floor_long=%d;atr_floor_short=%d;long_sl_ok=%d;short_sl_ok=%d;can_long=%d;can_short=%d;risk_ok=%d;reverse=%d;exit_only=%d", TimeToString(bars[0].time, TIME_DATE | TIME_SECONDS), signal, (reverse || exit_only) ? 1 : 0, own, InpMaxPositions, signal == "none" ? 0.0 : lot, held, cross_up ? 1 : 0, cross_down ? 1 : 0, rvi_up ? 1 : 0, rvi_down ? 1 : 0, long_setup ? 1 : 0, short_setup ? 1 : 0, in_session ? 1 : 0, vol_ok ? 1 : 0, atr_floor_long ? 1 : 0, atr_floor_short ? 1 : 0, long_sl_ok ? 1 : 0, short_sl_ok ? 1 : 0, can_long ? 1 : 0, can_short ? 1 : 0, risk_ok ? 1 : 0, reverse ? 1 : 0, exit_only ? 1 : 0));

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

   // Bar-close breakeven: while the stop is still on the losing side, once price moved
   // be_r x the current stop distance in favour, move the stop to the entry price.
   if(own == 1 && held_long && snap.sl > 0.0 && snap.sl < snap.opened && tick.bid - snap.opened >= be_r * (snap.opened - snap.sl))
     {
      double new_sl = OnGrid(snap.opened);
      if(new_sl > snap.sl && new_sl < tick.bid)
        { if(!Trade_TightenOwnStopByTicket(g_ctx, snap.ticket, new_sl)) Signal_Log(g_ctx, "breakeven_refused", StringFormat("ticket=%I64u;sl=%.10f", snap.ticket, new_sl)); }
     }
   else if(own == 1 && held_short && snap.sl > snap.opened && snap.opened - tick.ask >= be_r * (snap.sl - snap.opened))
     {
      double new_sl = OnGrid(snap.opened);
      if(new_sl < snap.sl && new_sl > tick.ask)
        { if(!Trade_TightenOwnStopByTicket(g_ctx, snap.ticket, new_sl)) Signal_Log(g_ctx, "breakeven_refused", StringFormat("ticket=%I64u;sl=%.10f", snap.ticket, new_sl)); }
     }
  }
