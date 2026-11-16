#property strict
#include "../Include/RTB/StrategyContext.mqh"
#include "../Include/RTB/PositionOwnership.mqh"
#include "../Include/RTB/RiskSizing.mqh"
#include "../Include/RTB/TradeManagement.mqh"
#include "../Include/RTB/SignalLogger.mqh"

// Two groups of SMA (sma-two-groups-fan), revision 3: ATR-scaled trailing distance.
// Revision 2 (lifecycle correction, fixed-point trailing) is preserved in git history.
// Fast group SMA 3/5/8/10/12/15 and slow group SMA 30/35/40/45/50/60 on close, chart timeframe.
// Signal bar = last closed bar [1] that is the FIRST bar where all twelve SMAs rise ([1] > [2])
// and both groups are strictly ordered (BUY 3>5>8>10>12>15 and 30>35>40>45>50>60; SELL mirror).
// Flat filter: |SMA30 - SMA60| >= flat_atr_mult x ATR(14). A fresh signal arms an emulated stop
// entry at the signal bar high (BUY) / low (SELL); the first tick breaking that level within
// pending_expiry_bars closed bars opens a market position. SL = signal bar low / high, at least
// MIN_SL_POINTS from the level; no TP. Lot sized for InpRiskPerTrade projected price-stop risk.
// Trailing stop at trail_atr_mult x ATR(14) of the last evaluated closed bar from price,
// only tightened. Exit at the close of a bar where
// SMA3 crosses SMA15 against the position; an opposite signal closes and arms the opposite entry.
// The armed entry is cancelled by a SMA3/SMA15 cross against it or by expiry. Max one position.
// Symbol, timeframe and window agnostic.

// RTB_DEPENDENCY SMA3 PERIOD_CURRENT g_f3 0 1 3
// RTB_DEPENDENCY SMA5 PERIOD_CURRENT g_f5 0 1 3
// RTB_DEPENDENCY SMA8 PERIOD_CURRENT g_f8 0 1 3
// RTB_DEPENDENCY SMA10 PERIOD_CURRENT g_f10 0 1 3
// RTB_DEPENDENCY SMA12 PERIOD_CURRENT g_f12 0 1 3
// RTB_DEPENDENCY SMA15 PERIOD_CURRENT g_f15 0 1 3
// RTB_DEPENDENCY SMA30 PERIOD_CURRENT g_s30 0 1 3
// RTB_DEPENDENCY SMA35 PERIOD_CURRENT g_s35 0 1 3
// RTB_DEPENDENCY SMA40 PERIOD_CURRENT g_s40 0 1 3
// RTB_DEPENDENCY SMA45 PERIOD_CURRENT g_s45 0 1 3
// RTB_DEPENDENCY SMA50 PERIOD_CURRENT g_s50 0 1 3
// RTB_DEPENDENCY SMA60 PERIOD_CURRENT g_s60 0 1 3
// RTB_DEPENDENCY ATR14 PERIOD_CURRENT g_atr 0 1 1

input long InpMagicNumber = 2026111501;
input int InpMaxPositions = 1;
input double InpRiskPerTrade = 50.0;
input double InpFixedLot = 0.0;
input bool InpDiagnosticMode = false;
input double trail_atr_mult = 2.0;
input double flat_atr_mult = 0.5;
input int pending_expiry_bars = 3;

const int ATR_PERIOD = 14;
const double MIN_SL_POINTS = 50.0;
const double TRAIL_MIN_STEP_POINTS = 5.0;

