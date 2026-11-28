#property strict
#include "../Include/RTB/StrategyContext.mqh"
#include "../Include/RTB/PositionOwnership.mqh"
#include "../Include/RTB/RiskSizing.mqh"
#include "../Include/RTB/TradeManagement.mqh"
#include "../Include/RTB/SignalLogger.mqh"

// EA07 nr7 v3: chart-symbol M15/H1/H4/D1, closed-bar market confirmation.
// SL and TP are rounded to the nearest trade tick; TP is based on the
// dispatch quote and rounded SL, not a promise about the eventual fill.
// Cash risk is projected price-stop risk, not a realized-loss guarantee.
// Cooldown records confirmed fills only during this uninterrupted instance;
// attachment/restart has no durable proof of earlier fills or cooldown state.
// Missing clock evidence consumes no entry: resynchronize before evaluating
// a subsequent observed bar, without moving the bar watermark backwards.
// RTB_DEPENDENCY atr PERIOD_CURRENT g_atr 0 1 100
// RTB_DEPENDENCY ema PERIOD_CURRENT g_ema 0 1 56
// RTB_DEPENDENCY ema_prev PERIOD_CURRENT g_ema 0 6 56

input long InpMagicNumber = 2026120107;
input int InpMaxPositions = 1;
input double InpRiskPerTrade = 0.0;
input double InpFixedLot = 0.0;
input bool InpDiagnosticMode = false;
// Baseline 10; approved OAT alternatives 8 and 12.
input int stop_buffer_atr_x100 = 10;

SStrategyContext g_ctx;
int g_atr = INVALID_HANDLE;
int g_ema = INVALID_HANDLE;
datetime g_seen_bar = 0;
datetime g_entry_bar = 0;
bool g_clock_synced = false;
bool g_fault = false;
int g_cooldown = 0;
double g_rr = 0.0;

int OnInit()
  {
   if(stop_buffer_atr_x100 != 8 && stop_buffer_atr_x100 != 10 &&
      stop_buffer_atr_x100 != 12)
      return INIT_PARAMETERS_INCORRECT;
   if(InpMaxPositions != 1 || InpFixedLot != 0.0 ||
      !MathIsValidNumber(InpRiskPerTrade) || InpRiskPerTrade <= 0.0)
      return INIT_PARAMETERS_INCORRECT;
   if(_Period == PERIOD_M15) { g_cooldown = 10; g_rr = 1.5; }
   else if(_Period == PERIOD_H1) { g_cooldown = 6; g_rr = 2.0; }
   else if(_Period == PERIOD_H4) { g_cooldown = 6; g_rr = 2.0; }
   else if(_Period == PERIOD_D1) { g_cooldown = 4; g_rr = 2.0; }
   else return INIT_PARAMETERS_INCORRECT;
   if(!Context_Init(g_ctx, InpMagicNumber, _Symbol, _Period, InpMaxPositions, InpDiagnosticMode))
      return INIT_FAILED;
   g_atr = iATR(_Symbol, _Period, 14);
   if(g_atr == INVALID_HANDLE) return INIT_FAILED;
   g_ema = iMA(_Symbol, _Period, 50, 0, MODE_EMA, PRICE_CLOSE);
   if(g_ema == INVALID_HANDLE) return INIT_FAILED;
   MqlRates clock[];
   ArraySetAsSeries(clock, true);
   if(CopyRates(_Symbol, _Period, 0, 1, clock) == 1 && clock[0].time > 0)
     {
      g_seen_bar = clock[0].time;
      g_clock_synced = true;
     }
   return INIT_SUCCEEDED;
  }

void OnDeinit(const int reason)
  {
   if(g_atr != INVALID_HANDLE) IndicatorRelease(g_atr);
   if(g_ema != INVALID_HANDLE) IndicatorRelease(g_ema);
  }

