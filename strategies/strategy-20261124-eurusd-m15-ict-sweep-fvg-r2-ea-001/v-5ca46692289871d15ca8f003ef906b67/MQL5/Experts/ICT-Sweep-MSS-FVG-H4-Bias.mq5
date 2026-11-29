#property strict
#include "../Include/RTB/StrategyContext.mqh"
#include "../Include/RTB/PositionOwnership.mqh"
#include "../Include/RTB/RiskSizing.mqh"
#include "../Include/RTB/TradeManagement.mqh"
#include "../Include/RTB/SignalLogger.mqh"

// ICT liquidity sweep + displacement + MSS + FVG (ict-sweep-mss-fvg), revision 2.
// Revision 2 adds a fixed H4 bias filter: BUY setups only when the close of the
// last closed H4 bar is above EMA(50) of H4 closes, SELL setups only below.
// Chart symbol, timeframe and evaluation window agnostic. All hours are broker
// server hours taken from bar times.
// Liquidity levels (from chart bars): Asia high/low of the sweep bar's server
// day (hours [asia_start_hour, asia_end_hour), valid once that window ended),
// previous trading day high/low, and the last swing high/low confirmed by
// swing_n bars on each side before the sweep bar.
// BUY: sweep bar s with Low[s] < level < Close[s] on a lower-side level; within
// max_bars bars after s a 3-bar pattern (i-2, i-1, i), i-2 >= s, with bullish
// FVG High[i-2] < Low[i], displacement Close[i-1] - Open[i-1] >= disp_atr_x10/10
// ATR[i-1], MSS Close[i-1] > max(High[max(s-3,0)..i-2]) and bar i opening in a
// killzone (when use_killzone = 1). Optional EMA filter Close[s] > EMA[s].
// Entry = FVG midpoint, SL = min(Low[s..i]) - sl_buf_x100/100 ATR[i], risk in
// [min_risk_x10, max_risk_x10]/10 ATR[i], TP = entry + rr_x10/10 risk.
// The kernel exposes no limit order, so the limit is emulated: armed at the
// close of bar i and filled at market on the first tick with Ask <= entry
// (SELL: Bid >= entry) within expiry_bars bars; the lot is sized from the
// dispatch quote for InpRiskPerTrade. Expired setups are discarded and a sweep
// is never reused. One setup or position at a time; cooldown_bars after entry.
// SELL is symmetric. Costs, gaps and slippage can exceed the projected risk.

// RTB_DEPENDENCY ATR PERIOD_CURRENT g_atr 0 1 1
// RTB_DEPENDENCY EMA PERIOD_CURRENT g_ema 0 1 1
// RTB_DEPENDENCY H4EMA PERIOD_H4 g_htf_ema 0 1 1
// RTB_DEPENDENCY H4CLOSE PERIOD_H4 g_htf_close 0 1 1

input long InpMagicNumber = 2026112421;
input int InpMaxPositions = 1;
input double InpRiskPerTrade = 50.0;
input double InpFixedLot = 0.0;
input bool InpDiagnosticMode = false;
input int disp_atr_x10 = 9;
input int rr_x10 = 20;
input int max_bars = 8;
input int expiry_bars = 6;
input int sl_buf_x100 = 15;
input int swing_n = 3;
input int cooldown_bars = 8;
const int atr_period = 14;
const int min_risk_x10 = 3;
const int max_risk_x10 = 40;
input int use_killzone = 1;
input int kz1_start_hour = 9;
input int kz1_end_hour = 12;
input int kz2_start_hour = 14;
input int kz2_end_hour = 17;
input int asia_start_hour = 0;
input int asia_end_hour = 8;
const int use_asia_levels = 1;
input int use_ema_filter = 0;
const int ema_period = 50;

SStrategyContext g_ctx;
int g_atr = INVALID_HANDLE;
int g_ema = INVALID_HANDLE;
int g_htf_ema = INVALID_HANDLE;
int g_htf_close = INVALID_HANDLE;
bool g_uncertain = false;
int g_history = 0;

int g_armed = 0;            // 1 long, -1 short, 0 none
double g_entry = 0.0;
double g_sl = 0.0;
double g_tp = 0.0;
int g_armed_bars = 0;
datetime g_used_long_sweep = 0;
datetime g_used_short_sweep = 0;
int g_bars_since_entry = 1000000;

