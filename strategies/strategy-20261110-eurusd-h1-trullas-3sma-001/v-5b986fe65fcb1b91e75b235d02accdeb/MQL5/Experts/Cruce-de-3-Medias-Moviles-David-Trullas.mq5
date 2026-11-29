#property strict
#include "../Include/RTB/StrategyContext.mqh"
#include "../Include/RTB/PositionOwnership.mqh"
#include "../Include/RTB/RiskSizing.mqh"
#include "../Include/RTB/TradeManagement.mqh"
#include "../Include/RTB/SignalLogger.mqh"

// Triple SMA cross (David Trullas), revision 1.
// Simple moving averages of the close: fast, mid and slow. At each closed
// bar: LONG when the fast SMA crosses the mid SMA upward while the mid and
// slow SMAs are rising (value[1] > value[1 + slope bars]); SHORT mirror.
// A long closes when the fast SMA crosses the mid SMA downward (a short
// when it crosses upward), whatever the slopes; the opposite entry may open
// on the same bar when its own conditions hold. Fixed protective stop at
// a multiple of ATR from the entry, never moved; no take profit; lot sized
// for the declared cash risk to the stop. One position at a time.
// Symbol, timeframe and evaluation window agnostic.

// RTB_DEPENDENCY iATR PERIOD_CURRENT g_atr_handle 0 1 40
// SMAs are computed from the copied closed-bar closes.

input long InpMagicNumber = 2026111001;
input int InpMaxPositions = 1;
input double InpRiskPerTrade = 50.0;
input double InpFixedLot = 0.0;
input bool InpDiagnosticMode = false;
input int InpFastPeriod = 6;
input int InpMidPeriod = 70;
input int InpSlowPeriod = 200;
input int InpSlopeBars = 1;
input int InpAtrPeriod = 14;
input double InpStopAtrMult = 3.0;

SStrategyContext g_ctx;
int g_atr_handle = INVALID_HANDLE;
bool g_uncertain = false;

int OnInit()
  {
   if(InpMaxPositions != 1 || InpFixedLot != 0.0 || !MathIsValidNumber(InpRiskPerTrade) || InpRiskPerTrade <= 0.0 || InpRiskPerTrade > 50.0
      || InpFastPeriod < 1 || InpMidPeriod <= InpFastPeriod || InpSlowPeriod <= InpMidPeriod || InpSlowPeriod > 1000
      || InpSlopeBars < 1 || InpSlopeBars > 50 || InpAtrPeriod < 1 || InpAtrPeriod > 200
      || !MathIsValidNumber(InpStopAtrMult) || InpStopAtrMult <= 0.0 || InpStopAtrMult > 20.0)
      return INIT_PARAMETERS_INCORRECT;
   if(!Context_Init(g_ctx, InpMagicNumber, _Symbol, _Period, InpMaxPositions, InpDiagnosticMode))
      return INIT_FAILED;
   g_atr_handle = iATR(_Symbol, _Period, InpAtrPeriod);
   if(g_atr_handle == INVALID_HANDLE)
      return INIT_FAILED;
   return INIT_SUCCEEDED;
  }

