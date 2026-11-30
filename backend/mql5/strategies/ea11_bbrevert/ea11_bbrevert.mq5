#property strict
#include "../Include/RTB/StrategyContext.mqh"
#include "../Include/RTB/PositionOwnership.mqh"
#include "../Include/RTB/RiskSizing.mqh"
#include "../Include/RTB/TradeManagement.mqh"
#include "../Include/RTB/SignalLogger.mqh"

// Closed-bar mean reversion. Cooldown persists only for this instance.
// Risk is projected price-stop risk, excluding costs and slippage.
// RTB_DEPENDENCY middle PERIOD_CURRENT g_bands 0 1 100
// RTB_DEPENDENCY upper PERIOD_CURRENT g_bands 1 1 100
// RTB_DEPENDENCY lower PERIOD_CURRENT g_bands 2 1 100
// RTB_DEPENDENCY rsi PERIOD_CURRENT g_rsi 0 1 100
// RTB_DEPENDENCY adx PERIOD_CURRENT g_adx 0 1 100
// RTB_DEPENDENCY atr PERIOD_CURRENT g_atr 0 1 100
input long InpMagicNumber = 2026112911;
input int InpMaxPositions = 1;
input double InpRiskPerTrade = 50.0;
input double InpFixedLot = 0.0;
input bool InpDiagnosticMode = false;
input int BbPeriod = 20;
input double BbDeviation = 2.0;
input double AdxMax = 20.0;
input int CooldownBars = 6;
input double VolatileAtrMult = 1.5;
input int VolatileLookback = 100;
input double RsiBuyMax = 40.0;
input double RsiSellMin = 60.0;
input double SlAtrBuffer = 0.3;
input double MinRiskAtr = 0.5;
input double MaxRiskAtr = 3.0;
input double MinRR = 1.0;

SStrategyContext g_ctx;
int g_bands = INVALID_HANDLE;
int g_rsi = INVALID_HANDLE;
int g_adx = INVALID_HANDLE;
int g_atr = INVALID_HANDLE;
datetime g_seen_bar = 0;
datetime g_entry_bar = 0;
bool g_clock_synced = false;
bool g_fault = false;

int OnInit()
  {
   if(InpMaxPositions != 1 || InpFixedLot != 0.0 ||
      !MathIsValidNumber(InpRiskPerTrade) || InpRiskPerTrade <= 0.0 ||
      BbPeriod < 2 || BbPeriod > 500 || !MathIsValidNumber(BbDeviation) || BbDeviation <= 0.0 ||
      !MathIsValidNumber(AdxMax) || AdxMax <= 0.0 || AdxMax > 100.0 ||
      CooldownBars < 0 || CooldownBars > 1000 || VolatileLookback < 1 || VolatileLookback > 1000 ||
      !MathIsValidNumber(VolatileAtrMult) || VolatileAtrMult <= 0.0 ||
      !MathIsValidNumber(RsiBuyMax) || RsiBuyMax <= 0.0 || RsiBuyMax > 100.0 ||
      !MathIsValidNumber(RsiSellMin) || RsiSellMin < 0.0 || RsiSellMin >= 100.0 ||
      !MathIsValidNumber(SlAtrBuffer) || SlAtrBuffer < 0.0 ||
      !MathIsValidNumber(MinRiskAtr) || MinRiskAtr <= 0.0 ||
      !MathIsValidNumber(MaxRiskAtr) || MaxRiskAtr < MinRiskAtr ||
      !MathIsValidNumber(MinRR) || MinRR <= 0.0) return INIT_PARAMETERS_INCORRECT;
   if(!Context_Init(g_ctx, InpMagicNumber, _Symbol, _Period, InpMaxPositions, InpDiagnosticMode)) return INIT_FAILED;
   g_bands = iBands(_Symbol, _Period, BbPeriod, 0, BbDeviation, PRICE_CLOSE);
   g_rsi = iRSI(_Symbol, _Period, 14, PRICE_CLOSE);
   g_adx = iADX(_Symbol, _Period, 14);
   g_atr = iATR(_Symbol, _Period, 14);
   if(g_bands == INVALID_HANDLE || g_rsi == INVALID_HANDLE || g_adx == INVALID_HANDLE || g_atr == INVALID_HANDLE) return INIT_FAILED;
   MqlRates clock[];
   ArraySetAsSeries(clock, true);
   if(CopyRates(_Symbol, _Period, 0, 1, clock) == 1 && clock[0].time > 0)
     { g_seen_bar = clock[0].time; g_clock_synced = true; }
   return INIT_SUCCEEDED;
  }