int OnInit()
  {
   if(InpMaxPositions != 1 || InpFixedLot != 0.0 || !MathIsValidNumber(InpRiskPerTrade) || InpRiskPerTrade <= 0.0 || InpRiskPerTrade > 50.0)
      return INIT_PARAMETERS_INCORRECT;
   if(disp_atr_x10 < 1 || disp_atr_x10 > 50 || rr_x10 < 5 || rr_x10 > 100 || max_bars < 3 || max_bars > 50
      || expiry_bars < 1 || expiry_bars > 50 || sl_buf_x100 < 0 || sl_buf_x100 > 200 || swing_n < 1 || swing_n > 20
      || cooldown_bars < 0 || cooldown_bars > 200 || atr_period < 2 || atr_period > 200
      || min_risk_x10 < 0 || max_risk_x10 <= min_risk_x10 || max_risk_x10 > 200
      || use_killzone < 0 || use_killzone > 1 || use_asia_levels < 0 || use_asia_levels > 1
      || use_ema_filter < 0 || use_ema_filter > 1 || ema_period < 2 || ema_period > 500
      || kz1_start_hour < 0 || kz1_end_hour > 24 || kz1_start_hour >= kz1_end_hour
      || kz2_start_hour < 0 || kz2_end_hour > 24 || kz2_start_hour >= kz2_end_hour
      || asia_start_hour < 0 || asia_end_hour > 24 || asia_start_hour >= asia_end_hour)
      return INIT_PARAMETERS_INCORRECT;
   int seconds = PeriodSeconds(_Period);
   if(seconds <= 0 || seconds >= 86400)
      return INIT_PARAMETERS_INCORRECT;
   if(!Context_Init(g_ctx, InpMagicNumber, _Symbol, _Period, InpMaxPositions, InpDiagnosticMode))
      return INIT_FAILED;
   g_atr = iATR(_Symbol, _Period, atr_period);
   if(g_atr == INVALID_HANDLE) return INIT_FAILED;
   g_ema = iMA(_Symbol, _Period, ema_period, 0, MODE_EMA, PRICE_CLOSE);
   if(g_ema == INVALID_HANDLE) return INIT_FAILED;
   g_htf_ema = iMA(_Symbol, PERIOD_H4, 50, 0, MODE_EMA, PRICE_CLOSE);
   if(g_htf_ema == INVALID_HANDLE) return INIT_FAILED;
   g_htf_close = iMA(_Symbol, PERIOD_H4, 1, 0, MODE_SMA, PRICE_CLOSE);
   if(g_htf_close == INVALID_HANDLE) return INIT_FAILED;
   g_history = 4 * (86400 / seconds) + max_bars + 2 * swing_n + 20;
   if(g_history > 6000) g_history = 6000;
   return INIT_SUCCEEDED;
  }

void OnDeinit(const int reason)
  {
   if(g_atr != INVALID_HANDLE) IndicatorRelease(g_atr);
   if(g_ema != INVALID_HANDLE) IndicatorRelease(g_ema);
   if(g_htf_ema != INVALID_HANDLE) IndicatorRelease(g_htf_ema);
   if(g_htf_close != INVALID_HANDLE) IndicatorRelease(g_htf_close);
  }

double OnGrid(const double price)
  {
   double tick_size = SymbolInfoDouble(_Symbol, SYMBOL_TRADE_TICK_SIZE);
   if(!MathIsValidNumber(tick_size) || tick_size <= 0.0)
      tick_size = _Point;
   return NormalizeDouble(MathRound(price / tick_size) * tick_size, _Digits);
  }

int HourOf(const datetime t)
  {
   return (int)((t % 86400) / 3600);
  }

bool InKillzone(const datetime t)
  {
   if(use_killzone == 0) return true;
   int h = HourOf(t);
   return (h >= kz1_start_hour && h < kz1_end_hour) || (h >= kz2_start_hour && h < kz2_end_hour);
  }

