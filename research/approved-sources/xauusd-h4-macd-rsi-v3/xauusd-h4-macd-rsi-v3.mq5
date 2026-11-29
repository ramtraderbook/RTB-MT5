//+------------------------------------------------------------------+
//|                                        xauusd-h4-macd-rsi-v3.mq5  |
//|  MACD + RSI momentum, both directions, XAUUSD H4, with a DAILY regime filter.                 |
//|                                                                    |
//|  A MACD main/signal cross on the last CLOSED H4 bar times the     |
//|  impulse; RSI against its midline confirms the side; and a DAILY  |
//|  SMA gates the regime -- longs only while the last CLOSED daily   |
//|  bar sits above it, shorts only below.                            |
//|  One position at a time, no reversal on an opposing cross.        |
//|                                                                    |
//|  The filter reads shift 1, never 0: today's daily bar is still    |
//|  forming while an H4 bar evaluates. And it is DAILY rather than   |
//|  a long period on the traded chart because 200 bars of H4 is      |
//|  about a month -- the timeframe is what makes it a regime, not    |
//|  the period.                                                       |
//|                                                                    |
//|  This design owns NO close path. Trade_CloseOwn/Trade_CloseAllOwn |
//|  are never called: every position carries a broker-side stop and  |
//|  target attached at open, and the broker is what releases it.     |
//|  That is why the `exit` key here is derived from an OBSERVED      |
//|  ownership drop rather than from a close attempt's own result --  |
//|  there is no close attempt whose result could be consumed.        |
//|                                                                    |
//|  Exactly one SIGNAL_EVAL is emitted per closed bar, from inside   |
//|  the new-bar gate, so the anti-lookahead contract is unchanged by |
//|  the retry machinery below.                                        |
//|                                                                    |
//|  `exit` is scoped to the RECORD: it reports that ownership had    |
//|  actually fallen since the PREVIOUS record when this line was     |
//|  written. A position that both opens and closes between two       |
//|  records is invisible to it -- and `had_position` is 0 on that    |
//|  bar, so no acceptance example claims anything about it. Silence, |
//|  never a false claim.                                              |
//|                                                                    |
//|  `stop_or_target_touched` is a SUFFICIENT condition for an exit,  |
//|  never a necessary one, and the asymmetry is structural rather    |
//|  than an oversight. Two things this EA cannot know:               |
//|                                                                    |
//|   * the levels the BROKER holds. It knows the ones it requested;  |
//|     the server normalizes to tick size and applies the symbol's   |
//|     stops level. Generated logic may not read the live position   |
//|     to compare -- POSITION_BYPASS: the audited kernel owns        |
//|     position access and exposes ownership, not levels.            |
//|   * the ask. A SHORT is released on the ask while a bar's high    |
//|     and low are bid, so a short stop is understated here by       |
//|     exactly one spread. Measured on 2024-H1: of 31 exits this key |
//|     could not account for, 27 were shorts, against an almost even |
//|     1507/1440 short/long exit split.                              |
//|                                                                    |
//|  So the design claims `touched -> exit` and deliberately makes NO |
//|  claim in the other direction. Widening the key to rescue the     |
//|  negative claim would weaken the positive one, which is the claim |
//|  that actually guards the defect class this telemetry exists for: |
//|  a position outliving its own exit rule.                          |
//+------------------------------------------------------------------+
#include "../Include/RTB/StrategyContext.mqh"
#include "../Include/RTB/PositionOwnership.mqh"
#include "../Include/RTB/RiskSizing.mqh"
#include "../Include/RTB/TradeManagement.mqh"
#include "../Include/RTB/SignalLogger.mqh"

input long   InpMagicNumber    = 20260804;
input int    InpMaxPositions   = 1;
input double InpRiskPerTrade   = 100.0;
input double InpFixedLot       = 0.10;
input bool   InpDiagnosticMode = false;

