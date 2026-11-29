#property strict
#include "../Include/RTB/StrategyContext.mqh"
#include "../Include/RTB/PositionOwnership.mqh"
#include "../Include/RTB/RiskSizing.mqh"
#include "../Include/RTB/TradeManagement.mqh"
#include "../Include/RTB/SignalLogger.mqh"

// EA09 failbreak V0: failed-breakout reversal on the attached chart's closed bars.
// Portable: no symbol, timeframe or date is fixed. Cash risk is projected
// price-stop risk before costs, gaps and slippage, not a realized-loss limit.
// The cooldown is tracked only within this uninterrupted instance.
// RTB_DEPENDENCY atr PERIOD_CURRENT g_atr 0 1 50
// RTB_DEPENDENCY adx PERIOD_CURRENT g_adx 0 1 100

input long InpMagicNumber = 2026112909;
input int InpMaxPositions = 1;
input double InpRiskPerTrade = 50.0;
input double InpFixedLot = 0.0;
input bool InpDiagnosticMode = false;
input int LookbackBars = 32;
input int ReturnBars = 3;
input double RewardRisk = 1.8;
input int CooldownBars = 8;
input double AtrPad = 0.15;
input double AdxThreshold = 25.0;

SStrategyContext g_ctx;
int g_atr = INVALID_HANDLE;
int g_adx = INVALID_HANDLE;
datetime g_seen_bar = 0;
datetime g_entry_bar = 0;
bool g_clock_synced = false;
bool g_fault = false;

int OnInit()
  {
   if(InpMaxPositions != 1 || InpFixedLot != 0.0 ||
      !MathIsValidNumber(InpRiskPerTrade) || InpRiskPerTrade <= 0.0 ||
      LookbackBars < 5 || LookbackBars > 200 || ReturnBars < 1 || ReturnBars > 3 ||
      !MathIsValidNumber(RewardRisk) || RewardRisk <= 0.0 ||
      CooldownBars < 0 || CooldownBars > 100 ||
      !MathIsValidNumber(AtrPad) || AtrPad < 0.0 ||
      !MathIsValidNumber(AdxThreshold) || AdxThreshold <= 0.0 || AdxThreshold >= 100.0)
      return INIT_PARAMETERS_INCORRECT;
   if(!Context_Init(g_ctx, InpMagicNumber, _Symbol, _Period, InpMaxPositions, InpDiagnosticMode))
      return INIT_FAILED;
   g_atr = iATR(_Symbol, _Period, 14);
   if(g_atr == INVALID_HANDLE) return INIT_FAILED;
   g_adx = iADXWilder(_Symbol, _Period, 14);
   if(g_adx == INVALID_HANDLE) return INIT_FAILED;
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
   if(g_adx != INVALID_HANDLE) IndicatorRelease(g_adx);
  }

