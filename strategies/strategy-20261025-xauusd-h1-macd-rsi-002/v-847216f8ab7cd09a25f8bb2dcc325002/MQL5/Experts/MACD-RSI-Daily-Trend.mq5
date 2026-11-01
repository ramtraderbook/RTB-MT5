// macd-rsi-portable revision 2. Runtime chart symbol and period; no date gates.
// H1 dependency declarations describe THIS run's native verification binding,
// not a chart-timeframe restriction. Every other run needs its own qualification.
// The D1 regime is an intentional part of the strategy on every chart period.
// RTB_DEPENDENCY macd_main PERIOD_H1 g_macd_handle 0 1 64
// RTB_DEPENDENCY macd_main_prev PERIOD_H1 g_macd_handle 0 2 64
// RTB_DEPENDENCY macd_signal PERIOD_H1 g_macd_handle 1 1 64
// RTB_DEPENDENCY macd_signal_prev PERIOD_H1 g_macd_handle 1 2 64
// RTB_DEPENDENCY rsi PERIOD_H1 g_rsi_handle 0 1 64
// RTB_DEPENDENCY atr PERIOD_H1 g_atr_handle 0 1 64
// RTB_DEPENDENCY daily_sma PERIOD_D1 g_trend_handle 0 1 202
#include "../Include/RTB/StrategyContext.mqh"
#include "../Include/RTB/PositionOwnership.mqh"
#include "../Include/RTB/RiskSizing.mqh"
#include "../Include/RTB/TradeManagement.mqh"
#include "../Include/RTB/SignalLogger.mqh"

input long InpMagicNumber = 20261022;
input int InpMaxPositions = 1;
input double InpRiskPerTrade = 50.0;
input double InpFixedLot = 0.0;
input bool InpDiagnosticMode = false;
input int InpMacdFast = 12;
input int InpMacdSlow = 26;
input int InpMacdSignal = 9;
input int InpRsiPeriod = 14;
input double InpRsiMidline = 50.0;
input int InpAtrPeriod = 14;
input double InpSLAtrMult = 2.0;
input double InpTPAtrMult = 5.0;
input int InpTrendPeriod = 50;

SStrategyContext g_ctx;
int g_macd_handle = INVALID_HANDLE;
int g_rsi_handle = INVALID_HANDLE;
int g_atr_handle = INVALID_HANDLE;
int g_trend_handle = INVALID_HANDLE;
int g_own_after_record = 0;
int g_own_at_previous_eval = 0;
int g_bracket_direction = 0;
double g_bracket_sl = 0.0;
double g_bracket_tp = 0.0;
datetime g_previous_eval_bar = 0;
bool g_entry_uncertain = false;

bool Valid(const double value)
  {
   return MathIsValidNumber(value) && value != EMPTY_VALUE;
  }

int OnInit()
  {
   if(InpMaxPositions != 1 || InpFixedLot != 0.0
      || !Valid(InpRiskPerTrade) || InpRiskPerTrade <= 0.0
      || InpMacdFast < 1 || InpMacdSlow <= InpMacdFast
      || InpMacdSignal < 1 || InpRsiPeriod < 1 || InpAtrPeriod < 1
      || InpTrendPeriod < 1 || !Valid(InpRsiMidline)
      || InpRsiMidline <= 0.0 || InpRsiMidline >= 100.0
      || !Valid(InpSLAtrMult) || !Valid(InpTPAtrMult)
      || InpSLAtrMult <= 0.0 || InpTPAtrMult <= 0.0)
      return INIT_PARAMETERS_INCORRECT;
   const ENUM_TIMEFRAMES tf = (ENUM_TIMEFRAMES)_Period;
   if(!Context_Init(g_ctx, InpMagicNumber, _Symbol, tf,
                    InpMaxPositions, InpDiagnosticMode))
      return INIT_FAILED;
   g_macd_handle = iMACD(_Symbol, tf, InpMacdFast, InpMacdSlow,
                         InpMacdSignal, PRICE_CLOSE);
   g_rsi_handle = iRSI(_Symbol, tf, InpRsiPeriod, PRICE_CLOSE);
   g_atr_handle = iATR(_Symbol, tf, InpAtrPeriod);
   g_trend_handle = iMA(_Symbol, PERIOD_D1, InpTrendPeriod, 0,
                        MODE_SMA, PRICE_CLOSE);
   if(g_macd_handle == INVALID_HANDLE || g_rsi_handle == INVALID_HANDLE
      || g_atr_handle == INVALID_HANDLE || g_trend_handle == INVALID_HANDLE)
      return INIT_FAILED;
   return INIT_SUCCEEDED;
  }