input int    InpMacdFast   = 12;    // MACD fast EMA
input int    InpMacdSlow   = 26;    // MACD slow EMA
input int    InpMacdSignal = 9;     // MACD signal SMA
input int    InpRsiPeriod  = 14;    // RSI lookback
input double InpRsiMidline = 50.0;  // RSI side filter, strict on both sides
input int    InpAtrPeriod  = 14;    // ATR period behind stop and target
input double InpSLAtrMult  = 2.0;   // stop distance, in ATR
input double InpTPAtrMult  = 5.0;   // target distance, in ATR
input int    InpTrendPeriod = 50;   // D1 SMA period; 0 disables the trend filter

#define RTB_SIGNAL_SHIFT   1     // evaluate the last CLOSED bar, never bar 0
#define RTB_HISTORY_BARS   8
#define RTB_DESIGN_MIN_LOT 0.01
#define RTB_DESIGN_MAX_LOT 1.00

#define RTB_PENDING_NONE   0
#define RTB_PENDING_LONG   1
#define RTB_PENDING_SHORT  2

SStrategyContext g_ctx;
int g_trend_handle = INVALID_HANDLE;
int g_macd_handle = INVALID_HANDLE;
int g_rsi_handle  = INVALID_HANDLE;
int g_atr_handle  = INVALID_HANDLE;
int g_dir = 0;

int    g_pending = RTB_PENDING_NONE;
double g_pending_lot = 0.0;
double g_pending_sl  = 0.0;
double g_pending_tp  = 0.0;

// Ownership as observed at the END of the previous SIGNAL_EVAL bar. The
// `exit` key is a comparison against THIS, never against a within-bar
// reading -- see the header note on record scoping.
int    g_own_prev_bar = 0;

// Ownership as observed at the TOP of the previous SIGNAL_EVAL, i.e. at
// the OPEN of the bar now being tested. A position opened during that bar
// existed for only part of it, so its range says nothing about levels that
// were not yet in force -- `held_whole_bar` below is what scopes both exit
// claims away from that bar.
int    g_own_at_eval_prev = 0;

// The bracket this EA REQUESTED when the position was opened. It is not
// necessarily the one the broker holds -- the server normalizes to tick
// size and applies the symbol's stops level -- and generated logic may not
// read the live position to find out (POSITION_BYPASS: the audited kernel
// owns position access, and it exposes ownership, not levels). That limit
// is what makes this a one-directional key. Cleared only AFTER the drop is
// evaluated.
double g_bracket_sl     = 0.0;
double g_bracket_tp     = 0.0;
int    g_bracket_dir    = 0;

int OnInit()
  {
   if(!Context_Init(g_ctx, InpMagicNumber, _Symbol, PERIOD_H4, InpMaxPositions, InpDiagnosticMode))
      return INIT_FAILED;

   g_macd_handle = iMACD(_Symbol, PERIOD_H4, InpMacdFast, InpMacdSlow, InpMacdSignal, PRICE_CLOSE);
   g_rsi_handle  = iRSI(_Symbol, PERIOD_H4, InpRsiPeriod, PRICE_CLOSE);
   g_atr_handle  = iATR(_Symbol, PERIOD_H4, InpAtrPeriod);

   // The regime filter is a DAILY average read from the M5 chart. A
   // 200-period SMA on M5 spans ~16 hours, which is not a long-term
   // trend by any reading -- the timeframe has to change, not the period.
   if(InpTrendPeriod > 0)
     {
      g_trend_handle = iMA(_Symbol, PERIOD_D1, InpTrendPeriod, 0, MODE_SMA, PRICE_CLOSE);
      if(g_trend_handle == INVALID_HANDLE)
         return INIT_FAILED;
     }

   if(g_macd_handle == INVALID_HANDLE || g_rsi_handle == INVALID_HANDLE
      || g_atr_handle == INVALID_HANDLE)
      return INIT_FAILED;

   return INIT_SUCCEEDED;
  }

void OnDeinit(const int reason)
  {
   if(g_trend_handle != INVALID_HANDLE)
      IndicatorRelease(g_trend_handle);
   if(g_macd_handle != INVALID_HANDLE)
      IndicatorRelease(g_macd_handle);
   if(g_rsi_handle != INVALID_HANDLE)
      IndicatorRelease(g_rsi_handle);
   if(g_atr_handle != INVALID_HANDLE)
      IndicatorRelease(g_atr_handle);
  }

