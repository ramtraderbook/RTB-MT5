#property strict
#include "../Include/RTB/StrategyContext.mqh"
#include "../Include/RTB/PositionOwnership.mqh"
#include "../Include/RTB/RiskSizing.mqh"
#include "../Include/RTB/TradeManagement.mqh"
#include "../Include/RTB/SignalLogger.mqh"

// Night Reversion, revision 1.
// Overnight return = price at the New York open (close of the closed bar
// ending at the open minute) minus the close of the last bar ending at the
// previous session close minute of an earlier New York day (Monday uses
// Friday). LONG at market on the next bar open when the overnight return is
// negative; the short branch (positive return) exists but is off by
// default. Time exit at the first bar close at or after entry + hold
// minutes. Fixed protective stop at a multiple of ATR from the entry, never
// moved; no take profit; lot sized for the declared cash risk to the stop.
// One entry per New York day, one position at a time.
// Symbol, timeframe and evaluation window agnostic; server time is shifted
// to New York time by InpServerToNyHours.

// RTB_DEPENDENCY iATR PERIOD_CURRENT g_atr_handle 0 1 40

input long InpMagicNumber = 2026111002;
input int InpMaxPositions = 1;
input double InpRiskPerTrade = 50.0;
input double InpFixedLot = 0.0;
input bool InpDiagnosticMode = false;
input int InpServerToNyHours = 7;
input int InpOpenMinute = 570;
input int InpPrevCloseMinute = 960;
input int InpHoldMinutes = 45;
input int InpAtrPeriod = 14;
input double InpStopAtrMult = 2.0;
input int InpAllowShort = 0;

SStrategyContext g_ctx;
int g_atr_handle = INVALID_HANDLE;
bool g_uncertain = false;
double g_prev_close = 0.0;
int g_prev_day = 0;
int g_spent_day = 0;
datetime g_exit_due = 0;

