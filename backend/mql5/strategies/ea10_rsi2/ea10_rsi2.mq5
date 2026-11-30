#property strict
#include "../Include/RTB/StrategyContext.mqh"
#include "../Include/RTB/PositionOwnership.mqh"
#include "../Include/RTB/RiskSizing.mqh"
#include "../Include/RTB/TradeManagement.mqh"
#include "../Include/RTB/SignalLogger.mqh"

// Closed-bar RSI strategy. Cooldown persists only for this instance.
// Risk is projected price-stop risk, excluding costs and slippage.
// RTB_DEPENDENCY rsi2 PERIOD_CURRENT g_rsi 0 1 100
// RTB_DEPENDENCY ema PERIOD_CURRENT g_ema 0 1 200
// RTB_DEPENDENCY atr PERIOD_CURRENT g_atr 0 1 100
input long InpMagicNumber = 2026113010;
input int InpMaxPositions = 1;
input double InpRiskPerTrade = 50.0;
input double InpFixedLot = 0.0;
input bool InpDiagnosticMode = false;
input int Direction = 0;
input int RsiLo = 8;
input double SlAtrMult = 1.5;
input double RewardRisk = 1.0;
input int CooldownBars = 6;
input double VolatileAtrMult = 1.8;
input int VolatileLookback = 100;

SStrategyContext g_ctx;
int g_rsi = INVALID_HANDLE;
int g_ema = INVALID_HANDLE;
int g_atr = INVALID_HANDLE;
datetime g_seen_bar = 0;
datetime g_entry_bar = 0;
bool g_clock_synced = false;
bool g_fault = false;

int OnInit()
  {
   if(InpMaxPositions != 1 || InpFixedLot != 0.0 ||
      !MathIsValidNumber(InpRiskPerTrade) || InpRiskPerTrade <= 0.0 ||
      (Direction != 0 && Direction != 1) || RsiLo < 1 || RsiLo >= 50 ||
      !MathIsValidNumber(SlAtrMult) || SlAtrMult <= 0.0 ||
      !MathIsValidNumber(RewardRisk) || RewardRisk <= 0.0 ||
      CooldownBars < 0 || CooldownBars > 1000 || VolatileLookback < 1 || VolatileLookback > 1000 ||
      !MathIsValidNumber(VolatileAtrMult) || VolatileAtrMult <= 0.0) return INIT_PARAMETERS_INCORRECT;
   if(!Context_Init(g_ctx, InpMagicNumber, _Symbol, _Period, InpMaxPositions, InpDiagnosticMode)) return INIT_FAILED;
   g_rsi = iRSI(_Symbol, _Period, 2, PRICE_CLOSE);
   g_ema = iMA(_Symbol, _Period, 200, 0, MODE_EMA, PRICE_CLOSE);
   g_atr = iATR(_Symbol, _Period, 14);
   if(g_rsi == INVALID_HANDLE || g_ema == INVALID_HANDLE || g_atr == INVALID_HANDLE) return INIT_FAILED;
   MqlRates clock[];
   ArraySetAsSeries(clock, true);
   if(CopyRates(_Symbol, _Period, 0, 1, clock) == 1 && clock[0].time > 0)
     { g_seen_bar = clock[0].time; g_clock_synced = true; }
   return INIT_SUCCEEDED;
  }