SStrategyContext g_ctx;
int g_f3 = INVALID_HANDLE;
int g_f5 = INVALID_HANDLE;
int g_f8 = INVALID_HANDLE;
int g_f10 = INVALID_HANDLE;
int g_f12 = INVALID_HANDLE;
int g_f15 = INVALID_HANDLE;
int g_s30 = INVALID_HANDLE;
int g_s35 = INVALID_HANDLE;
int g_s40 = INVALID_HANDLE;
int g_s45 = INVALID_HANDLE;
int g_s50 = INVALID_HANDLE;
int g_s60 = INVALID_HANDLE;
int g_atr = INVALID_HANDLE;
bool g_uncertain = false;
bool g_bar_ready = false;
int g_held_side = 0;
int g_arm_side = 0;
double g_arm_level = 0.0;
double g_arm_sl = 0.0;
int g_arm_age = 0;
int g_trail_refusals = 0;
double g_trail_atr = 0.0;

int OnInit()
  {
   if(InpMaxPositions != 1 || InpFixedLot != 0.0 || !MathIsValidNumber(InpRiskPerTrade)
      || InpRiskPerTrade <= 0.0 || InpRiskPerTrade > 50.0
      || !MathIsValidNumber(trail_atr_mult) || trail_atr_mult < 0.1 || trail_atr_mult > 20.0
      || !MathIsValidNumber(flat_atr_mult) || flat_atr_mult < 0.0 || flat_atr_mult > 5.0
      || pending_expiry_bars < 1 || pending_expiry_bars > 20)
      return INIT_PARAMETERS_INCORRECT;
   if(!Context_Init(g_ctx, InpMagicNumber, _Symbol, _Period, InpMaxPositions, InpDiagnosticMode))
      return INIT_FAILED;
   g_f3 = iMA(_Symbol, _Period, 3, 0, MODE_SMA, PRICE_CLOSE);
   if(g_f3 == INVALID_HANDLE) return INIT_FAILED;
   g_f5 = iMA(_Symbol, _Period, 5, 0, MODE_SMA, PRICE_CLOSE);
   if(g_f5 == INVALID_HANDLE) return INIT_FAILED;
   g_f8 = iMA(_Symbol, _Period, 8, 0, MODE_SMA, PRICE_CLOSE);
   if(g_f8 == INVALID_HANDLE) return INIT_FAILED;
   g_f10 = iMA(_Symbol, _Period, 10, 0, MODE_SMA, PRICE_CLOSE);
   if(g_f10 == INVALID_HANDLE) return INIT_FAILED;
   g_f12 = iMA(_Symbol, _Period, 12, 0, MODE_SMA, PRICE_CLOSE);
   if(g_f12 == INVALID_HANDLE) return INIT_FAILED;
   g_f15 = iMA(_Symbol, _Period, 15, 0, MODE_SMA, PRICE_CLOSE);
   if(g_f15 == INVALID_HANDLE) return INIT_FAILED;
   g_s30 = iMA(_Symbol, _Period, 30, 0, MODE_SMA, PRICE_CLOSE);
   if(g_s30 == INVALID_HANDLE) return INIT_FAILED;
   g_s35 = iMA(_Symbol, _Period, 35, 0, MODE_SMA, PRICE_CLOSE);
   if(g_s35 == INVALID_HANDLE) return INIT_FAILED;
   g_s40 = iMA(_Symbol, _Period, 40, 0, MODE_SMA, PRICE_CLOSE);
   if(g_s40 == INVALID_HANDLE) return INIT_FAILED;
   g_s45 = iMA(_Symbol, _Period, 45, 0, MODE_SMA, PRICE_CLOSE);
   if(g_s45 == INVALID_HANDLE) return INIT_FAILED;
   g_s50 = iMA(_Symbol, _Period, 50, 0, MODE_SMA, PRICE_CLOSE);
   if(g_s50 == INVALID_HANDLE) return INIT_FAILED;
   g_s60 = iMA(_Symbol, _Period, 60, 0, MODE_SMA, PRICE_CLOSE);
   if(g_s60 == INVALID_HANDLE) return INIT_FAILED;
   g_atr = iATR(_Symbol, _Period, ATR_PERIOD);
   if(g_atr == INVALID_HANDLE) return INIT_FAILED;
   return INIT_SUCCEEDED;
  }

