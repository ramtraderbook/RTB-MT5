#property strict
#include "../Include/RTB/StrategyContext.mqh"
#include "../Include/RTB/PositionOwnership.mqh"
#include "../Include/RTB/RiskSizing.mqh"
#include "../Include/RTB/TradeManagement.mqh"
#include "../Include/RTB/SignalLogger.mqh"

// Closed-bar Heikin-Ashi reversal confirmed by a stochastic extreme.
// Heikin-Ashi and stochastic are computed in code from chart-period rates.
// Cooldown persists only for this instance.
// Risk is projected price-stop risk, excluding costs and slippage.
// RTB_DEPENDENCY atr PERIOD_CURRENT g_atr 0 1 100
input long InpMagicNumber = 2026113013;
input int InpMaxPositions = 1;
input double InpRiskPerTrade = 50.0;
input double InpFixedLot = 0.0;
input bool InpDiagnosticMode = false;
input int StochLevel = 40;
input int MinCounterBars = 3;
input int StochPeriod = 14;
input int StochSmooth = 7;
input int StochSignal = 3;
input int SlLookback = 5;
input double SlAtrBuffer = 0.1;
input double RewardRisk = 2.0;
input int CooldownBars = 6;
input double VolatileAtrMult = 1.8;
input int VolatileLookback = 100;

const int HA_WARMUP = 300;

SStrategyContext g_ctx;
int g_atr = INVALID_HANDLE;
datetime g_seen_bar = 0;
datetime g_entry_bar = 0;
bool g_clock_synced = false;
bool g_fault = false;

// Raw stochastic at series index t: (C - lowest low) / (highest high - lowest low) * 100.
double RawStochastic(const MqlRates &rates[], const int t)
  {
   double lowest = rates[t].low;
   double highest = rates[t].high;
   for(int j = t + 1; j < t + StochPeriod; j++)
     {
      if(rates[j].low < lowest) lowest = rates[j].low;
      if(rates[j].high > highest) highest = rates[j].high;
     }
   const double range = highest - lowest;
   if(!(range > 0.0)) return 50.0;
   return (rates[t].close - lowest) / range * 100.0;
  }

// %K at series index t: SMA(StochSmooth) of the raw stochastic.
double SmoothedK(const MqlRates &rates[], const int t)
  {
   double sum = 0.0;
   for(int m = 0; m < StochSmooth; m++) sum += RawStochastic(rates, t + m);
   return sum / StochSmooth;
  }

int OnInit()
  {
   if(InpMaxPositions != 1 || InpFixedLot != 0.0 ||
      !MathIsValidNumber(InpRiskPerTrade) || InpRiskPerTrade <= 0.0 ||
      StochLevel < 1 || StochLevel >= 50 || MinCounterBars < 1 || MinCounterBars > 50 ||
      StochPeriod < 1 || StochPeriod > 100 || StochSmooth < 1 || StochSmooth > 100 ||
      StochSignal < 1 || StochSignal > 100 || SlLookback < 1 || SlLookback > 100 ||
      !MathIsValidNumber(SlAtrBuffer) || SlAtrBuffer < 0.0 ||
      !MathIsValidNumber(RewardRisk) || RewardRisk <= 0.0 ||
      CooldownBars < 0 || CooldownBars > 1000 || VolatileLookback < 1 || VolatileLookback > 1000 ||
      !MathIsValidNumber(VolatileAtrMult) || VolatileAtrMult <= 0.0) return INIT_PARAMETERS_INCORRECT;
   if(2 + MinCounterBars + 1 >= HA_WARMUP ||
      2 + StochSmooth + StochSignal + StochPeriod >= HA_WARMUP) return INIT_PARAMETERS_INCORRECT;
   if(!Context_Init(g_ctx, InpMagicNumber, _Symbol, _Period, InpMaxPositions, InpDiagnosticMode)) return INIT_FAILED;
   g_atr = iATR(_Symbol, _Period, 14);
   if(g_atr == INVALID_HANDLE) return INIT_FAILED;
   MqlRates clock[];
   ArraySetAsSeries(clock, true);
   if(CopyRates(_Symbol, _Period, 0, 1, clock) == 1 && clock[0].time > 0)
     { g_seen_bar = clock[0].time; g_clock_synced = true; }
   return INIT_SUCCEEDED;
  }