// Liquidity levels valid for sweep bar s (chronological arrays, index 0 oldest).
void LevelsAt(const MqlRates &r[], const int s, double &hi[], double &lo[], int &count)
  {
   count = 0;
   datetime t = r[s].time;
   datetime day_start = t - (t % 86400);
   // Asia range of the sweep bar's day, valid once the window has ended.
   if(use_asia_levels == 1 && t >= day_start + asia_end_hour * 3600)
     {
      double ah = 0.0, al = 0.0;
      bool any = false;
      for(int k = s - 1; k >= 0 && r[k].time >= day_start; k--)
        {
         if(r[k].time >= day_start + asia_start_hour * 3600 && r[k].time < day_start + asia_end_hour * 3600)
           {
            if(!any) { ah = r[k].high; al = r[k].low; any = true; }
            else { ah = MathMax(ah, r[k].high); al = MathMin(al, r[k].low); }
           }
        }
      if(any) { hi[count] = ah; lo[count] = al; count++; }
     }
   // Previous trading day high/low.
   int k = s - 1;
   while(k >= 0 && r[k].time >= day_start) k--;
   if(k >= 0)
     {
      datetime prev_start = r[k].time - (r[k].time % 86400);
      double ph = r[k].high, pl = r[k].low;
      int j = k - 1;
      while(j >= 0 && r[j].time >= prev_start) { ph = MathMax(ph, r[j].high); pl = MathMin(pl, r[j].low); j--; }
      if(j >= 0) { hi[count] = ph; lo[count] = pl; count++; }
     }
   // Last swing high and last swing low confirmed before s.
   double sh = 0.0, sl = 0.0;
   bool got_h = false, got_l = false;
   for(int p = s - 1 - swing_n; p >= swing_n && (!got_h || !got_l); p--)
     {
      bool ph_ok = !got_h, pl_ok = !got_l;
      for(int q = 1; q <= swing_n && (ph_ok || pl_ok); q++)
        {
         if(ph_ok && !(r[p].high > r[p + q].high && r[p].high >= r[p - q].high)) ph_ok = false;
         if(pl_ok && !(r[p].low < r[p + q].low && r[p].low <= r[p - q].low)) pl_ok = false;
        }
      if(ph_ok) { sh = r[p].high; got_h = true; }
      if(pl_ok) { sl = r[p].low; got_l = true; }
     }
   if(got_h || got_l)
     {
      hi[count] = got_h ? sh : 0.0;
      lo[count] = got_l ? sl : 0.0;
      count++;
     }
  }

bool SweptLow(const MqlRates &r[], const int s)
  {
   double hi[3], lo[3];
   int count = 0;
   LevelsAt(r, s, hi, lo, count);
   for(int k = 0; k < count; k++)
      if(lo[k] > 0.0 && r[s].low < lo[k] && r[s].close > lo[k]) return true;
   return false;
  }

bool SweptHigh(const MqlRates &r[], const int s)
  {
   double hi[3], lo[3];
   int count = 0;
   LevelsAt(r, s, hi, lo, count);
   for(int k = 0; k < count; k++)
      if(hi[k] > 0.0 && r[s].high > hi[k] && r[s].close < hi[k]) return true;
   return false;
  }

void OnTick()
  {
   MqlTick tick;
   if(!SymbolInfoTick(_Symbol, tick) || tick.time <= 0 || !MathIsValidNumber(tick.bid) || !MathIsValidNumber(tick.ask) || tick.bid <= 0.0 || tick.ask < tick.bid)
      return;
   if(_Point <= 0.0 || g_uncertain) return;

   bool new_bar = Context_IsNewBar(g_ctx);
   if(new_bar)
     {
      if(g_bars_since_entry < 1000000) g_bars_since_entry++;
      if(g_armed != 0)
        {
         g_armed_bars++;
         if(g_armed_bars >= expiry_bars) g_armed = 0;
        }
      EvaluateClosedBar();
      if(g_uncertain) return;
     }
   if(g_armed == 0) return;

   // Emulated limit fill on ticks.
   bool touch_long = g_armed == 1 && tick.ask <= g_entry;
   bool touch_short = g_armed == -1 && tick.bid >= g_entry;
   if(!touch_long && !touch_short) return;
   int own = 0, pending = 0;
   if(!Trade_ReadOwnBook(g_ctx, own, pending) || own > 1) { g_uncertain = true; return; }
   bool can_trade = own == 0 && pending == 0 && !Trade_IsBlocked();
   double dist = touch_long ? (tick.ask - g_sl) / _Point : (g_sl - tick.bid) / _Point;
   bool fill_ok = can_trade && dist > 0.0 && (touch_long ? g_tp > tick.ask : g_tp < tick.bid);
   double lot = 0.0;
   if(fill_ok) lot = Risk_LotForCashRisk(g_ctx, InpRiskPerTrade, dist);
   bool risk_ok = fill_ok && MathIsValidNumber(lot) && lot > 0.0;
   string signal = risk_ok ? (touch_long ? "long" : "short") : "none";
   MqlRates cur[];
   if(CopyRates(_Symbol, _Period, 0, 1, cur) != 1) return;
   Signal_Log(g_ctx, "SIGNAL_EVAL", StringFormat("bar_time=%s;shift=0;signal=%s;own_count=%d;max_positions=%d;lot=%.8f;fill_long=%d;fill_short=%d;can_trade=%d;risk_ok=%d;long_setup=0;short_setup=0;armed=1",
              TimeToString(cur[0].time, TIME_DATE | TIME_SECONDS), signal, own, InpMaxPositions, signal == "none" ? 0.0 : lot,
              touch_long ? 1 : 0, touch_short ? 1 : 0, can_trade ? 1 : 0, risk_ok ? 1 : 0));
   g_armed = 0;
   if(signal == "long")
     {
      const ENUM_TRADE_MARKET_RESULT result = Trade_OpenLongChecked(g_ctx, lot, g_sl, g_tp);
      if(result == TRADE_MARKET_UNCERTAIN || result == TRADE_MARKET_REFUSED_BLOCKED)
         g_uncertain = true;
      g_bars_since_entry = 0;
      return;
     }
   if(signal == "short")
     {
      const ENUM_TRADE_MARKET_RESULT sresult = Trade_OpenShortChecked(g_ctx, lot, g_sl, g_tp);
      if(sresult == TRADE_MARKET_UNCERTAIN || sresult == TRADE_MARKET_REFUSED_BLOCKED)
         g_uncertain = true;
      g_bars_since_entry = 0;
      return;
     }
  }