void OnDeinit(const int reason)
  {
   if(g_bands != INVALID_HANDLE) IndicatorRelease(g_bands);
   if(g_rsi != INVALID_HANDLE) IndicatorRelease(g_rsi);
   if(g_adx != INVALID_HANDLE) IndicatorRelease(g_adx);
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
      !MathIsValidNumber(bars[1].low) || !MathIsValidNumber(bars[1].high) ||
      !MathIsValidNumber(bars[1].close) || bars[1].low <= 0.0 ||
      bars[1].high < bars[1].low || bars[1].close < bars[1].low || bars[1].close > bars[1].high) return;
   int cool = 0;
   if(g_entry_bar != 0)
     {
      MqlRates history[];
      ArraySetAsSeries(history, true);
      if(CopyRates(_Symbol, _Period, 0, CooldownBars + 2, history) != CooldownBars + 2) return;
      if(history[CooldownBars + 1].time < g_entry_bar) cool = 1;
     }
   double atr[], adx[], rsi[], middle[], upper[], lower[];
   ArraySetAsSeries(atr, true);
   ArraySetAsSeries(adx, true);
   ArraySetAsSeries(rsi, true);
   ArraySetAsSeries(middle, true);
   ArraySetAsSeries(upper, true);
   ArraySetAsSeries(lower, true);
   if(BarsCalculated(g_atr) < VolatileLookback + 14 || BarsCalculated(g_adx) < 100 ||
      BarsCalculated(g_rsi) < 100 || BarsCalculated(g_bands) < BbPeriod + 1) return;
   if(CopyBuffer(g_atr, 0, 1, VolatileLookback, atr) != VolatileLookback ||
      CopyBuffer(g_adx, 0, 1, 1, adx) != 1 || CopyBuffer(g_rsi, 0, 1, 1, rsi) != 1 ||
      CopyBuffer(g_bands, 0, 1, 1, middle) != 1 || CopyBuffer(g_bands, 1, 1, 1, upper) != 1 ||
      CopyBuffer(g_bands, 2, 1, 1, lower) != 1) return;
   double sum = 0.0;
   for(int a = 0; a < VolatileLookback; a++)
     {
      if(!MathIsValidNumber(atr[a]) || atr[a] == EMPTY_VALUE || atr[a] <= 0.0) return;
      sum += atr[a];
     }
   if(!MathIsValidNumber(sum) || !MathIsValidNumber(adx[0]) || adx[0] == EMPTY_VALUE || adx[0] < 0.0 ||
      !MathIsValidNumber(rsi[0]) || rsi[0] == EMPTY_VALUE || rsi[0] < 0.0 || rsi[0] > 100.0 ||
      !MathIsValidNumber(middle[0]) || !MathIsValidNumber(upper[0]) || !MathIsValidNumber(lower[0]) ||
      middle[0] == EMPTY_VALUE || upper[0] == EMPTY_VALUE || lower[0] == EMPTY_VALUE ||
      lower[0] <= 0.0 || middle[0] < lower[0] || upper[0] < middle[0]) return;
   const int raw_buy = bars[1].low < lower[0] && bars[1].close > lower[0] && bars[1].close < middle[0] && rsi[0] < RsiBuyMax ? 1 : 0;
   const int raw_sell = bars[1].high > upper[0] && bars[1].close < upper[0] && bars[1].close > middle[0] && rsi[0] > RsiSellMin ? 1 : 0;
   const int trend = adx[0] >= AdxMax ? 1 : 0;
   const int volatile_bar = atr[0] > VolatileAtrMult * (sum / VolatileLookback) ? 1 : 0;
   int side = 0;
   if(trend == 0 && volatile_bar == 0 && raw_buy != raw_sell) side = raw_buy == 1 ? 1 : -1;
   int own = 0, pending = 0;
   if(!Trade_ReadOwnBook(g_ctx, own, pending)) return;
   const int flat = own == 0 && pending == 0 ? 1 : 0;
   if(side == 0 || flat == 0 || cool == 1 || Trade_IsBlocked())
     {
      if(InpDiagnosticMode) Signal_Log(g_ctx, "SIGNAL_EVAL", StringFormat("bar_time=%s;shift=1;signal=none;own_count=%d;max_positions=%d;lot=0;raw_buy=%d;raw_sell=%d;trend=%d;volatile_bar=%d;flat=%d;cool=%d", TimeToString(bars[1].time, TIME_DATE | TIME_SECONDS), own, InpMaxPositions, raw_buy, raw_sell, trend, volatile_bar, flat, cool));
      return;
     }
   MqlTick tick;
   if(!SymbolInfoTick(_Symbol, tick) || tick.time <= 0 || !MathIsValidNumber(tick.bid) ||
      !MathIsValidNumber(tick.ask) || tick.bid <= 0.0 || tick.ask < tick.bid || _Point <= 0.0) return;
   double tick_size = SymbolInfoDouble(_Symbol, SYMBOL_TRADE_TICK_SIZE);
   if(!MathIsValidNumber(tick_size) || tick_size <= 0.0) return;
   const double raw_sl = side == 1 ? bars[1].low - SlAtrBuffer * atr[0] : bars[1].high + SlAtrBuffer * atr[0];
   const double sl_steps = raw_sl / tick_size;
   const double sl = NormalizeDouble((side == 1 ? MathFloor(sl_steps + 1e-8) : MathCeil(sl_steps - 1e-8)) * tick_size, _Digits);
   const double tp = NormalizeDouble(MathRound(middle[0] / tick_size) * tick_size, _Digits);
   const double entry = side == 1 ? tick.ask : tick.bid;
   const double distance = side * (entry - sl);
   const double reward = side * (tp - entry);
   if(!MathIsValidNumber(sl) || !MathIsValidNumber(tp) || sl <= 0.0 || tp <= 0.0 ||
      distance < MinRiskAtr * atr[0] || distance > MaxRiskAtr * atr[0] ||
      reward <= 0.0 || reward / distance < MinRR ||
      (side == 1 && sl >= tick.bid) || (side == -1 && sl <= tick.ask)) return;
   const double lot = Risk_LotForCashRisk(g_ctx, InpRiskPerTrade, distance / _Point);
   if(!MathIsValidNumber(lot) || lot <= 0.0) return;
   if(InpDiagnosticMode) Signal_Log(g_ctx, "SIGNAL_EVAL", StringFormat("bar_time=%s;shift=1;signal=%s;own_count=%d;max_positions=%d;lot=%.8f;raw_buy=%d;raw_sell=%d;trend=%d;volatile_bar=%d;flat=%d;cool=%d", TimeToString(bars[1].time, TIME_DATE | TIME_SECONDS), side == 1 ? "long" : "short", own, InpMaxPositions, lot, raw_buy, raw_sell, trend, volatile_bar, flat, cool));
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