void OnTick()
  {
   if(g_fault) return;
   MqlRates clock[];
   ArraySetAsSeries(clock, true);
   if(CopyRates(_Symbol, _Period, 0, 1, clock) != 1 || clock[0].time <= 0)
     { g_clock_synced = false; return; }
   datetime current = clock[0].time;
   if(!g_clock_synced)
     {
      if(current < g_seen_bar) return;
      if(current > g_seen_bar) g_seen_bar = current;
      g_clock_synced = true;
      return;
     }
   if(current < g_seen_bar) { g_clock_synced = false; return; }
   if(current <= g_seen_bar) return;
   g_seen_bar = current; // Consume the bar before any quote or data check.
   if(!Context_IsNewBar(g_ctx)) return;

   // Count actual chart bars, including bars for which evaluation was unavailable.
   if(g_entry_bar != 0)
     {
      MqlRates history[];
      ArraySetAsSeries(history, true);
      if(CopyRates(_Symbol, _Period, 0, g_cooldown + 1, history) != g_cooldown + 1) return;
      if(history[g_cooldown - 1].time <= g_entry_bar) return;
     }

   MqlTick tick;
   if(!SymbolInfoTick(_Symbol, tick) || tick.time <= 0 ||
      !MathIsValidNumber(tick.bid) || !MathIsValidNumber(tick.ask) ||
      tick.bid <= 0.0 || tick.ask < tick.bid || _Point <= 0.0) return;
   MqlRates bars[];
   ArraySetAsSeries(bars, true);
   if(CopyRates(_Symbol, _Period, 1, 10, bars) != 10) return;
   for(int b = 0; b < 10; b++)
      if(!MathIsValidNumber(bars[b].high) || !MathIsValidNumber(bars[b].low) ||
         !MathIsValidNumber(bars[b].close) || bars[b].low <= 0.0 ||
         bars[b].high < bars[b].low || bars[b].close < bars[b].low ||
         bars[b].close > bars[b].high) return;
   double atr[], ema[];
   ArraySetAsSeries(atr, true);
   ArraySetAsSeries(ema, true);
   // ATR shift 100 needs 14 true ranges plus their initial predecessor close.
   if(BarsCalculated(g_atr) < 115 || BarsCalculated(g_ema) < 56) return;
   if(CopyBuffer(g_atr, 0, 1, 100, atr) != 100 || CopyBuffer(g_ema, 0, 1, 6, ema) != 6) return;
   double sum = 0.0;
   for(int a = 0; a < 100; a++)
     {
      if(!MathIsValidNumber(atr[a]) || atr[a] == EMPTY_VALUE || atr[a] < 0.0) return;
      sum += atr[a];
     }
   if(!MathIsValidNumber(sum)) return;
   if(atr[0] > 2.0 * (sum / 100.0))
     {
      if(InpDiagnosticMode && MathIsValidNumber(ema[0]) && MathIsValidNumber(ema[5]) &&
         ema[0] != EMPTY_VALUE && ema[5] != EMPTY_VALUE && ema[0] > 0.0 && ema[5] > 0.0)
        {
         int own = 0, pending = 0;
         if(Trade_ReadOwnBook(g_ctx, own, pending))
            Signal_Log(g_ctx, "SIGNAL_EVAL", StringFormat("bar_time=%s;shift=1;signal=none;own_count=%d;max_positions=%d;lot=0;volatile=1", TimeToString(bars[0].time, TIME_DATE | TIME_SECONDS), own, InpMaxPositions));
        }
      return;
     }
   if(!MathIsValidNumber(ema[0]) || !MathIsValidNumber(ema[5]) ||
      ema[0] == EMPTY_VALUE || ema[5] == EMPTY_VALUE ||
      ema[0] <= 0.0 || ema[5] <= 0.0) return;

   int side = 0, chosen = 0;
   for(int k = 1; k <= 3; k++)
     {
      double range = bars[k].high - bars[k].low;
      if(range <= 0.0) continue;
      bool valid = true;
      for(int p = k + 1; p <= k + 6; p++)
         if(bars[p].high - bars[p].low < range) valid = false;
      for(int m = 1; m < k; m++)
         if(bars[m].close > bars[k].high || bars[m].close < bars[k].low) valid = false;
      if(!valid) continue;
      if(bars[0].close > bars[k].high && ema[0] > ema[5]) side = 1;
      else if(bars[0].close < bars[k].low && ema[0] < ema[5]) side = -1;
      if(side != 0) { chosen = k; break; }
     }
   if(side == 0) return;
   int own = 0, pending = 0;
   if(!Trade_ReadOwnBook(g_ctx, own, pending)) return;
   if(own != 0 || pending != 0 || Trade_IsBlocked()) return;
   double tick_size = SymbolInfoDouble(_Symbol, SYMBOL_TRADE_TICK_SIZE);
   if(!MathIsValidNumber(tick_size) || tick_size <= 0.0) return;
   double stop_buffer = stop_buffer_atr_x100 / 100.0;
   double raw_sl = side == 1 ? bars[chosen].low - stop_buffer * atr[0] : bars[chosen].high + stop_buffer * atr[0];
   double sl = NormalizeDouble(MathRound(raw_sl / tick_size) * tick_size, _Digits);
   double entry = side == 1 ? tick.ask : tick.bid;
   double distance = side == 1 ? entry - sl : sl - entry;
   double tp = NormalizeDouble(MathRound((entry + side * g_rr * distance) / tick_size) * tick_size, _Digits);
   if(!MathIsValidNumber(sl) || !MathIsValidNumber(tp) || distance <= 0.0 || sl <= 0.0 || tp <= 0.0 ||
      (side == 1 && (sl >= tick.bid || tp <= tick.ask)) ||
      (side == -1 && (sl <= tick.ask || tp >= tick.bid))) return;
   double lot = Risk_LotForCashRisk(g_ctx, InpRiskPerTrade, distance / _Point);
   if(!MathIsValidNumber(lot) || lot <= 0.0) return;
   if(InpDiagnosticMode)
      Signal_Log(g_ctx, "SIGNAL_EVAL", StringFormat("bar_time=%s;shift=1;signal=%s;own_count=%d;max_positions=%d;lot=%.8f;candidate=%d;close_above_high=%d;close_below_low=%d;ema_rising=%d;ema_falling=%d;volatile=0", TimeToString(bars[0].time, TIME_DATE | TIME_SECONDS), side == 1 ? "long" : "short", own, InpMaxPositions, lot, chosen, bars[0].close > bars[chosen].high, bars[0].close < bars[chosen].low, ema[0] > ema[5], ema[0] < ema[5]));
   if(side == 1)
     {
      const ENUM_TRADE_MARKET_RESULT result = Trade_OpenLongChecked(g_ctx, lot, sl, tp);
      if(result == TRADE_MARKET_FILLED) g_entry_bar = current;
      if(result == TRADE_MARKET_UNCERTAIN || result == TRADE_MARKET_REFUSED_BLOCKED) g_fault = true;
     }
   else
     {
      const ENUM_TRADE_MARKET_RESULT result = Trade_OpenShortChecked(g_ctx, lot, sl, tp);
      if(result == TRADE_MARKET_FILLED) g_entry_bar = current;
      if(result == TRADE_MARKET_UNCERTAIN || result == TRADE_MARKET_REFUSED_BLOCKED) g_fault = true;
     }
  }