void EvaluateClosedBar()
  {
   int n = g_history;
   MqlRates r[];
   if(CopyRates(_Symbol, _Period, 1, n, r) != n) return;
   double atr[];
   if(CopyBuffer(g_atr, 0, 1, n, atr) != n) return;
   double ema[];
   if(CopyBuffer(g_ema, 0, 1, n, ema) != n) return;
   double htf_ema[];
   if(CopyBuffer(g_htf_ema, 0, 1, 1, htf_ema) != 1) return;
   double htf_close[];
   if(CopyBuffer(g_htf_close, 0, 1, 1, htf_close) != 1) return;
   if(!MathIsValidNumber(htf_ema[0]) || !MathIsValidNumber(htf_close[0]) || htf_ema[0] <= 0.0 || htf_close[0] <= 0.0) return;
   bool htf_up = htf_close[0] > htf_ema[0];
   bool htf_dn = htf_close[0] < htf_ema[0];
   int i = n - 1;
   for(int k = i - max_bars - 3; k <= i; k++)
      if(k >= 0 && (!MathIsValidNumber(r[k].high) || !MathIsValidNumber(r[k].low) || r[k].low <= 0.0 || r[k].high < r[k].low)) return;
   if(!MathIsValidNumber(atr[i]) || !MathIsValidNumber(atr[i - 1]) || atr[i] <= 0.0 || atr[i - 1] <= 0.0) return;

   int own = 0, pending = 0;
   if(!Trade_ReadOwnBook(g_ctx, own, pending) || own > 1) { g_uncertain = true; return; }
   bool idle = own == 0 && pending == 0 && g_armed == 0 && g_bars_since_entry >= cooldown_bars && !Trade_IsBlocked();

   bool fvg_long = r[i - 2].high < r[i].low;
   bool fvg_short = r[i - 2].low > r[i].high;
   bool disp_long = r[i - 1].close - r[i - 1].open >= disp_atr_x10 / 10.0 * atr[i - 1];
   bool disp_short = r[i - 1].open - r[i - 1].close >= disp_atr_x10 / 10.0 * atr[i - 1];
   bool in_kz = InKillzone(r[i].time);

   // Most recent unused sweep within max_bars bars before i, with MSS.
   int s_long = -1, s_short = -1;
   bool sweep_long = false, sweep_short = false, mss_long = false, mss_short = false;
   for(int s = i - 2; s >= i - max_bars && s >= 0; s--)
     {
      if(s_long < 0 && r[s].time > g_used_long_sweep && SweptLow(r, s)
         && (use_ema_filter == 0 || (MathIsValidNumber(ema[s]) && r[s].close > ema[s])))
        {
         sweep_long = true;
         double top = r[i - 2].high;
         for(int k = MathMax(s - 3, 0); k <= i - 2; k++) top = MathMax(top, r[k].high);
         if(r[i - 1].close > top) { mss_long = true; s_long = s; }
        }
      if(s_short < 0 && r[s].time > g_used_short_sweep && SweptHigh(r, s)
         && (use_ema_filter == 0 || (MathIsValidNumber(ema[s]) && r[s].close < ema[s])))
        {
         sweep_short = true;
         double bottom = r[i - 2].low;
         for(int k = MathMax(s - 3, 0); k <= i - 2; k++) bottom = MathMin(bottom, r[k].low);
         if(r[i - 1].close < bottom) { mss_short = true; s_short = s; }
        }
     }

   bool pattern_long = mss_long && fvg_long && disp_long && in_kz;
   bool pattern_short = mss_short && fvg_short && disp_short && in_kz;
   bool risk_ok_long = false, risk_ok_short = false;
   double l_entry = 0.0, l_sl = 0.0, l_tp = 0.0, s_entry = 0.0, s_sl = 0.0, s_tp = 0.0;
   if(pattern_long)
     {
      double low = r[s_long].low;
      for(int k = s_long; k <= i; k++) low = MathMin(low, r[k].low);
      l_entry = OnGrid((r[i - 2].high + r[i].low) / 2.0);
      l_sl = OnGrid(low - sl_buf_x100 / 100.0 * atr[i]);
      double risk = l_entry - l_sl;
      risk_ok_long = l_entry < r[i].close && l_sl > 0.0 && risk >= min_risk_x10 / 10.0 * atr[i] && risk <= max_risk_x10 / 10.0 * atr[i];
      l_tp = OnGrid(l_entry + rr_x10 / 10.0 * risk);
     }
   if(pattern_short)
     {
      double high = r[s_short].high;
      for(int k = s_short; k <= i; k++) high = MathMax(high, r[k].high);
      s_entry = OnGrid((r[i - 2].low + r[i].high) / 2.0);
      s_sl = OnGrid(high + sl_buf_x100 / 100.0 * atr[i]);
      double risk = s_sl - s_entry;
      s_tp = OnGrid(s_entry - rr_x10 / 10.0 * risk);
      risk_ok_short = s_entry > r[i].close && risk >= min_risk_x10 / 10.0 * atr[i] && risk <= max_risk_x10 / 10.0 * atr[i] && s_tp > 0.0;
     }
   bool long_setup = idle && pattern_long && risk_ok_long && htf_up && !(pattern_short && risk_ok_short);
   bool short_setup = idle && pattern_short && risk_ok_short && htf_dn && !(pattern_long && risk_ok_long);

   Signal_Log(g_ctx, "SIGNAL_EVAL", StringFormat("bar_time=%s;shift=1;signal=none;own_count=%d;max_positions=%d;lot=0.00000000;fill_long=0;fill_short=0;idle=%d;sweep_long=%d;sweep_short=%d;mss_long=%d;mss_short=%d;fvg_long=%d;fvg_short=%d;disp_long=%d;disp_short=%d;in_kz=%d;pattern_long=%d;pattern_short=%d;risk_ok_long=%d;risk_ok_short=%d;htf_up=%d;htf_dn=%d;long_setup=%d;short_setup=%d;armed=%d",
              TimeToString(r[i].time, TIME_DATE | TIME_SECONDS), own, InpMaxPositions, idle ? 1 : 0,
              sweep_long ? 1 : 0, sweep_short ? 1 : 0, mss_long ? 1 : 0, mss_short ? 1 : 0, fvg_long ? 1 : 0, fvg_short ? 1 : 0,
              disp_long ? 1 : 0, disp_short ? 1 : 0, in_kz ? 1 : 0, pattern_long ? 1 : 0, pattern_short ? 1 : 0,
              risk_ok_long ? 1 : 0, risk_ok_short ? 1 : 0, htf_up ? 1 : 0, htf_dn ? 1 : 0, long_setup ? 1 : 0, short_setup ? 1 : 0, g_armed != 0 ? 1 : 0));

   if(long_setup)
     {
      g_armed = 1; g_entry = l_entry; g_sl = l_sl; g_tp = l_tp; g_armed_bars = 0;
      g_used_long_sweep = r[s_long].time;
     }
   else if(short_setup)
     {
      g_armed = -1; g_entry = s_entry; g_sl = s_sl; g_tp = s_tp; g_armed_bars = 0;
      g_used_short_sweep = r[s_short].time;
     }
  }