void OnDeinit(const int reason)
  {
   if(g_f3 != INVALID_HANDLE) IndicatorRelease(g_f3);
   if(g_f5 != INVALID_HANDLE) IndicatorRelease(g_f5);
   if(g_f8 != INVALID_HANDLE) IndicatorRelease(g_f8);
   if(g_f10 != INVALID_HANDLE) IndicatorRelease(g_f10);
   if(g_f12 != INVALID_HANDLE) IndicatorRelease(g_f12);
   if(g_f15 != INVALID_HANDLE) IndicatorRelease(g_f15);
   if(g_s30 != INVALID_HANDLE) IndicatorRelease(g_s30);
   if(g_s35 != INVALID_HANDLE) IndicatorRelease(g_s35);
   if(g_s40 != INVALID_HANDLE) IndicatorRelease(g_s40);
   if(g_s45 != INVALID_HANDLE) IndicatorRelease(g_s45);
   if(g_s50 != INVALID_HANDLE) IndicatorRelease(g_s50);
   if(g_s60 != INVALID_HANDLE) IndicatorRelease(g_s60);
   if(g_atr != INVALID_HANDLE) IndicatorRelease(g_atr);
  }

double OnGrid(const double price)
  {
   double tick_size = SymbolInfoDouble(_Symbol, SYMBOL_TRADE_TICK_SIZE);
   if(!MathIsValidNumber(tick_size) || tick_size <= 0.0)
      tick_size = _Point;
   return NormalizeDouble(MathRound(price / tick_size) * tick_size, _Digits);
  }

bool Valid3(const double &v[])
  {
   for(int i = 0; i < 3; i++)
      if(!MathIsValidNumber(v[i]) || v[i] <= 0.0)
         return false;
   return true;
  }

// Long fan at series index k (0 = bar [1], 1 = bar [2]): all rising vs k+1 and strictly ordered.
bool LongFan(const double &a[], const double &b[], const double &c[], const double &d[], const double &e[], const double &f[], const int k)
  {
   return a[k] > a[k + 1] && b[k] > b[k + 1] && c[k] > c[k + 1] && d[k] > d[k + 1] && e[k] > e[k + 1] && f[k] > f[k + 1]
          && a[k] > b[k] && b[k] > c[k] && c[k] > d[k] && d[k] > e[k] && e[k] > f[k];
  }

bool ShortFan(const double &a[], const double &b[], const double &c[], const double &d[], const double &e[], const double &f[], const int k)
  {
   return a[k] < a[k + 1] && b[k] < b[k + 1] && c[k] < c[k + 1] && d[k] < d[k + 1] && e[k] < e[k + 1] && f[k] < f[k + 1]
          && a[k] < b[k] && b[k] < c[k] && c[k] < d[k] && d[k] < e[k] && e[k] < f[k];
  }