// Shift of the most recent failed breakout for one side, or 0 when none.
// Series shift 1 is the signal bar i; candidates j are shifts 2..ReturnBars+1.
int FailedBreakShift(const MqlRates &bars[], const int side, double &level)
  {
   for(int j = 2; j <= ReturnBars + 1; j++)
     {
      double extreme = side == 1 ? bars[j + 1].low : bars[j + 1].high;
      for(int p = j + 2; p <= j + LookbackBars; p++)
         extreme = side == 1 ? MathMin(extreme, bars[p].low) : MathMax(extreme, bars[p].high);
      if(side == 1 ? bars[j].close >= extreme : bars[j].close <= extreme) continue;
      bool held = true;
      for(int m = 2; m < j; m++)
         if(side == 1 ? bars[m].close > extreme : bars[m].close < extreme) held = false;
      if(!held) continue;
      if(side == 1 ? bars[1].close > extreme : bars[1].close < extreme)
        {
         level = extreme;
         return j;
        }
     }
   return 0;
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

   const int needed = ReturnBars + LookbackBars + 2;
   MqlRates bars[];
   ArraySetAsSeries(bars, true);
   if(CopyRates(_Symbol, _Period, 0, needed, bars) != needed) return;
   for(int b = 1; b < needed; b++)
      if(!MathIsValidNumber(bars[b].high) || !MathIsValidNumber(bars[b].low) ||
         !MathIsValidNumber(bars[b].close) || bars[b].low <= 0.0 ||
         bars[b].high < bars[b].low || bars[b].close < bars[b].low ||
         bars[b].close > bars[b].high) return;

   // Skip CooldownBars signal bars after the bar whose entry was confirmed.
   int cool = 0;
   if(g_entry_bar != 0)
     {
      MqlRates history[];
      ArraySetAsSeries(history, true);
      if(CopyRates(_Symbol, _Period, 0, CooldownBars + 2, history) != CooldownBars + 2) return;
      if(history[CooldownBars + 1].time < g_entry_bar) cool = 1;
     }

   double atr[], adx[];
   ArraySetAsSeries(atr, true);
   ArraySetAsSeries(adx, true);
   if(BarsCalculated(g_atr) < 50 || BarsCalculated(g_adx) < 100) return;
   if(CopyBuffer(g_atr, 0, 1, 1, atr) != 1 || CopyBuffer(g_adx, 0, 1, 1, adx) != 1) return;
   if(!MathIsValidNumber(atr[0]) || atr[0] == EMPTY_VALUE || atr[0] <= 0.0 ||
      !MathIsValidNumber(adx[0]) || adx[0] == EMPTY_VALUE || adx[0] < 0.0) return;

   double buy_level = 0.0, sell_level = 0.0;
   const int buy_shift = FailedBreakShift(bars, 1, buy_level);
   const int sell_shift = FailedBreakShift(bars, -1, sell_level);
   const int raw_buy = buy_shift > 0 ? 1 : 0;
   const int raw_sell = sell_shift > 0 ? 1 : 0;
   const int trend = adx[0] >= AdxThreshold ? 1 : 0;
   int side = 0;
   if(trend == 0 && raw_buy != raw_sell) side = raw_buy == 1 ? 1 : -1;

   int own = 0, pending = 0;
   if(!Trade_ReadOwnBook(g_ctx, own, pending)) return;
   const int flat = own == 0 && pending == 0 ? 1 : 0;
   if(side == 0 || flat == 0 || cool == 1 || Trade_IsBlocked())
     {
      if(InpDiagnosticMode) Signal_Log(g_ctx, "SIGNAL_EVAL", StringFormat("bar_time=%s;shift=1;signal=none;own_count=%d;max_positions=%d;lot=0;raw_buy=%d;raw_sell=%d;trend=%d;flat=%d;cool=%d", TimeToString(bars[1].time, TIME_DATE | TIME_SECONDS), own, InpMaxPositions, raw_buy, raw_sell, trend, flat, cool));
      return;
     }

   MqlTick tick;
   if(!SymbolInfoTick(_Symbol, tick) || tick.time <= 0 ||
      !MathIsValidNumber(tick.bid) || !MathIsValidNumber(tick.ask) ||
      tick.bid <= 0.0 || tick.ask < tick.bid || _Point <= 0.0) return;
   double tick_size = SymbolInfoDouble(_Symbol, SYMBOL_TRADE_TICK_SIZE);
   if(!MathIsValidNumber(tick_size) || tick_size <= 0.0) return;
   const int j = side == 1 ? buy_shift : sell_shift;
   double extreme = side == 1 ? bars[1].low : bars[1].high;
   for(int s = 2; s <= j; s++)
      extreme = side == 1 ? MathMin(extreme, bars[s].low) : MathMax(extreme, bars[s].high);
   const double raw_sl = extreme - side * AtrPad * atr[0];
   // Round the stop outward so the padding is never reduced.
   const double sl_steps = raw_sl / tick_size;
   const double sl = NormalizeDouble((side == 1 ? MathFloor(sl_steps + 1e-8) : MathCeil(sl_steps - 1e-8)) * tick_size, _Digits);
   const double entry = side == 1 ? tick.ask : tick.bid;
   const double distance = side == 1 ? entry - sl : sl - entry;
   const double tp = NormalizeDouble(MathRound((entry + side * RewardRisk * distance) / tick_size) * tick_size, _Digits);
   if(!MathIsValidNumber(sl) || !MathIsValidNumber(tp) || distance <= 0.0 || sl <= 0.0 || tp <= 0.0 ||
      (side == 1 && (sl >= tick.bid || tp <= tick.ask)) ||
      (side == -1 && (sl <= tick.ask || tp >= tick.bid))) return;
   const double lot = Risk_LotForCashRisk(g_ctx, InpRiskPerTrade, distance / _Point);
   if(!MathIsValidNumber(lot) || lot <= 0.0) return;
   if(InpDiagnosticMode) Signal_Log(g_ctx, "SIGNAL_EVAL", StringFormat("bar_time=%s;shift=1;signal=%s;own_count=%d;max_positions=%d;lot=%.8f;raw_buy=%d;raw_sell=%d;trend=%d;flat=%d;cool=%d", TimeToString(bars[1].time, TIME_DATE | TIME_SECONDS), side == 1 ? "long" : "short", own, InpMaxPositions, lot, raw_buy, raw_sell, trend, flat, cool));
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