int OnInit()
  {
   if(InpMaxPositions != 1 || InpFixedLot != 0.0 || !MathIsValidNumber(InpRiskPerTrade) || InpRiskPerTrade <= 0.0 || InpRiskPerTrade > 50.0
      || InpServerToNyHours < -24 || InpServerToNyHours > 24
      || InpOpenMinute < 0 || InpOpenMinute > 1439 || InpPrevCloseMinute < 1 || InpPrevCloseMinute > 1440
      || InpHoldMinutes < 1 || InpHoldMinutes > 1440 || InpAtrPeriod < 1 || InpAtrPeriod > 200
      || !MathIsValidNumber(InpStopAtrMult) || InpStopAtrMult <= 0.0 || InpStopAtrMult > 20.0
      || InpAllowShort < 0 || InpAllowShort > 1)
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

void OnTick()
  {
   if(!Context_IsNewBar(g_ctx)) return;
   MqlTick tick;
   if(!SymbolInfoTick(_Symbol, tick) || tick.time <= 0 || !MathIsValidNumber(tick.bid) || !MathIsValidNumber(tick.ask) || tick.bid <= 0.0 || tick.ask < tick.bid)
      return;
   if(_Point <= 0.0) return;

   MqlRates bars[];
   ArraySetAsSeries(bars, true);
   if(CopyRates(_Symbol, _Period, 1, 2, bars) != 2) return;
   if(!MathIsValidNumber(bars[0].close) || bars[0].close <= 0.0) return;
   int span = (int)(bars[0].time - bars[1].time);
   if(span <= 0) return;
   int bar_span = PeriodSeconds(_Period);
   if(bar_span > 0 && bar_span < span) span = bar_span;
   double atr[];
   ArraySetAsSeries(atr, true);
   if(CopyBuffer(g_atr_handle, 0, 1, 1, atr) != 1 || !MathIsValidNumber(atr[0]) || atr[0] <= 0.0) return;

   const int shift = InpServerToNyHours * 3600;
   MqlDateTime bn;
   if(!TimeToStruct(bars[0].time - shift, bn)) { g_uncertain = true; return; }
   int bar_day = bn.year * 10000 + bn.mon * 100 + bn.day;
   int bar_start = bn.hour * 60 + bn.min;
   int bar_end = bar_start + span / 60;
   datetime bar_close_time = bars[0].time + span;

   // Previous session close: the bar whose close crosses the close minute.
   if(bar_start < InpPrevCloseMinute && bar_end >= InpPrevCloseMinute)
     { g_prev_close = bars[0].close; g_prev_day = bar_day; }

   int own = 0, pending = 0;
   if(!Trade_ReadOwnBook(g_ctx, own, pending)) { g_uncertain = true; return; }
   bool held = own > 0;
   bool time_exit = held && (g_exit_due == 0 || bar_close_time >= g_exit_due);

   bool is_open_bar = bar_start < InpOpenMinute && bar_end >= InpOpenMinute;
   bool prev_ok = g_prev_close > 0.0 && g_prev_day > 0 && g_prev_day != bar_day;
   double overnight = prev_ok ? bars[0].close - g_prev_close : 0.0;
   bool overnight_neg = prev_ok && overnight < 0.0;
   bool overnight_pos = prev_ok && overnight > 0.0;
   bool long_setup = is_open_bar && overnight_neg;
   bool short_setup = is_open_bar && overnight_pos && InpAllowShort == 1;
   bool free_slot = (!held || time_exit) && pending == 0 && g_spent_day != bar_day && !g_uncertain;

   double stop_dist = InpStopAtrMult * atr[0];
   double long_sl = OnGrid(tick.ask - stop_dist);
   double short_sl = OnGrid(tick.bid + stop_dist);
   double long_dist = (tick.ask - long_sl) / _Point;
   double short_dist = (short_sl - tick.bid) / _Point;
   bool want_long = long_setup && free_slot && long_sl < tick.bid && long_dist > 0.0;
   bool want_short = short_setup && free_slot && short_sl > tick.ask && short_dist > 0.0;
   double lot = want_long ? Risk_LotForCashRisk(g_ctx, InpRiskPerTrade, long_dist) : (want_short ? Risk_LotForCashRisk(g_ctx, InpRiskPerTrade, short_dist) : 0.0);
   bool risk_ok = MathIsValidNumber(lot) && lot > 0.0;
   string signal = want_long && risk_ok ? "long" : (want_short && risk_ok ? "short" : "none");

   Signal_Log(g_ctx, "SIGNAL_EVAL", StringFormat("bar_time=%s;shift=1;signal=%s;own_count=%d;max_positions=%d;lot=%.8f;is_open_bar=%d;prev_ok=%d;overnight_neg=%d;overnight_pos=%d;long_setup=%d;short_setup=%d;held=%d;time_exit=%d;free_slot=%d;risk_ok=%d", TimeToString(bars[0].time, TIME_DATE | TIME_SECONDS), signal, own, InpMaxPositions, signal == "none" ? 0.0 : lot, is_open_bar ? 1 : 0, prev_ok ? 1 : 0, overnight_neg ? 1 : 0, overnight_pos ? 1 : 0, long_setup ? 1 : 0, short_setup ? 1 : 0, held ? 1 : 0, time_exit ? 1 : 0, free_slot ? 1 : 0, risk_ok ? 1 : 0));

   if(time_exit)
     {
      int closed = Trade_CloseAllOwn(g_ctx);
      if(closed < own) { g_uncertain = true; return; }
      g_exit_due = 0;
     }
   if(signal == "long")
     {
      g_spent_day = bar_day;
      g_exit_due = bar_close_time + InpHoldMinutes * 60;
      if(!Trade_OpenLong(g_ctx, lot, long_sl, 0.0)) { g_exit_due = 0; Signal_Log(g_ctx, "entry_refused", "side=long"); }
      return;
     }
   if(signal == "short")
     {
      g_spent_day = bar_day;
      g_exit_due = bar_close_time + InpHoldMinutes * 60;
      if(!Trade_OpenShort(g_ctx, lot, short_sl, 0.0)) { g_exit_due = 0; Signal_Log(g_ctx, "entry_refused", "side=short"); }
      return;
     }
  }
