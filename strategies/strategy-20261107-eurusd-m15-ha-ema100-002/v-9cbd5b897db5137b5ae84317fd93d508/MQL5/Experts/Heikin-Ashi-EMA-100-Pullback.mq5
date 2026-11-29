// RTB_DEPENDENCY iMA PERIOD_CURRENT g_ema_handle 0 1 120
#property strict
#include "../Include/RTB/StrategyContext.mqh"
#include "../Include/RTB/PositionOwnership.mqh"
#include "../Include/RTB/RiskSizing.mqh"
#include "../Include/RTB/TradeManagement.mqh"
#include "../Include/RTB/SignalLogger.mqh"

input long InpMagicNumber = 2026110711;
input int InpMaxPositions = 1;
input double InpRiskPerTrade = 50.0;
input double InpFixedLot = 0.0;
input bool InpDiagnosticMode = false;
input int InpEmaPeriod = 100;
input double InpRiskReward = 1.0;
input int InpPendingBars = 1;

const int HA_WARMUP = 300;

SStrategyContext g_ctx;
int g_ema_handle = INVALID_HANDLE;
int g_armed = 0;
double g_entry = 0.0;
double g_sl = 0.0;
double g_tp = 0.0;
datetime g_expiry = 0;

int OnInit()
  {
   if(InpMaxPositions != 1 || InpFixedLot != 0.0 || InpRiskPerTrade <= 0.0 || InpRiskPerTrade > 50.0 || !MathIsValidNumber(InpRiskPerTrade)
      || InpEmaPeriod < 2 || InpEmaPeriod > 500 || !MathIsValidNumber(InpRiskReward) || InpRiskReward <= 0.0 || InpPendingBars < 1 || InpPendingBars > 10)
      return INIT_PARAMETERS_INCORRECT;
   if(!Context_Init(g_ctx, InpMagicNumber, _Symbol, _Period, InpMaxPositions, InpDiagnosticMode))
      return INIT_FAILED;
   g_ema_handle = iMA(_Symbol, _Period, InpEmaPeriod, 0, MODE_EMA, PRICE_CLOSE);
   if(g_ema_handle == INVALID_HANDLE)
      return INIT_FAILED;
   return INIT_SUCCEEDED;
  }

void OnDeinit(const int reason)
  {
   if(g_ema_handle != INVALID_HANDLE)
      IndicatorRelease(g_ema_handle);
  }