void OnTick()
  {
   MqlTick tick;
   if(!SymbolInfoTick(_Symbol, tick) || tick.time <= 0 || !MathIsValidNumber(tick.bid) || !MathIsValidNumber(tick.ask) || tick.bid <= 0.0 || tick.ask < tick.bid)
      return;
   if(_Point <= 0.0) return;

   // A bar that could not be evaluated must never authorize a stale armed entry.
   bool new_bar = Context_IsNewBar(g_ctx);
   if(new_bar) g_bar_ready = false;
   // Count elapsed observed bars even when an indicator read later fails.
   if(new_bar && g_arm_side != 0) g_arm_age++;
   if(!new_bar && g_held_side == 0 && g_arm_side == 0) return;

   int own = 0, pending = 0;
   if(!Trade_ReadOwnBook(g_ctx, own, pending) || own > 1 || pending != 0)
     { g_uncertain = true; return; }
   int held_side = 0;
   if(own == 1)
     {
      STradeStopSnapshot snap;
      if(!Trade_ReadOwnStopAt(g_ctx, 0, snap)) { g_uncertain = true; return; }
      held_side = snap.side == POSITION_TYPE_BUY ? 1 : (snap.side == POSITION_TYPE_SELL ? -1 : 0);
      if(held_side == 0) { g_uncertain = true; return; }
      double trail_sl = held_side == 1 ? OnGrid(tick.bid - trail_atr_mult * g_trail_atr) : OnGrid(tick.ask + trail_atr_mult * g_trail_atr);
      bool better = held_side == 1 ? trail_sl > snap.sl + TRAIL_MIN_STEP_POINTS * _Point
                                   : trail_sl < snap.sl - TRAIL_MIN_STEP_POINTS * _Point;
      // No trailing until a closed bar supplied a valid ATR distance.
      if(g_trail_atr > 0.0 && better && snap.sl > 0.0)
        {
         if(!Trade_TightenOwnStop(g_ctx, trail_sl))
            g_trail_refusals++;
        }
      // Do not return here: bar-close exits also apply to a held position.
     }
   g_held_side = held_side;

   if(new_bar)
     {
      double f3[], f5[], f8[], f10[], f12[], f15[], s30[], s35[], s40[], s45[], s50[], s60[], atr[];
      ArraySetAsSeries(f3, true); ArraySetAsSeries(f5, true); ArraySetAsSeries(f8, true);
      ArraySetAsSeries(f10, true); ArraySetAsSeries(f12, true); ArraySetAsSeries(f15, true);
      ArraySetAsSeries(s30, true); ArraySetAsSeries(s35, true); ArraySetAsSeries(s40, true);
      ArraySetAsSeries(s45, true); ArraySetAsSeries(s50, true); ArraySetAsSeries(s60, true);
      ArraySetAsSeries(atr, true);
      if(CopyBuffer(g_f3, 0, 1, 3, f3) != 3 || !Valid3(f3)) return;
      if(CopyBuffer(g_f5, 0, 1, 3, f5) != 3 || !Valid3(f5)) return;
      if(CopyBuffer(g_f8, 0, 1, 3, f8) != 3 || !Valid3(f8)) return;
      if(CopyBuffer(g_f10, 0, 1, 3, f10) != 3 || !Valid3(f10)) return;
      if(CopyBuffer(g_f12, 0, 1, 3, f12) != 3 || !Valid3(f12)) return;
      if(CopyBuffer(g_f15, 0, 1, 3, f15) != 3 || !Valid3(f15)) return;
      if(CopyBuffer(g_s30, 0, 1, 3, s30) != 3 || !Valid3(s30)) return;
      if(CopyBuffer(g_s35, 0, 1, 3, s35) != 3 || !Valid3(s35)) return;
      if(CopyBuffer(g_s40, 0, 1, 3, s40) != 3 || !Valid3(s40)) return;
      if(CopyBuffer(g_s45, 0, 1, 3, s45) != 3 || !Valid3(s45)) return;
      if(CopyBuffer(g_s50, 0, 1, 3, s50) != 3 || !Valid3(s50)) return;
      if(CopyBuffer(g_s60, 0, 1, 3, s60) != 3 || !Valid3(s60)) return;
      if(CopyBuffer(g_atr, 0, 1, 1, atr) != 1 || !MathIsValidNumber(atr[0]) || atr[0] <= 0.0) return;
      g_trail_atr = atr[0];
      MqlRates bars[];
      ArraySetAsSeries(bars, true);
      if(CopyRates(_Symbol, _Period, 1, 1, bars) != 1) return;
      if(!MathIsValidNumber(bars[0].high) || !MathIsValidNumber(bars[0].low) || bars[0].low <= 0.0 || bars[0].high < bars[0].low) return;

      bool fast_up = LongFan(f3, f5, f8, f10, f12, f15, 0);
      bool slow_up = LongFan(s30, s35, s40, s45, s50, s60, 0);
      bool fast_dn = ShortFan(f3, f5, f8, f10, f12, f15, 0);
      bool slow_dn = ShortFan(s30, s35, s40, s45, s50, s60, 0);
      bool long_fan = fast_up && slow_up;
      bool short_fan = fast_dn && slow_dn;
      bool long_prev = LongFan(f3, f5, f8, f10, f12, f15, 1) && LongFan(s30, s35, s40, s45, s50, s60, 1);
      bool short_prev = ShortFan(f3, f5, f8, f10, f12, f15, 1) && ShortFan(s30, s35, s40, s45, s50, s60, 1);
      bool fresh_long = long_fan && !long_prev;
      bool fresh_short = short_fan && !short_prev;
      bool trend_ok = MathAbs(s30[0] - s60[0]) >= flat_atr_mult * atr[0];
      bool long_setup = fresh_long && trend_ok;
      bool short_setup = fresh_short && trend_ok;
      bool cross_down = f3[1] >= f15[1] && f3[0] < f15[0];
      bool cross_up = f3[1] <= f15[1] && f3[0] > f15[0];

      bool held_long = held_side == 1;
      bool held_short = held_side == -1;
      bool exit_long = held_long && (cross_down || short_setup);
      bool exit_short = held_short && (cross_up || long_setup);

      // Armed entry bookkeeping: expiry and cancellation by a fast cross against it.
      if(g_arm_side != 0)
        {
         if(g_arm_age > pending_expiry_bars || (g_arm_side == 1 && (cross_down || short_setup)) || (g_arm_side == -1 && (cross_up || long_setup)))
            g_arm_side = 0;
        }

      double long_level = OnGrid(bars[0].high);
      double long_sl = OnGrid(MathMin(bars[0].low, bars[0].high - MIN_SL_POINTS * _Point));
      double short_level = OnGrid(bars[0].low);
      double short_sl = OnGrid(MathMax(bars[0].high, bars[0].low + MIN_SL_POINTS * _Point));
      double long_dist = (long_level - long_sl) / _Point;
      double short_dist = (short_sl - short_level) / _Point;
      bool can_trade = !g_uncertain && !Trade_IsBlocked();
      bool can_long = can_trade && (!held_long) && (held_side == 0 || exit_short) && long_sl > 0.0 && long_dist > 0.0;
      bool can_short = can_trade && (!held_short) && (held_side == 0 || exit_long) && short_dist > 0.0;
      double lot = 0.0;
      if(long_setup && can_long) lot = Risk_LotForCashRisk(g_ctx, InpRiskPerTrade, long_dist);
      else if(short_setup && can_short) lot = Risk_LotForCashRisk(g_ctx, InpRiskPerTrade, short_dist);
      bool risk_ok = MathIsValidNumber(lot) && lot > 0.0;
      string signal = long_setup && can_long && risk_ok ? "long" : (short_setup && can_short && risk_ok ? "short" : "none");

      Signal_Log(g_ctx, "SIGNAL_EVAL", StringFormat("bar_time=%s;shift=1;signal=%s;own_count=%d;max_positions=%d;lot=%.8f;fast_up=%d;slow_up=%d;fast_dn=%d;slow_dn=%d;long_fan=%d;short_fan=%d;fresh_long=%d;fresh_short=%d;trend_ok=%d;long_setup=%d;short_setup=%d;cross_up=%d;cross_down=%d;held_long=%d;held_short=%d;exit_long=%d;exit_short=%d;can_long=%d;can_short=%d;risk_ok=%d", TimeToString(bars[0].time, TIME_DATE | TIME_SECONDS), signal, own, InpMaxPositions, signal == "none" ? 0.0 : lot, fast_up ? 1 : 0, slow_up ? 1 : 0, fast_dn ? 1 : 0, slow_dn ? 1 : 0, long_fan ? 1 : 0, short_fan ? 1 : 0, fresh_long ? 1 : 0, fresh_short ? 1 : 0, trend_ok ? 1 : 0, long_setup ? 1 : 0, short_setup ? 1 : 0, cross_up ? 1 : 0, cross_down ? 1 : 0, held_long ? 1 : 0, held_short ? 1 : 0, exit_long ? 1 : 0, exit_short ? 1 : 0, can_long ? 1 : 0, can_short ? 1 : 0, risk_ok ? 1 : 0));

      bool exited = false;
      if(exit_long || exit_short)
        {
         if(Trade_CloseAllOwn(g_ctx) < 1)
            Signal_Log(g_ctx, "close_refused", StringFormat("side=%d", held_side));
         int after = 0, after_pending = 0;
         if(!Trade_ReadOwnBook(g_ctx, after, after_pending)) { g_uncertain = true; return; }
         if(after != 0 || after_pending != 0) return;
         own = 0;
         pending = 0;
         g_held_side = 0;
         exited = true;
        }
      // Exit telemetry describes checked flatness at this observation point.
      Signal_Log(g_ctx, "SIGNAL_EVAL", StringFormat("bar_time=%s;shift=1;signal=none;own_count=%d;max_positions=%d;lot=0;exit=%d;exit_checked=1;exit_requested=%d", TimeToString(bars[0].time, TIME_DATE | TIME_SECONDS), own, InpMaxPositions, exited ? 1 : 0, (exit_long || exit_short) ? 1 : 0));

      if(own == 0 && signal == "long")
        {
         g_arm_side = 1;
         g_arm_level = long_level;
         g_arm_sl = long_sl;
         g_arm_age = 0;
         Signal_Log(g_ctx, "stop_armed", StringFormat("side=long;level=%.10f;sl=%.10f", long_level, long_sl));
        }
      else if(own == 0 && signal == "short")
        {
         g_arm_side = -1;
         g_arm_level = short_level;
         g_arm_sl = short_sl;
         g_arm_age = 0;
         Signal_Log(g_ctx, "stop_armed", StringFormat("side=short;level=%.10f;sl=%.10f", short_level, short_sl));
        }
      g_bar_ready = true;
     }

   // Expiry, invalidation and bar-close exits precede dispatch, including the
   // first tick of a new bar. Intra-bar ticks reuse only a successfully checked bar.
   if(own != 0 || pending != 0 || g_uncertain || !g_bar_ready || Trade_IsBlocked()) return;
   if(g_arm_side == 1 && tick.ask >= g_arm_level)
     {
      double dist = (tick.ask - g_arm_sl) / _Point;
      double entry_lot = g_arm_sl < tick.bid && dist > 0.0 ? Risk_LotForCashRisk(g_ctx, InpRiskPerTrade, dist) : 0.0;
      g_arm_side = 0;
      if(MathIsValidNumber(entry_lot) && entry_lot > 0.0)
        {
         if(!Trade_OpenLong(g_ctx, entry_lot, g_arm_sl, 0.0))
            Signal_Log(g_ctx, "order_refused", StringFormat("side=long;sl=%.10f", g_arm_sl));
         else
            g_held_side = 1;
        }
      return;
     }
   if(g_arm_side == -1 && tick.bid <= g_arm_level)
     {
      double dist = (g_arm_sl - tick.bid) / _Point;
      double entry_lot = g_arm_sl > tick.ask && dist > 0.0 ? Risk_LotForCashRisk(g_ctx, InpRiskPerTrade, dist) : 0.0;
      g_arm_side = 0;
      if(MathIsValidNumber(entry_lot) && entry_lot > 0.0)
        {
         if(!Trade_OpenShort(g_ctx, entry_lot, g_arm_sl, 0.0))
            Signal_Log(g_ctx, "order_refused", StringFormat("side=short;sl=%.10f", g_arm_sl));
         else
            g_held_side = -1;
        }
      return;
     }
  }
