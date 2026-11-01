//+------------------------------------------------------------------+
//| XTIUSD H1 Pivot R2 breakout (design 20260928-xtiusd-h1-pivot-r2- |
//| design-002, rev 1). Long-only, H1 closed-bar, fixed cash risk.   |
//|                                                                  |
//| Behavior (source of truth: workspace strategy_design.json):      |
//|   - On the FIRST executable tick of each new H1 bar, evaluate    |
//|     shift 1 only: map iTime(H1,1) to its broker D1 bar with      |
//|     iBarShift(D1, signal_time, false) and use the PRECEDING      |
//|     completed D1 bar (+1) for P=(H+L+C)/3 and R2=P+(H-L).        |
//|   - Enter long (at executable Ask) only while flat and only when |
//|     completed Close[1] is STRICTLY above that R2. There is no    |
//|     crossover prerequisite, no hour/session filter, and no short |
//|     side.                                                        |
//|   - Fixed protective SL = min(Close[2..InpStopLookbackBars+1]),  |
//|     normalized UPWARD to the symbol tick size (never below the   |
//|     intended protection level).                                  |
//|   - Pre-order planned risk from Ask to SL is at most USD 50:     |
//|     Risk_LotForCashRisk() floors to the broker volume step and   |
//|     REFUSES (returns 0.0, no trade) when even the minimum lot    |
//|     would risk more than the planned cash risk.                  |
//|   - The position is opened through the audited post-fill bracket |
//|     (Trade_OpenLongPostFillBracket): fixed SL placed with the    |
//|     order, tick-rounded-down R-multiple TP finalized only from   |
//|     positively confirmed fill evidence. No discretionary exit,   |
//|     trailing, or partial close exists in this file; the only     |
//|     exits are the protective SL and the finalized TP. One own    |
//|     long maximum; never a same-H1-bar reentry (one attempted     |
//|     bracket per signal bar time).                                |
//|                                                                  |
//| Evidence contract: every H1 evaluation emits exactly one         |
//| SIGNAL_EVAL record carrying the six reserved keys plus the       |
//| registered acceptance conditions had_owned_long,                 |
//| above_prior_d1_r2 and stop_valid as numeric readings. Stop and   |
//| sizing executability are computed on EVERY evaluated bar -- even |
//| no-signal bars and bars with an owned long -- so a no-long       |
//| example with stop_valid=1 can match. stop_valid is 1 only when   |
//| the stop normalizes to a valid price AND the risk-derived lot is |
//| executable; it is never asserted without an executable plan.     |
//| above_prior_d1_r2 is 0.0 when the D1 pivot is not yet computable |
//| (insufficient history) as well as when Close[1] is at or below   |
//| R2; the numeric reason field distinguishes the two.              |
//|                                                                  |
//| Finalization evidence: the audited kernel emits its own verified |
//| position-readback telemetry for the actual fill and applied TP   |
//| (trade_bracket_fill, trade_bracket_final, trade_bracket_finalized |
//| -- the latter is returned only after the kernel confirmed the    |
//| live SL/TP by readback). On TRADE_BRACKET_FINALIZED this Expert  |
//| additionally confirms the position still exists through the      |
//| kernel's own ownership surface (Ownership_CountOwn) and logs the |
//| EA-known values only: the requested SL, the pre-order Ask        |
//| reference and the requested reward multiple, with the ownership  |
//| count and lot. The Expert keeps NO fill/TP of its own and claims |
//| NO effective R: the authority for the actual fill and applied    |
//| TP is the kernel's own trade_bracket_final telemetry (fill,      |
//| raw_tp, final_tp) plus the trade_bracket_finalized readback, and |
//| effective R = (final_tp - fill) / (fill - requested_sl) must be  |
//| derived from that native journal afterward, never asserted here. |
//| On any other bracket outcome this file claims NOTHING finalized; |
//| the refusal is logged under signal_bracket_refused.              |
//+------------------------------------------------------------------+
#include "../Include/RTB/StrategyContext.mqh"
#include "../Include/RTB/PositionOwnership.mqh"
#include "../Include/RTB/RiskSizing.mqh"
#include "../Include/RTB/TradeManagement.mqh"
#include "../Include/RTB/SignalLogger.mqh"