void OnDeinit(const int reason)
  {
   if(g_rsi != INVALID_HANDLE) IndicatorRelease(g_rsi);
   if(g_ema != INVALID_HANDLE) IndicatorRelease(g_ema);
   if(g_atr != INVALID_HANDLE) IndicatorRelease(g_atr);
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
   g_seen_bar = current;
   if(!Context_IsNewBar(g_ctx)) return;
   MqlRates bars[];
   ArraySetAsSeries(bars, true);
   if(CopyRates(_Symbol, _Period, 0, 2, bars) != 2 || bars[1].time <= 0 ||
      !MathIsValidNumber(bars[1].close) || bars[1].close <= 0.0) return;
   int cool = 0;
   if(g_entry_bar != 0 && CooldownBars > 0)
     {
      MqlRates history[];
      ArraySetAsSeries(history, true);
      if(CopyRates(_Symbol, _Period, 0, CooldownBars + 1, history) != CooldownBars + 1) return;
      if(history[CooldownBars].time < g_entry_bar) cool = 1;
     }
   double atr[], rsi[], ema[];
   ArraySetAsSeries(atr, true);
   ArraySetAsSeries(rsi, true);
   ArraySetAsSeries(ema, true);
   if(BarsCalculated(g_atr) < VolatileLookback + 14 || BarsCalculated(g_rsi) < 100 ||
      BarsCalculated(g_ema) < 201) return;
   if(CopyBuffer(g_atr, 0, 1, VolatileLookback, atr) != VolatileLookback ||
      CopyBuffer(g_rsi, 0, 1, 1, rsi) != 1 || CopyBuffer(g_ema, 0, 1, 1, ema) != 1) return;
   double sum = 0.0;
   for(int a = 0; a < VolatileLookback; a++)
     {
      if(!MathIsValidNumber(atr[a]) || atr[a] == EMPTY_VALUE || atr[a] <= 0.0) return;
      sum += atr[a];
     }
   if(!MathIsValidNumber(sum) || !MathIsValidNumber(rsi[0]) || rsi[0] == EMPTY_VALUE ||
      rsi[0] < 0.0 || rsi[0] > 100.0 || !MathIsValidNumber(ema[0]) ||
      ema[0] == EMPTY_VALUE || ema[0] <= 0.0) return;
   const int hi = 100 - RsiLo;
   const int close_above_ema = bars[1].close > ema[0] ? 1 : 0;
   const int close_below_ema = bars[1].close < ema[0] ? 1 : 0;
   const int raw_buy = (Direction == 0 ? rsi[0] < RsiLo : rsi[0] > hi) && close_above_ema == 1 ? 1 : 0;
   const int raw_sell = (Direction == 0 ? rsi[0] > hi : rsi[0] < RsiLo) && close_below_ema == 1 ? 1 : 0;
   const int volatile_bar = atr[0] > VolatileAtrMult * (sum / VolatileLookback) ? 1 : 0;
   int side = 0;
   if(volatile_bar == 0 && raw_buy != raw_sell) side = raw_buy == 1 ? 1 : -1;
   int own = 0, pending = 0;
   if(!Trade_ReadOwnBook(g_ctx, own, pending)) return;
   const int flat = own == 0 && pending == 0 ? 1 : 0;
   if(side == 0 || flat == 0 || cool == 1 || Trade_IsBlocked())
     {
      if(InpDiagnosticMode) Signal_Log(g_ctx, "SIGNAL_EVAL", StringFormat("bar_time=%s;shift=1;signal=none;own_count=%d;max_positions=%d;lot=0;rsi2=%.8f;close_above_ema=%d;close_below_ema=%d;raw_buy=%d;raw_sell=%d;volatile_bar=%d;flat=%d;cool=%d", TimeToString(bars[1].time, TIME_DATE | TIME_SECONDS), own, InpMaxPositions, rsi[0], close_above_ema, close_below_ema, raw_buy, raw_sell, volatile_bar, flat, cool));
      return;
     }
   MqlTick tick;
   if(!SymbolInfoTick(_Symbol, tick) || tick.time <= 0 || !MathIsValidNumber(tick.bid) ||
      !MathIsValidNumber(tick.ask) || tick.bid <= 0.0 || tick.ask < tick.bid || _Point <= 0.0) return;
   double tick_size = SymbolInfoDouble(_Symbol, SYMBOL_TRADE_TICK_SIZE);
   if(!MathIsValidNumber(tick_size) || tick_size <= 0.0) return;
   const double entry = side == 1 ? tick.ask : tick.bid;
   const double raw_sl = entry - side * SlAtrMult * atr[0];
   const double sl_steps = raw_sl / tick_size;
   const double sl = NormalizeDouble((side == 1 ? MathFloor(sl_steps + 1e-8) : MathCeil(sl_steps - 1e-8)) * tick_size, _Digits);
   const double distance = side * (entry - sl);
   const double raw_tp = entry + side * RewardRisk * distance;
   const double tp = NormalizeDouble(MathRound(raw_tp / tick_size) * tick_size, _Digits);
   if(!MathIsValidNumber(sl) || !MathIsValidNumber(tp) || sl <= 0.0 || tp <= 0.0 || distance <= 0.0 ||
      side * (tp - entry) <= 0.0 || (side == 1 && sl >= tick.bid) || (side == -1 && sl <= tick.ask)) return;
   const double lot = Risk_LotForCashRisk(g_ctx, InpRiskPerTrade, distance / _Point);
   if(!MathIsValidNumber(lot) || lot <= 0.0) return;
   if(InpDiagnosticMode) Signal_Log(g_ctx, "SIGNAL_EVAL", StringFormat("bar_time=%s;shift=1;signal=%s;own_count=%d;max_positions=%d;lot=%.8f;rsi2=%.8f;close_above_ema=%d;close_below_ema=%d;raw_buy=%d;raw_sell=%d;volatile_bar=%d;flat=%d;cool=%d", TimeToString(bars[1].time, TIME_DATE | TIME_SECONDS), side == 1 ? "long" : "short", own, InpMaxPositions, lot, rsi[0], close_above_ema, close_below_ema, raw_buy, raw_sell, volatile_bar, flat, cool));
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