void OnDeinit(const int reason)
  {
   if(g_macd_handle != INVALID_HANDLE) IndicatorRelease(g_macd_handle);
   if(g_rsi_handle != INVALID_HANDLE) IndicatorRelease(g_rsi_handle);
   if(g_atr_handle != INVALID_HANDLE) IndicatorRelease(g_atr_handle);
   if(g_trend_handle != INVALID_HANDLE) IndicatorRelease(g_trend_handle);
  }

void OnTick()
  {
   if(!Context_IsNewBar(g_ctx))
      return;
   if(BarsCalculated(g_macd_handle) < InpMacdSlow + InpMacdSignal + 2
      || BarsCalculated(g_rsi_handle) < InpRsiPeriod + 2
      || BarsCalculated(g_atr_handle) < InpAtrPeriod + 2
      || BarsCalculated(g_trend_handle) < InpTrendPeriod + 2)
      return;

   double main_now[1], main_prev[1], signal_now[1], signal_prev[1];
   double rsi[1], atr[1], daily_sma[1], daily_close[1], highs[1], lows[1];
   if(CopyBuffer(g_macd_handle, 0, 1, 1, main_now) != 1
      || CopyBuffer(g_macd_handle, 0, 2, 1, main_prev) != 1
      || CopyBuffer(g_macd_handle, 1, 1, 1, signal_now) != 1
      || CopyBuffer(g_macd_handle, 1, 2, 1, signal_prev) != 1
      || CopyBuffer(g_rsi_handle, 0, 1, 1, rsi) != 1
      || CopyBuffer(g_atr_handle, 0, 1, 1, atr) != 1
      || CopyBuffer(g_trend_handle, 0, 1, 1, daily_sma) != 1
      || CopyClose(_Symbol, PERIOD_D1, 1, 1, daily_close) != 1
      || CopyHigh(_Symbol, g_ctx.tf, 1, 1, highs) != 1
      || CopyLow(_Symbol, g_ctx.tf, 1, 1, lows) != 1)
      return;
   if(!Valid(main_now[0]) || !Valid(main_prev[0])
      || !Valid(signal_now[0]) || !Valid(signal_prev[0])
      || !Valid(rsi[0]) || !Valid(atr[0]) || atr[0] <= 0.0
      || !Valid(daily_sma[0]) || daily_sma[0] <= 0.0
      || !Valid(daily_close[0]) || daily_close[0] <= 0.0
      || !Valid(highs[0]) || !Valid(lows[0])
      || highs[0] < lows[0])
      return;
   const datetime bar = iTime(_Symbol, g_ctx.tf, 1);
   if(bar <= 0)
      return;
   int own = 0, pending = 0;
   if(!Trade_ReadOwnBook(g_ctx, own, pending))
      return;
   const bool contiguous = (g_previous_eval_bar == iTime(_Symbol, g_ctx.tf, 2));
   const bool held_whole_bar = (contiguous && g_own_at_previous_eval == 1
                                && g_own_after_record == 1);
   const bool exited = (g_own_after_record > own);
   bool touched = false;
   if(held_whole_bar && g_bracket_sl > 0.0 && g_bracket_tp > 0.0)
     {
      if(g_bracket_direction > 0)
         touched = (lows[0] <= g_bracket_sl || highs[0] >= g_bracket_tp);
      else if(g_bracket_direction < 0)
         touched = (highs[0] >= g_bracket_sl);
     }
   // Chart bars are bid prices. A short's target fills on the ask, so a bid
   // low at the target is not sufficient and is never claimed (revision 2).
   // This sufficient-only exit claim uses cached requested levels, never a
   // native position/history bypass. No negative claim about untouched bars.
   const double recorded_sl = g_bracket_sl;
   const double recorded_tp = g_bracket_tp;
   if(own == 0)
     {
      g_bracket_sl = 0.0;
      g_bracket_tp = 0.0;
      g_bracket_direction = 0;
     }
   const double diff = main_now[0] - signal_now[0];
   const double previous_diff = main_prev[0] - signal_prev[0];
   if(!Valid(diff) || !Valid(previous_diff))
      return;
   const bool cross_up = (diff > 0.0 && previous_diff <= 0.0);
   const bool cross_dn = (diff < 0.0 && previous_diff >= 0.0);
   const bool rsi_bull = (rsi[0] > InpRsiMidline);
   const bool rsi_bear = (rsi[0] < InpRsiMidline);
   const bool trend_up = (daily_close[0] > daily_sma[0]);
   const bool trend_dn = (daily_close[0] < daily_sma[0]);
   const bool flat = (own == 0 && pending == 0 && !g_entry_uncertain);
   const double sl_distance = InpSLAtrMult * atr[0];
   const double tp_distance = InpTPAtrMult * atr[0];
   const double point = SymbolInfoDouble(_Symbol, SYMBOL_POINT);
   MqlTick quote;
   if(!SymbolInfoTick(_Symbol, quote) || !Valid(point) || point <= 0.0
      || !Valid(quote.ask) || !Valid(quote.bid) || quote.bid <= 0.0
      || quote.ask < quote.bid || !Valid(sl_distance) || sl_distance <= 0.0
      || !Valid(tp_distance) || tp_distance <= 0.0)
      return;
   const double lot = Risk_LotForCashRisk(g_ctx, InpRiskPerTrade,
                                          sl_distance / point, 0.01, 1.0);
   const bool sized = (lot > 0.0);
   const bool want_long = (flat && cross_up && rsi_bull && trend_up);
   const bool want_short = (flat && cross_dn && rsi_bear && trend_dn);
   const bool risk_skip = ((want_long || want_short) && !sized);
   string decision = "none";
   if(want_long && sized) decision = "long";
   else if(want_short && sized) decision = "short";

   Signal_Log(g_ctx, "SIGNAL_EVAL", StringFormat(
      "bar_time=%s;shift=1;signal=%s;own_count=%d;max_positions=%d;lot=%.8f;"
      "exit=%d;cross_up=%d;cross_dn=%d;rsi_bull=%d;rsi_bear=%d;trend_up=%d;trend_dn=%d;"
      "flat=%d;sized=%d;risk_skip=%d;held_whole_bar=%d;stop_or_target_touched=%d;"
      "bracket_sl=%.10f;bracket_tp=%.10f;rsi=%.8f;atr=%.10f;"
      "macd_diff=%.10f;macd_diff_prev=%.10f;d1_close=%.10f;d1_sma=%.10f",
      TimeToString(bar, TIME_DATE | TIME_SECONDS), decision, own, InpMaxPositions,
      (decision == "none" ? 0.0 : lot), exited ? 1 : 0,
      cross_up ? 1 : 0, cross_dn ? 1 : 0, rsi_bull ? 1 : 0, rsi_bear ? 1 : 0,
      trend_up ? 1 : 0, trend_dn ? 1 : 0, flat ? 1 : 0, sized ? 1 : 0,
      risk_skip ? 1 : 0, held_whole_bar ? 1 : 0, touched ? 1 : 0,
      recorded_sl, recorded_tp, rsi[0], atr[0], diff, previous_diff,
      daily_close[0], daily_sma[0]));

   if(decision == "long")
     {
      const double sl = quote.ask - sl_distance;
      const double tp = quote.ask + tp_distance;
      if(Trade_OpenLong(g_ctx, lot, sl, tp))
        {
         g_bracket_sl = sl;
         g_bracket_tp = tp;
         g_bracket_direction = 1;
        }
      else
        {
         g_entry_uncertain = true;
         Signal_Log(g_ctx, "entry_blocked", "reason=unconfirmed_long;retry=0");
        }
     }
   else if(decision == "short")
     {
      const double sl = quote.bid + sl_distance;
      const double tp = quote.bid - tp_distance;
      if(Trade_OpenShort(g_ctx, lot, sl, tp))
        {
         g_bracket_sl = sl;
         g_bracket_tp = tp;
         g_bracket_direction = -1;
        }
      else
        {
         g_entry_uncertain = true;
         Signal_Log(g_ctx, "entry_blocked", "reason=unconfirmed_short;retry=0");
        }
     }
   int after = 0, after_pending = 0;
   if(!Trade_ReadOwnBook(g_ctx, after, after_pending))
     {
      g_entry_uncertain = true;
      return;
     }
   g_own_at_previous_eval = own;
   g_own_after_record = after;
   g_previous_eval_bar = bar;
  }