input long   InpMagicNumber    = 20260928;
input int    InpMaxPositions   = 1;
input double InpFixedLot;
input double InpRiskPerTrade   = 50.0;
input int    InpStopLookbackBars = 6;
input double InpRewardRisk     = 3.0;
input bool   InpDiagnosticMode = false;

// Design-declared volume bounds (risk.min_lot / risk.max_lot). The
// broker's own volume limits always apply on top of these.
const double DesignMinLot = 0.01;
const double DesignMaxLot = 100.0;

enum ER2Reason
  {
   REASON_OK = 0,
   REASON_INSUFFICIENT_HISTORY = 1,
   REASON_INVALID_DISTANCE = 2,
   REASON_INVALID_TICK_SIZE = 3,
   REASON_NORMALIZATION_INVALID = 4,
   REASON_INVALID_RISK = 5,
   REASON_POSITION_EXISTS = 6,
   REASON_DUPLICATE_SIGNAL = 7,
   REASON_SIZING_REFUSED = 8,
   REASON_BRACKET_REFUSED = 9,
   REASON_SIGNAL_TIME_UNAVAILABLE = 10,
   REASON_KERNEL_BLOCKED = 11,
   REASON_BRACKET_FINALIZED = 12,
   REASON_CLOSED_VERIFIED = 13,
   REASON_CLOSE_UNCONFIRMED_ESCALATED = 14,
   REASON_INVALID_DIAGNOSTIC_LOOKBACK = 15,
   REASON_INVALID_DIAGNOSTIC_REWARD = 16
  };

SStrategyContext g_ctx;
datetime g_last_attempt_signal_time = 0;

// A long stop rounds UP, never below the intended protection level.
bool NormalizeLongStopToTick(const double value, const double tick_size, double &normalized)
  {
   if(!MathIsValidNumber(value) || !MathIsValidNumber(tick_size) || tick_size <= 0.0)
      return false;
   normalized = MathCeil(value / tick_size - 1e-8) * tick_size;
   return MathIsValidNumber(normalized) && normalized > 0.0;
  }

// One SIGNAL_EVAL per evaluated H1 bar. The three registered
// acceptance conditions are always numeric readings, never text.
void LogSignalEval(const datetime signal_time, const string signal, const int own_count,
                   const double lot, const int reason, const double had_owned,
                   const double above_r2, const double stop_ok)
  {
   Signal_Log(g_ctx, "SIGNAL_EVAL",
              StringFormat("bar_time=%s;shift=1;signal=%s;own_count=%d;max_positions=%d;lot=%.8f;reason=%d;had_owned_long=%.1f;above_prior_d1_r2=%.1f;stop_valid=%.1f",
                           TimeToString(signal_time, TIME_DATE | TIME_MINUTES), signal,
                           own_count, InpMaxPositions, lot, reason, had_owned, above_r2,
                           stop_ok));
  }

// Logged ONLY after the kernel returned TRADE_BRACKET_FINALIZED,
// which by contract means it confirmed the live SL/TP by position
// readback. This record carries ONLY what this file itself knows at
// order time: the requested SL, the pre-order Ask reference and the
// requested reward multiple, plus the kernel-ownership confirmation
// count and the lot. It deliberately keeps NO fill price, NO TP and
// NO effective-R figure: the authority for those is the kernel's
// own trade_bracket_final telemetry (fill, raw_tp, final_tp) and
// the trade_bracket_finalized readback, from which effective R =
// (final_tp - fill) / (fill - requested_sl) is derived LATER from
// the native journal -- never computed here, where only the
// Ask-based plan exists. A vanished own position is reported as
// unverified instead of claimed.
void LogFinalization(const double lot, const double sl_price, const double ask_reference)
  {
   const int own_after = Ownership_CountOwn(g_ctx);
   if(own_after < 1)
     {
      Signal_Log(g_ctx, "signal_finalized_unverified",
                 StringFormat("verified_own=0;lot=%.8f;requested_sl=%.10f", lot, sl_price));
      return;
     }
   Signal_Log(g_ctx, "signal_finalized",
              StringFormat("verified_own=%d;lot=%.8f;requested_sl=%.10f;pre_order_ask=%.10f;reward_multiple_requested=%.4f",
                           own_after, lot, sl_price, ask_reference, InpRewardRisk));
  }

