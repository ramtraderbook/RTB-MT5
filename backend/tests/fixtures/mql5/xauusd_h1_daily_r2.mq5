//+------------------------------------------------------------------+
//| H1 previous-completed-broker-day R2 breakout (reusable fixture). |
//| This reviewed source contains no symbol, session, or cost         |
//| assumption. Campaign-safe cash-risk and lot bounds are declared.  |
//+------------------------------------------------------------------+
#include "../Include/RTB/StrategyContext.mqh"
#include "../Include/RTB/PositionOwnership.mqh"
#include "../Include/RTB/RiskSizing.mqh"
#include "../Include/RTB/TradeManagement.mqh"
#include "../Include/RTB/SignalLogger.mqh"

input long   InpMagicNumber    = 20260916;
input int    InpMaxPositions   = 1;
input double InpFixedLot;
input double InpRiskPerTrade   = 50.0;
input int InpStopLookbackBars = 6;
input double InpRewardRisk = 3.0;
input bool   InpDiagnosticMode = false;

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

void LogDecision(const datetime signal_time, const string signal, const int own_count,
                 const double lot, const ER2Reason reason)
  {
   Signal_Log(g_ctx, "SIGNAL_EVAL",
              StringFormat("bar_time=%s;shift=1;signal=%s;own_count=%d;max_positions=%d;lot=%.8f;reason=%d;condition=%d",
                           TimeToString(signal_time, TIME_DATE | TIME_MINUTES), signal,
                           own_count, InpMaxPositions, lot, (int)reason, (int)reason));
  }

