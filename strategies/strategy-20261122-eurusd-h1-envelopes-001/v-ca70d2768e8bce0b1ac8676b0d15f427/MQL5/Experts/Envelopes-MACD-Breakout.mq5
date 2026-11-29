#property strict
#include "../Include/RTB/StrategyContext.mqh"
#include "../Include/RTB/PositionOwnership.mqh"
#include "../Include/RTB/RiskSizing.mqh"
#include "../Include/RTB/TradeManagement.mqh"
#include "../Include/RTB/SignalLogger.mqh"

// Envelopes + MACD breakout (envelopes-macd-breakout), revision 1.
// Envelopes(env_period, SMA, close, env_deviation %); MACD(12,26,9, close) main
// line read as the histogram. At each closed bar [1]:
// BUY setup: body[1] fully above the upper band, body[2] not fully above it
// (fresh break), MACD[1] > 0 and the positive MACD run ending at [1] is at most
// hist_max_age bars long (a signal in the middle of the histogram is skipped).
// SELL mirror with the lower band and MACD < 0.
// A setup arms a virtual limit order entry_offset_pips below the signal low
// (buy) / above the signal high (sell); the kernel offers only stop pendings, so
// the limit is emulated: on a tick reaching the level a checked market entry is
// sent. The virtual order expires after pending_expiry_bars bars or on an
// opposite setup. Stop: sl_offset_pips beyond the extreme of the last
// swing_lookback bars (capped at the entry level), at least min_sl_pips away.
// Take profit tp_pips; bar-close trailing trail_pips once the quote moved
// trail_start_pips in favour. An opposite setup closes the held position (reverse).
// Lot sized for InpRiskPerTrade price-stop risk. One position at a time.
// Symbol, timeframe and evaluation window agnostic; refuses charts below M5.

// RTB_DEPENDENCY ENVUPPER PERIOD_CURRENT g_env_handle 0 1 2
// RTB_DEPENDENCY ENVLOWER PERIOD_CURRENT g_env_handle 1 1 2
// RTB_DEPENDENCY MACDMAIN PERIOD_CURRENT g_macd_handle 0 1 21

input long InpMagicNumber = 2026112201;
input int InpMaxPositions = 1;
input double InpRiskPerTrade = 50.0;
input double InpFixedLot = 0.0;
input bool InpDiagnosticMode = false;
input int env_period = 21;
input double env_deviation = 0.07;
input int macd_fast = 12;
input int macd_slow = 26;
input int macd_signal = 9;
input int hist_max_age = 5;
input int entry_offset_pips = 4;
input int sl_offset_pips = 5;
input int swing_lookback = 10;
input int min_sl_pips = 10;
input int pending_expiry_bars = 5;
input int tp_pips = 75;
input int trail_pips = 20;
input int trail_start_pips = 20;

const int MACD_HISTORY = 21;
const int RATES_HISTORY = 50;

SStrategyContext g_ctx;
int g_env_handle = INVALID_HANDLE;
int g_macd_handle = INVALID_HANDLE;
bool g_uncertain = false;
int g_armed = 0;
double g_level = 0.0;
double g_stop = 0.0;
int g_armed_bars = 0;

int OnInit()
  {
   if(InpMaxPositions != 1 || InpFixedLot != 0.0 || !MathIsValidNumber(InpRiskPerTrade) || InpRiskPerTrade <= 0.0 || InpRiskPerTrade > 50.0
      || env_period < 2 || env_period > 200 || !MathIsValidNumber(env_deviation) || env_deviation <= 0.0 || env_deviation > 5.0
      || macd_fast < 2 || macd_fast > 100 || macd_slow < 3 || macd_slow > 200 || macd_fast >= macd_slow
      || macd_signal < 1 || macd_signal > 50 || hist_max_age < 1 || hist_max_age > 20
      || entry_offset_pips < 0 || entry_offset_pips > 50 || sl_offset_pips < 0 || sl_offset_pips > 50
      || swing_lookback < 1 || swing_lookback > 50 || min_sl_pips < 1 || min_sl_pips > 200
      || pending_expiry_bars < 1 || pending_expiry_bars > 50 || tp_pips < 5 || tp_pips > 500 || trail_pips < 5 || trail_pips > 200
      || trail_start_pips < 1 || trail_start_pips > 500)
      return INIT_PARAMETERS_INCORRECT;
   if(PeriodSeconds(_Period) < 300)
      return INIT_PARAMETERS_INCORRECT;
   if(!Context_Init(g_ctx, InpMagicNumber, _Symbol, _Period, InpMaxPositions, InpDiagnosticMode))
      return INIT_FAILED;
   g_env_handle = iEnvelopes(_Symbol, _Period, env_period, 0, MODE_SMA, PRICE_CLOSE, env_deviation);
   if(g_env_handle == INVALID_HANDLE)
      return INIT_FAILED;
   g_macd_handle = iMACD(_Symbol, _Period, macd_fast, macd_slow, macd_signal, PRICE_CLOSE);
   if(g_macd_handle == INVALID_HANDLE)
      return INIT_FAILED;
   return INIT_SUCCEEDED;
  }

