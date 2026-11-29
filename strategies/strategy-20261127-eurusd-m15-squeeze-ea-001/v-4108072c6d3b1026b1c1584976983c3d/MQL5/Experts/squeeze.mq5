#property strict
#include "../Include/RTB/StrategyContext.mqh"
#include "../Include/RTB/PositionOwnership.mqh"
#include "../Include/RTB/RiskSizing.mqh"
#include "../Include/RTB/TradeManagement.mqh"
#include "../Include/RTB/SignalLogger.mqh"

// EA06 squeeze rev. 1. Bandwidth uses completed chart bars only.
// RTB_DEPENDENCY ATR PERIOD_CURRENT g_atr 0 1 100

input long InpMagicNumber = 2026112601;
input int InpMaxPositions = 1;
input double InpRiskPerTrade = 50.0;
input double InpFixedLot = 0.0;
input bool InpDiagnosticMode = false;
input int lookback = 160;
input int rr_x10 = 16;
input int cooldown_bars = 16;

SStrategyContext g_ctx;
int g_atr = INVALID_HANDLE;
bool g_uncertain = false;
int g_bars_since_entry = 1000000;

int OnInit()
  {
   if(InpMaxPositions != 1 || InpFixedLot != 0.0 || !MathIsValidNumber(InpRiskPerTrade) || InpRiskPerTrade <= 0.0 || InpRiskPerTrade > 50.0)
      return INIT_PARAMETERS_INCORRECT;
   if(lookback < 96 || lookback > 192 || rr_x10 < 16 || rr_x10 > 20 || cooldown_bars < 8 || cooldown_bars > 16)
      return INIT_PARAMETERS_INCORRECT;
   if(PeriodSeconds(_Period) <= 0)
      return INIT_PARAMETERS_INCORRECT;
   if(!Context_Init(g_ctx, InpMagicNumber, _Symbol, _Period, InpMaxPositions, InpDiagnosticMode))
      return INIT_FAILED;
   g_atr = iATR(_Symbol, _Period, 14);
   if(g_atr == INVALID_HANDLE) return INIT_FAILED;
   return INIT_SUCCEEDED;
  }