int OnInit()
  {
   if(!Context_Init(g_ctx, InpMagicNumber, _Symbol, PERIOD_H1, InpMaxPositions, InpDiagnosticMode))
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
   if(signal_time == 0)
     {
      LogDecision(0, "none", 0, 0.0, REASON_SIGNAL_TIME_UNAVAILABLE);
      return;
     }
   if(InpStopLookbackBars < 5 || InpStopLookbackBars > 7)
     {
      LogDecision(signal_time, "none", 0, 0.0, REASON_INVALID_DIAGNOSTIC_LOOKBACK);
      return;
     }
   if(!MathIsValidNumber(InpRewardRisk) || InpRewardRisk <= 0.0
      || InpRewardRisk < 2.5 || InpRewardRisk > 3.5)
     {
      LogDecision(signal_time, "none", 0, 0.0, REASON_INVALID_DIAGNOSTIC_REWARD);
      return;
     }

   const int signal_day = iBarShift(_Symbol, PERIOD_D1, signal_time, false);
   if(signal_day < 0)
     {
      LogDecision(signal_time, "none", 0, 0.0, REASON_INSUFFICIENT_HISTORY);
      return;
     }
   const int previous_day = signal_day + 1;
   const double daily_high = iHigh(_Symbol, PERIOD_D1, previous_day);
   const double daily_low = iLow(_Symbol, PERIOD_D1, previous_day);
   const double daily_close = iClose(_Symbol, PERIOD_D1, previous_day);
   if(!MathIsValidNumber(daily_high) || !MathIsValidNumber(daily_low)
      || !MathIsValidNumber(daily_close) || daily_high <= 0.0 || daily_low <= 0.0
      || daily_close <= 0.0 || daily_high < daily_low)
     {
      LogDecision(signal_time, "none", 0, 0.0, REASON_INSUFFICIENT_HISTORY);
      return;
     }

   const double pivot = (daily_high + daily_low + daily_close) / 3.0;
   const double resistance_two = pivot + (daily_high - daily_low);
   const double signal_close = iClose(_Symbol, PERIOD_H1, 1);
   if(!MathIsValidNumber(signal_close) || signal_close <= 0.0)
     {
      LogDecision(signal_time, "none", 0, 0.0, REASON_INSUFFICIENT_HISTORY);
      return;
     }
   // Strictly above only. There is deliberately no crossover prerequisite.
   if(!(signal_close > resistance_two))
     {
      LogDecision(signal_time, "none", 0, 0.0, REASON_OK);
      return;
     }

   const int own_positions = Ownership_CountOwn(g_ctx);
   if(own_positions != 0)
     {
      LogDecision(signal_time, "none", own_positions, 0.0, REASON_POSITION_EXISTS);
      return;
     }
   if(g_last_attempt_signal_time == signal_time)
     {
      LogDecision(signal_time, "none", own_positions, 0.0, REASON_DUPLICATE_SIGNAL);
      return;
     }
   if(Trade_IsBlocked())
     {
      LogDecision(signal_time, "none", own_positions, 0.0, REASON_KERNEL_BLOCKED);
      return;
     }

   double stop_close = 0.0;
   for(int lookback = 2; lookback <= InpStopLookbackBars + 1; lookback++)
     {
      const double prior_close = iClose(_Symbol, PERIOD_H1, lookback);
      if(!MathIsValidNumber(prior_close) || prior_close <= 0.0)
        {
         LogDecision(signal_time, "none", own_positions, 0.0, REASON_INSUFFICIENT_HISTORY);
         return;
        }
      if(stop_close == 0.0 || prior_close < stop_close)
         stop_close = prior_close;
     }

   MqlTick tick;
   const double tick_size = SymbolInfoDouble(_Symbol, SYMBOL_TRADE_TICK_SIZE);
   double stop_price = 0.0;
   if(!SymbolInfoTick(_Symbol, tick) || !MathIsValidNumber(tick.ask) || tick.ask <= 0.0
      || !NormalizeLongStopToTick(stop_close, tick_size, stop_price))
     {
      LogDecision(signal_time, "none", own_positions, 0.0, REASON_INVALID_TICK_SIZE);
      return;
     }
   // Sizing uses the actual first executable ask and the original normalized SL.
   const double distance = tick.ask - stop_price;
   if(!MathIsValidNumber(distance) || distance <= 0.0)
     {
      LogDecision(signal_time, "none", own_positions, 0.0, REASON_NORMALIZATION_INVALID);
      return;
     }
   if(!MathIsValidNumber(InpRiskPerTrade) || InpRiskPerTrade <= 0.0)
     {
      LogDecision(signal_time, "none", own_positions, 0.0, REASON_INVALID_RISK);
      return;
     }

   const double point = SymbolInfoDouble(_Symbol, SYMBOL_POINT);
   if(!MathIsValidNumber(point) || point <= 0.0)
     {
      LogDecision(signal_time, "none", own_positions, 0.0, REASON_INVALID_DISTANCE);
      return;
     }
   const double lot = Risk_LotForCashRisk(g_ctx, InpRiskPerTrade, distance / point,
                                           DesignMinLot, DesignMaxLot);
   if(!MathIsValidNumber(lot) || lot <= 0.0)
     {
      LogDecision(signal_time, "none", own_positions, 0.0, REASON_SIZING_REFUSED);
      return;
     }

   // One attempted bracket per signal candle. The kernel owns fill, TP, recovery and block.
   g_last_attempt_signal_time = signal_time;
   ENUM_TRADE_BRACKET_RESULT bracket_result = Trade_OpenLongPostFillBracket(
      g_ctx, lot, stop_price, InpRewardRisk);
   if(bracket_result == TRADE_BRACKET_FINALIZED)
     {
      LogDecision(signal_time, "long", own_positions, lot, REASON_BRACKET_FINALIZED);
      return;
     }
   if(bracket_result == TRADE_BRACKET_CLOSED_VERIFIED)
     {
      LogDecision(signal_time, "none", own_positions, lot, REASON_CLOSED_VERIFIED);
      return;
     }
   if(bracket_result == TRADE_BRACKET_CLOSE_UNCONFIRMED_ESCALATED)
     {
      LogDecision(signal_time, "none", own_positions, lot, REASON_CLOSE_UNCONFIRMED_ESCALATED);
      return;
     }
   if(bracket_result == TRADE_BRACKET_REFUSED_BLOCKED)
     {
      LogDecision(signal_time, "none", own_positions, lot, REASON_KERNEL_BLOCKED);
      return;
     }
   LogDecision(signal_time, "none", own_positions, lot, REASON_BRACKET_REFUSED);
  }