void OnDeinit(const int reason)
  {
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
   // bars[0] is the closed signal bar i (shift 1), bars[1] is i-1, bars[2] is i-2.
   MqlRates bars[];
   ArraySetAsSeries(bars, true);
   if(CopyRates(_Symbol, _Period, 1, HA_WARMUP, bars) != HA_WARMUP || bars[0].time <= 0) return;
   for(int b = 0; b < HA_WARMUP; b++)
      if(!MathIsValidNumber(bars[b].open) || !MathIsValidNumber(bars[b].high) ||
         !MathIsValidNumber(bars[b].low) || !MathIsValidNumber(bars[b].close) ||
         bars[b].low <= 0.0 || bars[b].high < bars[b].low) return;
   int cool = 0;
   if(g_entry_bar != 0 && CooldownBars > 0)
     {
      MqlRates history[];
      ArraySetAsSeries(history, true);
      if(CopyRates(_Symbol, _Period, 0, CooldownBars + 1, history) != CooldownBars + 1) return;
      if(history[CooldownBars].time < g_entry_bar) cool = 1;
     }
   double atr[];
   ArraySetAsSeries(atr, true);
   if(BarsCalculated(g_atr) < VolatileLookback + 14) return;
   if(CopyBuffer(g_atr, 0, 1, VolatileLookback, atr) != VolatileLookback) return;
   double sum = 0.0;
   for(int a = 0; a < VolatileLookback; a++)
     {
      if(!MathIsValidNumber(atr[a]) || atr[a] == EMPTY_VALUE || atr[a] <= 0.0) return;
      sum += atr[a];
     }
   if(!MathIsValidNumber(sum)) return;
   // Heikin-Ashi from the oldest copied bar: first haOpen = (O + C) / 2.
   int ha_dir[];
   ArrayResize(ha_dir, HA_WARMUP);
   double ha_open = (bars[HA_WARMUP - 1].open + bars[HA_WARMUP - 1].close) / 2.0;
   double ha_close = (bars[HA_WARMUP - 1].open + bars[HA_WARMUP - 1].high + bars[HA_WARMUP - 1].low + bars[HA_WARMUP - 1].close) / 4.0;
   ha_dir[HA_WARMUP - 1] = ha_close > ha_open ? 1 : (ha_close < ha_open ? -1 : 0);
   for(int h = HA_WARMUP - 2; h >= 0; h--)
     {
      ha_open = (ha_open + ha_close) / 2.0;
      ha_close = (bars[h].open + bars[h].high + bars[h].low + bars[h].close) / 4.0;
      ha_dir[h] = ha_close > ha_open ? 1 : (ha_close < ha_open ? -1 : 0);
     }
   // Consecutive opposite Heikin-Ashi bars ending at i-2.
   int bear_run = 0, bull_run = 0;
   for(int r = 2; r < HA_WARMUP && ha_dir[r] == -1; r++) bear_run++;
   for(int r = 2; r < HA_WARMUP && ha_dir[r] == 1; r++) bull_run++;
   const int ha_bull_1 = ha_dir[1] == 1 ? 1 : 0;
   const int ha_bull_0 = ha_dir[0] == 1 ? 1 : 0;
   const int ha_bear_1 = ha_dir[1] == -1 ? 1 : 0;
   const int ha_bear_0 = ha_dir[0] == -1 ? 1 : 0;
   const int buy_pattern = bear_run >= MinCounterBars && ha_bull_1 == 1 && ha_bull_0 == 1 ? 1 : 0;
   const int sell_pattern = bull_run >= MinCounterBars && ha_bear_1 == 1 && ha_bear_0 == 1 ? 1 : 0;
   // %K of bar i-2; %D = SMA(StochSignal) of %K is computed for reference only.
   const double stoch_k = SmoothedK(bars, 2);
   double d_sum = 0.0;
   for(int s = 0; s < StochSignal; s++) d_sum += SmoothedK(bars, 2 + s);
   const double stoch_d = d_sum / StochSignal;
   if(!MathIsValidNumber(stoch_k) || !MathIsValidNumber(stoch_d)) return;
   const int raw_buy = buy_pattern == 1 && stoch_k <= StochLevel ? 1 : 0;
   const int raw_sell = sell_pattern == 1 && stoch_k >= 100 - StochLevel ? 1 : 0;
   const int volatile_bar = atr[0] > VolatileAtrMult * (sum / VolatileLookback) ? 1 : 0;
   int side = 0;
   if(volatile_bar == 0 && raw_buy != raw_sell) side = raw_buy == 1 ? 1 : -1;
   int own = 0, pending = 0;
   if(!Trade_ReadOwnBook(g_ctx, own, pending)) return;
   const int flat = own == 0 && pending == 0 ? 1 : 0;
   if(side == 0 || flat == 0 || cool == 1 || Trade_IsBlocked())
     {
      if(InpDiagnosticMode) Signal_Log(g_ctx, "SIGNAL_EVAL", StringFormat("bar_time=%s;shift=1;signal=none;own_count=%d;max_positions=%d;lot=0;stoch_k=%.8f;stoch_d=%.8f;bear_run=%d;bull_run=%d;buy_pattern=%d;sell_pattern=%d;raw_buy=%d;raw_sell=%d;volatile_bar=%d;flat=%d;cool=%d", TimeToString(bars[0].time, TIME_DATE | TIME_SECONDS), own, InpMaxPositions, stoch_k, stoch_d, bear_run, bull_run, buy_pattern, sell_pattern, raw_buy, raw_sell, volatile_bar, flat, cool));
      return;
     }
   // Stop at the real extreme of the last SlLookback closed bars, buffered by ATR.
   double extreme = side == 1 ? bars[0].low : bars[0].high;
   for(int x = 1; x < SlLookback; x++)
     {
      if(side == 1 && bars[x].low < extreme) extreme = bars[x].low;
      if(side == -1 && bars[x].high > extreme) extreme = bars[x].high;
     }
   MqlTick tick;
   if(!SymbolInfoTick(_Symbol, tick) || tick.time <= 0 || !MathIsValidNumber(tick.bid) ||
      !MathIsValidNumber(tick.ask) || tick.bid <= 0.0 || tick.ask < tick.bid || _Point <= 0.0) return;
   double tick_size = SymbolInfoDouble(_Symbol, SYMBOL_TRADE_TICK_SIZE);
   if(!MathIsValidNumber(tick_size) || tick_size <= 0.0) return;
   const double entry = side == 1 ? tick.ask : tick.bid;
   const double raw_sl = extreme - side * SlAtrBuffer * atr[0];
   const double sl_steps = raw_sl / tick_size;
   const double sl = NormalizeDouble((side == 1 ? MathFloor(sl_steps + 1e-8) : MathCeil(sl_steps - 1e-8)) * tick_size, _Digits);
   const double distance = side * (entry - sl);
   const double raw_tp = entry + side * RewardRisk * distance;
   const double tp = NormalizeDouble(MathRound(raw_tp / tick_size) * tick_size, _Digits);
   if(!MathIsValidNumber(sl) || !MathIsValidNumber(tp) || sl <= 0.0 || tp <= 0.0 || distance <= 0.0 ||
      side * (tp - entry) <= 0.0 || (side == 1 && sl >= tick.bid) || (side == -1 && sl <= tick.ask)) return;
   const double lot = Risk_LotForCashRisk(g_ctx, InpRiskPerTrade, distance / _Point);
   if(!MathIsValidNumber(lot) || lot <= 0.0) return;
   if(InpDiagnosticMode) Signal_Log(g_ctx, "SIGNAL_EVAL", StringFormat("bar_time=%s;shift=1;signal=%s;own_count=%d;max_positions=%d;lot=%.8f;stoch_k=%.8f;stoch_d=%.8f;bear_run=%d;bull_run=%d;buy_pattern=%d;sell_pattern=%d;raw_buy=%d;raw_sell=%d;volatile_bar=%d;flat=%d;cool=%d", TimeToString(bars[0].time, TIME_DATE | TIME_SECONDS), side == 1 ? "long" : "short", own, InpMaxPositions, lot, stoch_k, stoch_d, bear_run, bull_run, buy_pattern, sell_pattern, raw_buy, raw_sell, volatile_bar, flat, cool));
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