int OnInit()
  {
   if(!Context_Init(g_ctx, InpMagicNumber, _Symbol, PERIOD_H1, InpMaxPositions,
                    InpDiagnosticMode))
      return INIT_FAILED;
   if(!MathIsValidNumber(InpRiskPerTrade) || InpRiskPerTrade <= 0.0)
      return INIT_FAILED;
   return INIT_SUCCEEDED;
  }

void OnDeinit(const int reason)
  {
  }

void OnTick()
  {
   // The first executable tick of a new H1 bar evaluates shift 1 only.
   if(!Context_IsNewBar(g_ctx))
      return;

   const datetime signal_time = iTime(_Symbol, PERIOD_H1, 1);
   const int own_positions = Ownership_CountOwn(g_ctx);
   const double had_owned_long = (own_positions > 0) ? 1.0 : 0.0;

   if(signal_time == 0)
     {
      LogSignalEval(0, "none", own_positions, 0.0, REASON_SIGNAL_TIME_UNAVAILABLE,
                    had_owned_long, 0.0, 0.0);
      return;
     }
   // Test-only declared bounds: lookback 5..7, reward 2.5..3.5.
   if(InpStopLookbackBars < 5 || InpStopLookbackBars > 7)
     {
      LogSignalEval(signal_time, "none", own_positions, 0.0,
                    REASON_INVALID_DIAGNOSTIC_LOOKBACK, had_owned_long, 0.0, 0.0);
      return;
     }
   if(!MathIsValidNumber(InpRewardRisk) || InpRewardRisk < 2.5 || InpRewardRisk > 3.5)
     {
      LogSignalEval(signal_time, "none", own_positions, 0.0,
                    REASON_INVALID_DIAGNOSTIC_REWARD, had_owned_long, 0.0, 0.0);
      return;
     }

   // Prior COMPLETED broker D1 bar preceding the signal bar's own day.
   // above_prior_d1_r2 stays 0.0 while the pivot is not computable.
   double above_prior_d1_r2 = 0.0;
   const int signal_day = iBarShift(_Symbol, PERIOD_D1, signal_time, false);
   if(signal_day >= 0)
     {
      const int previous_day = signal_day + 1;
      const double daily_high = iHigh(_Symbol, PERIOD_D1, previous_day);
      const double daily_low = iLow(_Symbol, PERIOD_D1, previous_day);
      const double daily_close = iClose(_Symbol, PERIOD_D1, previous_day);
      if(MathIsValidNumber(daily_high) && MathIsValidNumber(daily_low)
         && MathIsValidNumber(daily_close) && daily_high > 0.0 && daily_low > 0.0
         && daily_close > 0.0 && daily_high >= daily_low)
        {
         const double pivot = (daily_high + daily_low + daily_close) / 3.0;
         const double resistance_two = pivot + (daily_high - daily_low);
         const double signal_close = iClose(_Symbol, PERIOD_H1, 1);
         if(MathIsValidNumber(signal_close) && signal_close > 0.0)
           {
            // Strictly above only. There is deliberately no crossover
            // prerequisite and no hour filter.
            if(signal_close > resistance_two)
               above_prior_d1_r2 = 1.0;
           }
        }
     }

   // Stop/sizing executability is computed on EVERY evaluated bar, so
   // no-signal bars can truthfully report stop_valid=1 and an owned
   // long can truthfully report the plan it would have used.
   bool stop_executable = false;
   double stop_price = 0.0;
   double sized_lot = 0.0;
   double ask_reference = 0.0;

   double stop_close = 0.0;
   bool closes_valid = true;
   for(int lookback = 2; lookback <= InpStopLookbackBars + 1; lookback++)
     {
      const double prior_close = iClose(_Symbol, PERIOD_H1, lookback);
      if(!MathIsValidNumber(prior_close) || prior_close <= 0.0)
        {
         closes_valid = false;
         break;
        }
      if(stop_close == 0.0 || prior_close < stop_close)
         stop_close = prior_close;
     }

   MqlTick tick;
   const double tick_size = SymbolInfoDouble(_Symbol, SYMBOL_TRADE_TICK_SIZE);
   const double point = SymbolInfoDouble(_Symbol, SYMBOL_POINT);
   double normalized_stop = 0.0;
   if(closes_valid && SymbolInfoTick(_Symbol, tick) && MathIsValidNumber(tick.ask)
      && tick.ask > 0.0 && MathIsValidNumber(tick_size) && tick_size > 0.0
      && MathIsValidNumber(point) && point > 0.0
      && NormalizeLongStopToTick(stop_close, tick_size, normalized_stop))
     {
      const double distance = tick.ask - normalized_stop;
      if(MathIsValidNumber(distance) && distance > 0.0)
        {
         // Broker-step floor and below-minimum-lot refusal live inside
         // the kernel: an unexecutable plan returns 0.0 and is never
         // traded.
         const double planned_lot = Risk_LotForCashRisk(g_ctx, InpRiskPerTrade,
                                                        distance / point,
                                                        DesignMinLot, DesignMaxLot);
         if(MathIsValidNumber(planned_lot) && planned_lot > 0.0)
           {
            stop_executable = true;
            stop_price = normalized_stop;
            sized_lot = planned_lot;
            ask_reference = tick.ask;
           }
        }
     }
   const double stop_valid = stop_executable ? 1.0 : 0.0;

   // ---- Decision (one SIGNAL_EVAL per bar, emitted before any order).
   if(above_prior_d1_r2 != 1.0)
     {
      LogSignalEval(signal_time, "none", own_positions, 0.0, REASON_OK,
                    had_owned_long, above_prior_d1_r2, stop_valid);
      return;
     }
   if(own_positions != 0)
     {
      LogSignalEval(signal_time, "none", own_positions, 0.0, REASON_POSITION_EXISTS,
                    had_owned_long, above_prior_d1_r2, stop_valid);
      return;
     }
   if(!stop_executable)
     {
      LogSignalEval(signal_time, "none", own_positions, 0.0, REASON_SIZING_REFUSED,
                    had_owned_long, above_prior_d1_r2, stop_valid);
      return;
     }
   // One attempted bracket per signal candle; never a same-H1 reentry.
   if(g_last_attempt_signal_time == signal_time)
     {
      LogSignalEval(signal_time, "none", own_positions, 0.0, REASON_DUPLICATE_SIGNAL,
                    had_owned_long, above_prior_d1_r2, stop_valid);
      return;
     }
   if(Trade_IsBlocked())
     {
      LogSignalEval(signal_time, "none", own_positions, 0.0, REASON_KERNEL_BLOCKED,
                    had_owned_long, above_prior_d1_r2, stop_valid);
      return;
     }

   g_last_attempt_signal_time = signal_time;
   LogSignalEval(signal_time, "long", own_positions, sized_lot, REASON_OK,
                 had_owned_long, above_prior_d1_r2, stop_valid);

   // The kernel owns fill, TP finalization, recovery and the block
   // state. The fixed protective SL is placed with the order.
   const ENUM_TRADE_BRACKET_RESULT bracket_result =
      Trade_OpenLongPostFillBracket(g_ctx, sized_lot, stop_price, InpRewardRisk);
   if(bracket_result == TRADE_BRACKET_FINALIZED)
     {
      LogFinalization(sized_lot, stop_price, ask_reference);
      return;
     }
   // Any other outcome: nothing finalized, nothing claimed. The
   // kernel's own telemetry carries what did happen.
   Signal_Log(g_ctx, "signal_bracket_refused",
              StringFormat("result=%d;lot=%.8f;sl=%.10f", (int)bracket_result,
                           sized_lot, stop_price));
  }