void OnDeinit(const int reason)
  {
   if(g_atr != INVALID_HANDLE) IndicatorRelease(g_atr);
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
   MqlTick tick;
   if(!SymbolInfoTick(_Symbol, tick) || tick.time <= 0 || !MathIsValidNumber(tick.bid) || !MathIsValidNumber(tick.ask) || tick.bid <= 0.0 || tick.ask < tick.bid)
      return;
   if(_Point <= 0.0 || g_uncertain) return;
   if(!Context_IsNewBar(g_ctx)) return;
   if(g_bars_since_entry < 1000000) g_bars_since_entry++;

   // Closed bars: index 0 = bar i (shift 1); index k = bar j = i-k; channel of j = indexes k+1..k+channel_bars.
   int count = lookback + 25;
   MqlRates bars[];
   ArraySetAsSeries(bars, true);
   if(CopyRates(_Symbol, _Period, 1, count, bars) != count) return;
   for(int b = 0; b < count; b++)
      if(!MathIsValidNumber(bars[b].close) || !MathIsValidNumber(bars[b].open) || !MathIsValidNumber(bars[b].high) || !MathIsValidNumber(bars[b].low)
         || bars[b].low <= 0.0 || bars[b].high < bars[b].low)
         return;

   double atr[];
   ArraySetAsSeries(atr, true);
   if(CopyBuffer(g_atr, 0, 1, 100, atr) != 100) return;
   double atr_sum = 0.0;
   for(int a = 0; a < 100; a++)
     {
      if(!MathIsValidNumber(atr[a]) || atr[a] <= 0.0) return;
      atr_sum += atr[a];
     }
   double atr_mean = atr_sum / 100.0;
   double atr_i = atr[0];
   bool volatile_regime = atr_i > 2.0 * atr_mean;
   double bw[]; ArrayResize(bw,lookback+6);
   double upper=0, lower=0, center=0;
   for(int k=0;k<lookback+6;k++) {
      double mean=0, variance=0;
      for(int j=0;j<20;j++) mean+=bars[k+j].close/20.0;
      if(mean<=0) return;
      for(int j=0;j<20;j++) variance+=MathPow(bars[k+j].close-mean,2)/20.0;
      double half=2.0*MathSqrt(variance);
      bw[k]=2.0*half/mean;
      if(k==0){upper=mean+half;lower=mean-half;center=mean;}
   }
   bool squeezed=false;
   for(int k=1;k<=6;k++) {
      int below=0;
      for(int j=k;j<k+lookback;j++) if(bw[j]<bw[k]) below++;
      if(below<(int)MathCeil(0.2*lookback)) squeezed=true;
   }
   bool break_long=bars[0].close>upper && bars[0].close>center;
   bool long_setup=squeezed && !volatile_regime && break_long;
   bool short_setup=squeezed && !volatile_regime && bars[0].close<lower && bars[0].close<center;
   int own = 0, pending = 0;
   if(!Trade_ReadOwnBook(g_ctx, own, pending) || own > 1) { g_uncertain = true; return; }
   bool cooldown_ok = g_bars_since_entry > cooldown_bars;
   bool can_trade = own == 0 && pending == 0 && cooldown_ok && !Trade_IsBlocked();

   double long_sl=OnGrid(MathMin(bars[1].low,bars[0].close-0.8*atr_i));
   double short_sl=OnGrid(MathMax(bars[1].high,bars[0].close+0.8*atr_i));
   double long_risk = tick.ask - long_sl;
   double short_risk = short_sl - tick.bid;
   double long_tp = OnGrid(tick.ask + rr_x10 / 10.0 * long_risk);
   double short_tp = OnGrid(tick.bid - rr_x10 / 10.0 * short_risk);
   double long_dist = long_risk / _Point;
   double short_dist = short_risk / _Point;
   bool sl_ok = false;
   double lot = 0.0;
   if(long_setup)
     {
      sl_ok = long_risk <= 3.5*atr_i && long_sl > 0.0 && long_sl < tick.bid && long_dist > 0.0 && long_tp > tick.ask;
      if(sl_ok && can_trade) lot = Risk_LotForCashRisk(g_ctx, InpRiskPerTrade, long_dist);
     }
   else if(short_setup)
     {
      sl_ok = short_risk <= 3.5*atr_i && short_sl > tick.ask && short_dist > 0.0 && short_tp > 0.0 && short_tp < tick.bid;
      if(sl_ok && can_trade) lot = Risk_LotForCashRisk(g_ctx, InpRiskPerTrade, short_dist);
     }
   bool risk_ok = sl_ok && can_trade && MathIsValidNumber(lot) && lot > 0.0;
   string signal = long_setup && risk_ok ? "long" : (short_setup && risk_ok ? "short" : "none");

   Signal_Log(g_ctx, "SIGNAL_EVAL", StringFormat("bar_time=%s;shift=1;signal=%s;own_count=%d;max_positions=%d;lot=%.8f;warmup_ok=1;volatile=%d;break_long=%d;long_setup=%d;short_setup=%d;can_trade=%d;risk_ok=%d", TimeToString(bars[0].time,TIME_DATE|TIME_SECONDS),signal,own,InpMaxPositions,signal=="none"?0.0:lot,volatile_regime,break_long,long_setup,short_setup,can_trade,risk_ok));

   if(signal == "long")
     {
      const ENUM_TRADE_MARKET_RESULT result = Trade_OpenLongChecked(g_ctx, lot, long_sl, long_tp);
      if(result == TRADE_MARKET_UNCERTAIN || result == TRADE_MARKET_REFUSED_BLOCKED)
         g_uncertain = true;
      if(result == TRADE_MARKET_FILLED)
         g_bars_since_entry = 0;
      return;
     }
   if(signal == "short")
     {
      const ENUM_TRADE_MARKET_RESULT sresult = Trade_OpenShortChecked(g_ctx, lot, short_sl, short_tp);
      if(sresult == TRADE_MARKET_UNCERTAIN || sresult == TRADE_MARKET_REFUSED_BLOCKED)
         g_uncertain = true;
      if(sresult == TRADE_MARKET_FILLED)
         g_bars_since_entry = 0;
      return;
     }
  }