void OnDeinit(const int reason)
  {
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

bool ValidSeries(const double &values[], const int count)
  {
   for(int i = 0; i < count; i++)
      if(!MathIsValidNumber(values[i]) || values[i] <= 0.0) return false;
   return true;
  }

// Simple moving average of the close over `period` closed bars starting at
// series index `start` (index 0 is the last closed bar).
double SmaAt(const MqlRates &bars[], const int start, const int period)
  {
   double sum = 0.0;
   for(int i = start; i < start + period; i++)
      sum += bars[i].close;
   return sum / period;
  }

void OnTick()
  {
   if(!Context_IsNewBar(g_ctx)) return;
   MqlTick tick;
   if(!SymbolInfoTick(_Symbol, tick) || tick.time <= 0 || !MathIsValidNumber(tick.bid) || !MathIsValidNumber(tick.ask) || tick.bid <= 0.0 || tick.ask < tick.bid)
      return;
   if(_Point <= 0.0) return;

   double atr[];
   ArraySetAsSeries(atr, true);
   if(CopyBuffer(g_atr_handle, 0, 1, 1, atr) != 1 || !ValidSeries(atr, 1)) return;
   int count = InpSlowPeriod + InpSlopeBars + 1;
   MqlRates bars[];
   ArraySetAsSeries(bars, true);
   if(CopyRates(_Symbol, _Period, 1, count, bars) != count) return;
   for(int i = 0; i < count; i++)
      if(!MathIsValidNumber(bars[i].close) || bars[i].close <= 0.0) return;

   int slope_need = InpSlopeBars + 1;
   double fast[2];
   double mid[];
   double slow[];
   ArrayResize(mid, slope_need);
   ArrayResize(slow, slope_need);
   fast[0] = SmaAt(bars, 0, InpFastPeriod);
   fast[1] = SmaAt(bars, 1, InpFastPeriod);
   for(int k = 0; k < slope_need; k++)
     {
      mid[k] = SmaAt(bars, k, InpMidPeriod);
      slow[k] = SmaAt(bars, k, InpSlowPeriod);
     }

   bool cross_up = fast[1] <= mid[1] && fast[0] > mid[0];
   bool cross_down = fast[1] >= mid[1] && fast[0] < mid[0];
   bool mid_up = mid[0] > mid[InpSlopeBars];
   bool mid_down = mid[0] < mid[InpSlopeBars];
   bool slow_up = slow[0] > slow[InpSlopeBars];
   bool slow_down = slow[0] < slow[InpSlopeBars];
   bool long_setup = cross_up && mid_up && slow_up;
   bool short_setup = cross_down && mid_down && slow_down;

   int own = 0, pending = 0;
   if(!Trade_ReadOwnBook(g_ctx, own, pending)) { g_uncertain = true; return; }
   bool held_long = false, held_short = false;
   STradeStopSnapshot snap;
   if(own > 0)
     {
      if(!Trade_ReadOwnStopAt(g_ctx, 0, snap)) { g_uncertain = true; return; }
      held_long = snap.side == POSITION_TYPE_BUY;
      held_short = snap.side == POSITION_TYPE_SELL;
     }
   bool exit_long = held_long && cross_down;
   bool exit_short = held_short && cross_up;

   bool can_long = !held_long && pending == 0 && !g_uncertain;
   bool can_short = !held_short && pending == 0 && !g_uncertain;
   double stop_dist = InpStopAtrMult * atr[0];
   double long_sl = OnGrid(tick.ask - stop_dist);
   double short_sl = OnGrid(tick.bid + stop_dist);
   double long_dist = (tick.ask - long_sl) / _Point;
   double short_dist = (short_sl - tick.bid) / _Point;
   bool want_long = long_setup && can_long && long_sl < tick.bid && long_dist > 0.0;
   bool want_short = short_setup && can_short && short_sl > tick.ask && short_dist > 0.0;
   if(want_long && want_short) { want_long = false; want_short = false; }
   double lot = want_long ? Risk_LotForCashRisk(g_ctx, InpRiskPerTrade, long_dist) : (want_short ? Risk_LotForCashRisk(g_ctx, InpRiskPerTrade, short_dist) : 0.0);
   bool risk_ok = MathIsValidNumber(lot) && lot > 0.0;
   string signal = want_long && risk_ok ? "long" : (want_short && risk_ok ? "short" : "none");

   Signal_Log(g_ctx, "SIGNAL_EVAL", StringFormat("bar_time=%s;shift=1;signal=%s;own_count=%d;max_positions=%d;lot=%.8f;cross_up=%d;cross_down=%d;mid_up=%d;mid_down=%d;slow_up=%d;slow_down=%d;long_setup=%d;short_setup=%d;held_long=%d;held_short=%d;exit_long=%d;exit_short=%d;can_long=%d;can_short=%d;risk_ok=%d", TimeToString(bars[0].time, TIME_DATE | TIME_SECONDS), signal, own, InpMaxPositions, signal == "none" ? 0.0 : lot, cross_up ? 1 : 0, cross_down ? 1 : 0, mid_up ? 1 : 0, mid_down ? 1 : 0, slow_up ? 1 : 0, slow_down ? 1 : 0, long_setup ? 1 : 0, short_setup ? 1 : 0, held_long ? 1 : 0, held_short ? 1 : 0, exit_long ? 1 : 0, exit_short ? 1 : 0, can_long ? 1 : 0, can_short ? 1 : 0, risk_ok ? 1 : 0));

   if(exit_long || exit_short)
     {
      int closed = Trade_CloseAllOwn(g_ctx);
      if(closed < own) { g_uncertain = true; return; }
      own = 0;
     }
   if(signal == "long")
     { if(!Trade_OpenLong(g_ctx, lot, long_sl, 0.0)) Signal_Log(g_ctx, "entry_refused", "side=long"); return; }
   if(signal == "short")
     { if(!Trade_OpenShort(g_ctx, lot, short_sl, 0.0)) Signal_Log(g_ctx, "entry_refused", "side=short"); return; }
  }