void OnTick()
  {
   MqlTick tick;
   if(!SymbolInfoTick(_Symbol, tick) || tick.time <= 0 || !MathIsValidNumber(tick.bid) || !MathIsValidNumber(tick.ask) || tick.bid <= 0.0 || tick.ask < tick.bid)
      return;
   int own = 0, pending = 0;
   if(Context_IsNewBar(g_ctx))
     {
      if(!Trade_ReadOwnBook(g_ctx, own, pending))
        { g_armed = 0; return; }
      MqlRates rates[];
      ArraySetAsSeries(rates, false);
      if(CopyRates(_Symbol, _Period, 1, HA_WARMUP, rates) != HA_WARMUP)
         return;
      if(BarsCalculated(g_ema_handle) < HA_WARMUP + InpEmaPeriod)
         return;
      double ema[];
      ArraySetAsSeries(ema, true);
      if(CopyBuffer(g_ema_handle, 0, 1, 1, ema) != 1 || !MathIsValidNumber(ema[0]))
         return;
      // Heikin Ashi over a fixed warmup window ending at closed bar [1]; oldest bar seeded with (O+C)/2.
      double ha_open = (rates[0].open + rates[0].close) / 2.0;
      double ha_close = (rates[0].open + rates[0].high + rates[0].low + rates[0].close) / 4.0;
      double prev_open = ha_open, prev_close = ha_close;
      for(int i = 1; i < HA_WARMUP; i++)
        {
         prev_open = ha_open; prev_close = ha_close;
         ha_open = (prev_open + prev_close) / 2.0;
         ha_close = (rates[i].open + rates[i].high + rates[i].low + rates[i].close) / 4.0;
        }
      int last = HA_WARMUP - 1;
      double ha_high = MathMax(rates[last].high, MathMax(ha_open, ha_close));
      double ha_low = MathMin(rates[last].low, MathMin(ha_open, ha_close));
      bool last_green = ha_close > ha_open;
      bool last_red = ha_close < ha_open;
      bool prev_green = prev_close > prev_open;
      bool prev_red = prev_close < prev_open;
      bool trend_up = rates[last].close > ema[0];
      bool trend_down = rates[last].close < ema[0];
      bool long_setup = trend_up && prev_red && last_green && ha_high > ha_low;
      bool short_setup = trend_down && prev_green && last_red && ha_high > ha_low;
      double range = ha_high - ha_low;
      double entry = long_setup ? ha_high : ha_low;
      double sl = long_setup ? ha_low : ha_high;
      double tp = long_setup ? entry + InpRiskReward * range : entry - InpRiskReward * range;
      bool flat = own == 0 && pending == 0;
      double lot = (long_setup || short_setup) && flat ? Risk_LotForCashRisk(g_ctx, InpRiskPerTrade, range / _Point) : 0.0;
      bool risk_ok = lot > 0.0;
      string signal = long_setup && flat && risk_ok ? "long" : (short_setup && flat && risk_ok ? "short" : "none");
      Signal_Log(g_ctx, "SIGNAL_EVAL", StringFormat("bar_time=%s;shift=1;signal=%s;own_count=%d;max_positions=%d;lot=%.8f;long_setup=%d;short_setup=%d;trend_up=%d;trend_down=%d;ha_prev_green=%d;ha_prev_red=%d;ha_last_green=%d;ha_last_red=%d;risk_ok=%d", TimeToString(rates[last].time, TIME_DATE | TIME_SECONDS), signal, own, InpMaxPositions, signal == "none" ? 0.0 : lot, long_setup ? 1 : 0, short_setup ? 1 : 0, trend_up ? 1 : 0, trend_down ? 1 : 0, prev_green ? 1 : 0, prev_red ? 1 : 0, last_green ? 1 : 0, last_red ? 1 : 0, risk_ok ? 1 : 0));
      // A new setup replaces (cancels) any armed stop entry; the stop is valid for InpPendingBars bars.
      if(signal != "none")
        {
         g_armed = signal == "long" ? 1 : -1;
         g_entry = entry; g_sl = sl; g_tp = tp;
         g_expiry = rates[last].time + (InpPendingBars + 1) * PeriodSeconds(_Period);
        }
      else if(long_setup || short_setup)
         g_armed = 0;
     }
   if(g_armed == 0)
      return;
   if(tick.time >= g_expiry)
     { g_armed = 0; return; }
   if(!Trade_ReadOwnBook(g_ctx, own, pending))
     { g_armed = 0; return; }
   if(own != 0 || pending != 0)
     { g_armed = 0; return; }
   if(g_armed == 1 && tick.ask >= g_entry)
     {
      g_armed = 0;
      double distance = tick.ask - g_sl;
      if(g_sl >= tick.ask || g_tp <= tick.ask || distance <= 0.0)
         return;
      double lot = Risk_LotForCashRisk(g_ctx, InpRiskPerTrade, distance / _Point);
      if(lot <= 0.0)
         return;
      if(!Trade_OpenLong(g_ctx, lot, g_sl, g_tp))
         return;
     }
   else if(g_armed == -1 && tick.bid <= g_entry)
     {
      g_armed = 0;
      double distance = g_sl - tick.bid;
      if(g_sl <= tick.bid || g_tp >= tick.bid || distance <= 0.0)
         return;
      double lot = Risk_LotForCashRisk(g_ctx, InpRiskPerTrade, distance / _Point);
      if(lot <= 0.0)
         return;
      if(!Trade_OpenShort(g_ctx, lot, g_sl, g_tp))
         return;
     }
  }