void OnDeinit(const int reason)
  {
   if(g_env_handle != INVALID_HANDLE)
      IndicatorRelease(g_env_handle);
   if(g_macd_handle != INVALID_HANDLE)
      IndicatorRelease(g_macd_handle);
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

void Disarm()
  {
   g_armed = 0;
   g_level = 0.0;
   g_stop = 0.0;
   g_armed_bars = 0;
  }

void OnTick()
  {
   MqlTick tick;
   if(!SymbolInfoTick(_Symbol, tick) || tick.time <= 0 || !MathIsValidNumber(tick.bid) || !MathIsValidNumber(tick.ask) || tick.bid <= 0.0 || tick.ask < tick.bid)
      return;
   if(_Point <= 0.0) return;
   double pip = PipPoints() * _Point;

   if(!Context_IsNewBar(g_ctx))
     {
      // Emulated limit fill on a tick reaching the armed level.
      if(g_armed == 0 || g_uncertain || Trade_IsBlocked()) return;
      bool hit_long = g_armed == 1 && tick.ask <= g_level;
      bool hit_short = g_armed == -1 && tick.bid >= g_level;
      if(!hit_long && !hit_short) return;
      int fown = 0, fpending = 0;
      if(!Trade_ReadOwnBook(g_ctx, fown, fpending) || fown > 1) { g_uncertain = true; return; }
      double stop = g_stop;
      Disarm();
      if(fown != 0 || fpending != 0) return;
      if(hit_long)
        {
         double dist = (tick.ask - stop) / _Point;
         double tp = OnGrid(tick.ask + tp_pips * pip);
         double flot = dist > 0.0 ? Risk_LotForCashRisk(g_ctx, InpRiskPerTrade, dist) : 0.0;
         if(stop <= 0.0 || stop >= tick.bid || !MathIsValidNumber(flot) || flot <= 0.0) return;
         Signal_Log(g_ctx, "LIMIT_FILL", StringFormat("side=long;level_hit=1;sl=%.10f;tp=%.10f;lot=%.8f", stop, tp, flot));
         const ENUM_TRADE_MARKET_RESULT result = Trade_OpenLongChecked(g_ctx, flot, stop, tp);
         if(result == TRADE_MARKET_UNCERTAIN || result == TRADE_MARKET_REFUSED_BLOCKED)
            g_uncertain = true;
         return;
        }
      double sdist = (stop - tick.bid) / _Point;
      double stp = OnGrid(tick.bid - tp_pips * pip);
      double slot = sdist > 0.0 ? Risk_LotForCashRisk(g_ctx, InpRiskPerTrade, sdist) : 0.0;
      if(stop <= tick.ask || stp <= 0.0 || !MathIsValidNumber(slot) || slot <= 0.0) return;
      Signal_Log(g_ctx, "LIMIT_FILL", StringFormat("side=short;level_hit=1;sl=%.10f;tp=%.10f;lot=%.8f", stop, stp, slot));
      const ENUM_TRADE_MARKET_RESULT sresult = Trade_OpenShortChecked(g_ctx, slot, stop, stp);
      if(sresult == TRADE_MARKET_UNCERTAIN || sresult == TRADE_MARKET_REFUSED_BLOCKED)
         g_uncertain = true;
      return;
     }

   double upper[];
   ArraySetAsSeries(upper, true);
   if(CopyBuffer(g_env_handle, 0, 1, 2, upper) != 2 || !MathIsValidNumber(upper[0]) || !MathIsValidNumber(upper[1]) || upper[0] <= 0.0 || upper[1] <= 0.0) return;
   double lower[];
   ArraySetAsSeries(lower, true);
   if(CopyBuffer(g_env_handle, 1, 1, 2, lower) != 2 || !MathIsValidNumber(lower[0]) || !MathIsValidNumber(lower[1]) || lower[0] <= 0.0 || lower[1] <= 0.0) return;
   double macd[];
   ArraySetAsSeries(macd, true);
   if(CopyBuffer(g_macd_handle, 0, 1, MACD_HISTORY, macd) != MACD_HISTORY) return;
   for(int i = 0; i < MACD_HISTORY; i++)
      if(!MathIsValidNumber(macd[i])) return;
   MqlRates bars[];
   ArraySetAsSeries(bars, true);
   if(CopyRates(_Symbol, _Period, 1, RATES_HISTORY, bars) != RATES_HISTORY) return;
   for(int i = 0; i < RATES_HISTORY; i++)
      if(!MathIsValidNumber(bars[i].high) || !MathIsValidNumber(bars[i].low) || bars[i].low <= 0.0) return;

   double body_low1 = MathMin(bars[0].open, bars[0].close);
   double body_high1 = MathMax(bars[0].open, bars[0].close);
   double body_low2 = MathMin(bars[1].open, bars[1].close);
   double body_high2 = MathMax(bars[1].open, bars[1].close);
   bool body_above = body_low1 > upper[0];
   bool body_below = body_high1 < lower[0];
   bool prev_above = body_low2 > upper[1];
   bool prev_below = body_high2 < lower[1];
   bool break_up = body_above && !prev_above;
   bool break_down = body_below && !prev_below;
   bool macd_pos = macd[0] > 0.0;
   bool macd_neg = macd[0] < 0.0;
   int run = 0;
   for(int i = 0; i < MACD_HISTORY; i++)
     {
      if((macd_pos && macd[i] > 0.0) || (macd_neg && macd[i] < 0.0)) run++;
      else break;
     }
   bool hist_early = run >= 1 && run <= hist_max_age;
   bool long_setup = break_up && macd_pos && hist_early;
   bool short_setup = break_down && macd_neg && hist_early;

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

   // Virtual order expiry and cancellation on an opposite setup.
   bool expired = false;
   if(g_armed != 0)
     {
      g_armed_bars++;
      if(g_armed_bars > pending_expiry_bars || (g_armed == 1 && short_setup) || (g_armed == -1 && long_setup))
        { Disarm(); expired = true; }
     }

   double lowest = bars[0].low;
   double highest = bars[0].high;
   for(int i = 1; i < swing_lookback; i++)
     {
      lowest = MathMin(lowest, bars[i].low);
      highest = MathMax(highest, bars[i].high);
     }
   double long_level = OnGrid(bars[0].low - entry_offset_pips * pip);
   double short_level = OnGrid(bars[0].high + entry_offset_pips * pip);
   double long_sl = OnGrid(MathMin(MathMin(lowest, long_level) - sl_offset_pips * pip, long_level - min_sl_pips * pip));
   double short_sl = OnGrid(MathMax(MathMax(highest, short_level) + sl_offset_pips * pip, short_level + min_sl_pips * pip));
   double long_dist = (long_level - long_sl) / _Point;
   double short_dist = (short_sl - short_level) / _Point;
   bool can_long = !held_long && pending == 0 && !g_uncertain && !Trade_IsBlocked() && long_sl > 0.0 && long_dist > 0.0;
   bool can_short = !held_short && pending == 0 && !g_uncertain && !Trade_IsBlocked() && short_dist > 0.0;
   bool want_long = long_setup && can_long;
   bool want_short = short_setup && can_short;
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

   Signal_Log(g_ctx, "SIGNAL_EVAL", StringFormat("bar_time=%s;shift=1;signal=%s;exit=%d;own_count=%d;max_positions=%d;lot=%.8f;held=%d;body_above=%d;body_below=%d;prev_above=%d;prev_below=%d;break_up=%d;break_down=%d;macd_pos=%d;macd_neg=%d;hist_run=%d;hist_early=%d;long_setup=%d;short_setup=%d;can_long=%d;can_short=%d;risk_ok=%d;reverse=%d;expired=%d", TimeToString(bars[0].time, TIME_DATE | TIME_SECONDS), signal, reverse ? 1 : 0, own, InpMaxPositions, signal == "none" ? 0.0 : lot, held, body_above ? 1 : 0, body_below ? 1 : 0, prev_above ? 1 : 0, prev_below ? 1 : 0, break_up ? 1 : 0, break_down ? 1 : 0, macd_pos ? 1 : 0, macd_neg ? 1 : 0, run, hist_early ? 1 : 0, long_setup ? 1 : 0, short_setup ? 1 : 0, can_long ? 1 : 0, can_short ? 1 : 0, risk_ok ? 1 : 0, reverse ? 1 : 0, expired ? 1 : 0));

   if(signal == "long")
     {
      g_armed = 1;
      g_level = long_level;
      g_stop = long_sl;
      g_armed_bars = 0;
      return;
     }
   if(signal == "short")
     {
      g_armed = -1;
      g_level = short_level;
      g_stop = short_sl;
      g_armed_bars = 0;
      return;
     }

   // Bar-close trailing: once the quote moved trail_start_pips in favour, keep
   // the stop trail_pips behind it; tighten only.
   double trail_dist = trail_pips * pip;
   double trail_start = trail_start_pips * pip;
   if(own == 1 && held_long && tick.bid - snap.opened >= trail_start)
     {
      double new_sl = OnGrid(tick.bid - trail_dist);
      if(new_sl > snap.sl && new_sl < tick.bid)
        { if(!Trade_TightenOwnStopByTicket(g_ctx, snap.ticket, new_sl)) Signal_Log(g_ctx, "trail_refused", StringFormat("ticket=%I64u;sl=%.10f", snap.ticket, new_sl)); }
     }
   else if(own == 1 && held_short && snap.opened - tick.ask >= trail_start)
     {
      double new_sl = OnGrid(tick.ask + trail_dist);
      if(new_sl < snap.sl && new_sl > tick.ask)
        { if(!Trade_TightenOwnStopByTicket(g_ctx, snap.ticket, new_sl)) Signal_Log(g_ctx, "trail_refused", StringFormat("ticket=%I64u;sl=%.10f", snap.ticket, new_sl)); }
     }
  }