//+------------------------------------------------------------------+
//| Attempt whatever is pending. Returns true once nothing remains.   |
//| Every Trade_* result is consumed: the pending slot clears only on |
//| a call that actually reported success, and the bracket is         |
//| recorded from the SAME success -- so the levels this EA later     |
//| reasons about can only ever be levels an order really carried.    |
//+------------------------------------------------------------------+
bool RtbDrainPending()
  {
   if(g_pending == RTB_PENDING_NONE)
      return true;

   if(g_pending == RTB_PENDING_LONG)
     {
      if(Trade_OpenLong(g_ctx, g_pending_lot, g_pending_sl, g_pending_tp))
        {
         g_dir = 1;
         g_bracket_sl = g_pending_sl;
         g_bracket_tp = g_pending_tp;
         g_bracket_dir = 1;
         g_pending = RTB_PENDING_NONE;
         return true;
        }
      return false;
     }

   if(Trade_OpenShort(g_ctx, g_pending_lot, g_pending_sl, g_pending_tp))
     {
      g_dir = -1;
      g_bracket_sl = g_pending_sl;
      g_bracket_tp = g_pending_tp;
      g_bracket_dir = -1;
      g_pending = RTB_PENDING_NONE;
      return true;
     }
   return false;
  }

void OnTick()
  {
   if(!Context_IsNewBar(g_ctx))
     {
      // Retry window: a refused order gets further chances inside its own
      // bar. Gold's M5 bars straddle the daily rollover break, where this
      // broker answers [Market closed] to an order the bar itself asked for.
      if(!RtbDrainPending())
         return;
      return;
     }

   // A new bar supersedes an unfulfilled intent from the previous one: the
   // conditions that justified it were measured on a bar that is no longer
   // the last closed one.
   g_pending = RTB_PENDING_NONE;

   const int need = RTB_SIGNAL_SHIFT + RTB_HISTORY_BARS;

   double macd_main[], macd_sig[], rsi[], atr[], highs[], lows[];
   ArraySetAsSeries(macd_main, true);
   ArraySetAsSeries(macd_sig, true);
   ArraySetAsSeries(rsi, true);
   ArraySetAsSeries(atr, true);
   ArraySetAsSeries(highs, true);
   ArraySetAsSeries(lows, true);

   // Every CopyBuffer/Copy* result is consumed: a short read means the
   // bar cannot be evaluated at all, and NO record is written for it --
   // which is also why g_own_prev_bar is not touched on this path. The
   // `exit` key compares against the previous RECORD, so skipping the
   // update here keeps that comparison honest across a data gap.
   if(CopyBuffer(g_macd_handle, 0, 0, need, macd_main) < need)
      return;
   if(CopyBuffer(g_macd_handle, 1, 0, need, macd_sig) < need)
      return;
   if(CopyBuffer(g_rsi_handle, 0, 0, need, rsi) < need)
      return;
   if(CopyBuffer(g_atr_handle, 0, 0, need, atr) < need)
      return;
   if(CopyHigh(_Symbol, PERIOD_H4, 0, need, highs) < need)
      return;
   if(CopyLow(_Symbol, PERIOD_H4, 0, need, lows) < need)
      return;

   const int s = RTB_SIGNAL_SHIFT;
   const double rsi_now = rsi[s];
   const double atr_now = atr[s];
   const double diff_now  = macd_main[s] - macd_sig[s];
   const double diff_prev = macd_main[s + 1] - macd_sig[s + 1];

   if(!MathIsValidNumber(rsi_now) || !MathIsValidNumber(atr_now)
      || !MathIsValidNumber(diff_now) || !MathIsValidNumber(diff_prev))
      return;
   if(atr_now <= 0.0)
      return;

   const int own_before = Ownership_CountOwn(g_ctx);
   const datetime bar_time = iTime(_Symbol, PERIOD_H4, s);

   //--- exit accounting, evaluated BEFORE the bracket state is refreshed
   //    or cleared, because the levels that governed the bar now being
   //    tested are the ones cached at the PREVIOUS evaluation.
   const bool had_position = (g_own_prev_bar > 0);
   // The position was already open at the OPEN of the tested bar, so that
   // bar's whole range was governed by the cached levels. On the ENTRY bar
   // this is false: the position existed for only part of it, and its
   // range covers price action from before the bracket was in force.
   // Both exit claims are scoped to this key rather than to the raw
   // had_position, so neither ever speaks about a bar it cannot see.
   const bool held_whole_bar = (g_own_at_eval_prev > 0 && g_own_prev_bar > 0);
   bool touched = false;
   if(held_whole_bar && g_bracket_sl > 0.0 && g_bracket_tp > 0.0)
     {
      if(g_bracket_dir > 0)
         // A long is released on the BID, which is what a bar's own
         // high/low already are -- compared directly, no adjustment.
         touched = (lows[s] <= g_bracket_sl || highs[s] >= g_bracket_tp);
      else
         if(g_bracket_dir < 0)
            // A short's own levels, compared against the bar's bid
            // extremes. This UNDERSTATES a short stop by one spread,
            // because a short is released on the ask -- which is exactly
            // why this key can only ever be a SUFFICIENT condition for an
            // exit and never a necessary one. See the header note.
            touched = (highs[s] >= g_bracket_sl || lows[s] <= g_bracket_tp);
     }
   // Reports what HAPPENED: ownership actually fell since the previous
   // record. Never what was wanted -- this design wants nothing, it has
   // no close path at all.
   const bool exited_now = (g_own_prev_bar > 0 && own_before < g_own_prev_bar);

   const int pos_dir = g_dir;
   g_own_at_eval_prev = own_before;
   if(own_before == 0)
     {
      g_dir = 0;
      g_bracket_sl = 0.0;
      g_bracket_tp = 0.0;
      g_bracket_dir = 0;
     }


   //--- sizing: a fixed CASH risk over the ATR stop distance
   const double sl_distance = InpSLAtrMult * atr_now;
   const double tp_distance = InpTPAtrMult * atr_now;
   const double point = SymbolInfoDouble(_Symbol, SYMBOL_POINT);
   double lot = 0.0;
   if(point > 0.0 && sl_distance > 0.0)
      lot = Risk_LotForCashRisk(g_ctx, InpRiskPerTrade, sl_distance / point,
                                RTB_DESIGN_MIN_LOT, RTB_DESIGN_MAX_LOT);
   const bool sized = (lot > 0.0);

   //--- a cross is a SIGN CHANGE between shift 2 and shift 1, not a level
   //--- regime: yesterday's CLOSED daily bar against its own average.
   //    Shift 1, never 0: today's daily bar is still forming while this
   //    M5 bar evaluates, so reading it would be lookahead.
   bool trend_up = true;
   bool trend_dn = true;
   double d1_close = 0.0;
   double d1_sma = 0.0;
   if(g_trend_handle != INVALID_HANDLE)
     {
      double sma[], d1c[];
      ArraySetAsSeries(sma, true);
      ArraySetAsSeries(d1c, true);
      if(CopyBuffer(g_trend_handle, 0, 0, 3, sma) < 3)
         return;
      if(CopyClose(_Symbol, PERIOD_D1, 0, 3, d1c) < 3)
         return;
      d1_sma = sma[1];
      d1_close = d1c[1];
      if(!MathIsValidNumber(d1_sma) || !MathIsValidNumber(d1_close) || d1_sma <= 0.0)
         return;
      trend_up = (d1_close > d1_sma);
      trend_dn = (d1_close < d1_sma);
     }

   const bool cross_up = (diff_now > 0.0 && diff_prev <= 0.0);
   const bool cross_dn = (diff_now < 0.0 && diff_prev >= 0.0);
   // Strict on both sides: a reading exactly on the midline confirms
   // neither direction, so a cross landing there is discarded.
   const bool rsi_bull = (rsi_now > InpRsiMidline);
   const bool rsi_bear = (rsi_now < InpRsiMidline);

   const bool flat       = (own_before == 0 && g_pending == RTB_PENDING_NONE);
   const bool want_long  = (flat && cross_up && rsi_bull && trend_up);
   const bool want_short = (flat && cross_dn && rsi_bear && trend_dn);
   const bool risk_skip  = ((want_long || want_short) && !sized);

   string decision = "none";
   if(want_long && sized)
      decision = "long";
   else
      if(want_short && sized)
         decision = "short";

   Signal_Log(g_ctx, "SIGNAL_EVAL", StringFormat(
                 "bar_time=%s;shift=%d;signal=%s;own_count=%d;max_positions=%d;lot=%.2f;"
                 "exit=%d;rsi=%.4f;macd_diff=%.5f;macd_diff_prev=%.5f;cross_up=%.1f;"
                 "cross_dn=%.1f;rsi_bull=%.1f;rsi_bear=%.1f;flat=%.1f;sized=%.1f;"
                 "risk_skip=%.1f;pos_dir=%.1f;had_position=%.1f;held_whole_bar=%.1f;"
                 "trend_up=%.1f;trend_dn=%.1f;d1_close=%.5f;d1_sma=%.5f;"
                 "stop_or_target_touched=%.1f;bracket_sl=%.5f;bracket_tp=%.5f;atr=%.5f",
                 TimeToString(bar_time, TIME_DATE | TIME_MINUTES),
                 s, decision, own_before, InpMaxPositions,
                 (decision == "none" ? 0.0 : lot),
                 (exited_now ? 1 : 0),
                 rsi_now, diff_now, diff_prev,
                 (cross_up ? 1.0 : 0.0),
                 (cross_dn ? 1.0 : 0.0),
                 (rsi_bull ? 1.0 : 0.0),
                 (rsi_bear ? 1.0 : 0.0),
                 (flat ? 1.0 : 0.0),
                 (sized ? 1.0 : 0.0),
                 (risk_skip ? 1.0 : 0.0),
                 (double)pos_dir,
                 (had_position ? 1.0 : 0.0),
                 (held_whole_bar ? 1.0 : 0.0),
                 (trend_up ? 1.0 : 0.0),
                 (trend_dn ? 1.0 : 0.0),
                 d1_close, d1_sma,
                 (touched ? 1.0 : 0.0),
                 g_bracket_sl, g_bracket_tp,
                 atr_now));

   if(decision != "none")
     {
      const double ask = SymbolInfoDouble(_Symbol, SYMBOL_ASK);
      const double bid = SymbolInfoDouble(_Symbol, SYMBOL_BID);

      g_pending_lot = lot;
      if(decision == "long")
        {
         g_pending_sl = ask - sl_distance;
         g_pending_tp = ask + tp_distance;
         g_pending = RTB_PENDING_LONG;
        }
      else
        {
         g_pending_sl = bid + sl_distance;
         g_pending_tp = bid - tp_distance;
         g_pending = RTB_PENDING_SHORT;
        }

      // The drain's result is consumed rather than discarded. A refusal is
      // not an error -- the intent stays PENDING and the retry window on
      // non-new-bar ticks picks it up -- but it IS worth recording, because
      // this is the one bar whose SIGNAL_EVAL already said `long`/`short`
      // while ownership had not yet risen. Without this line that gap is
      // invisible in the journal.
      if(!RtbDrainPending())
         Signal_Log(g_ctx, "entry_deferred", StringFormat(
                       "bar_time=%s;pending=%d;lot=%.2f",
                       TimeToString(bar_time, TIME_DATE | TIME_MINUTES),
                       g_pending, g_pending_lot));
     }

   // ONE update point, after this bar's action has been attempted, and
   // never on a path that wrote no record. The next bar's `exit` is a
   // comparison against exactly this value.
   g_own_prev_bar = Ownership_CountOwn(g_ctx);
  }
