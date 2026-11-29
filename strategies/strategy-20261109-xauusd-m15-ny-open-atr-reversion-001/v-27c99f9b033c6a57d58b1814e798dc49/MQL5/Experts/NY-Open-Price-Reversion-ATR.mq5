#property strict
#include "../Include/RTB/StrategyContext.mqh"
#include "../Include/RTB/PositionOwnership.mqh"
#include "../Include/RTB/RiskSizing.mqh"
#include "../Include/RTB/TradeManagement.mqh"
#include "../Include/RTB/SignalLogger.mqh"

// NY Open Price Reversion, revision 2 (distances in daily ATR multiples).
// Reference level: open of the chart bar containing 09:30 New York.
// After price stretches away from that level, a closed bullish (bearish)
// engulfing or pin bar that still closes on the stretched side enters at
// market toward the level. Stop, maximum target, stretch and minimum reward
// are multiples of ATR(14) on the last closed daily bar; forced flat at
// 15:55 New York. The daily ATR is the simple average of the last 14 completed
// broker-day true ranges, aggregated from the chart bars themselves, so no
// fixed-period indicator is needed and the EA stays chart-relative.
// Symbol, timeframe and evaluation window agnostic.

input long InpMagicNumber = 2026110902;
input int InpMaxPositions = 1;
input double InpRiskPerTrade = 50.0;
input double InpFixedLot = 0.0;
input bool InpDiagnosticMode = false;
input int InpServerToNyHours = 7;
input int InpReferenceMinute = 570;
input int InpEntryStartMinute = 585;
input int InpEntryEndMinute = 720;
input int InpFlatMinute = 955;
input int InpAtrPeriod = 14;
input double InpStretchAtr = 0.25;
input double InpSlAtr = 0.33;
input double InpTpAtr = 0.50;
input double InpMinRewardAtr = 0.13;

SStrategyContext g_ctx;
int g_dday = 0;
bool g_dvalid = false;
double g_dhigh = 0.0;
double g_dlow = 0.0;
double g_dclose = 0.0;
bool g_has_prev_close = false;
double g_prev_close = 0.0;
double g_tr[14];
int g_tr_pos = 0;
int g_tr_count = 0;
int g_day = 0;
bool g_ref_set = false;
bool g_spent = false;
bool g_uncertain = false;
double g_ref = 0.0;
double g_low = 0.0;
double g_high = 0.0;
datetime g_last_tick = 0;

int OnInit()
  {
   if(InpMaxPositions != 1 || InpFixedLot != 0.0 || !MathIsValidNumber(InpRiskPerTrade) || InpRiskPerTrade <= 0.0 || InpRiskPerTrade > 50.0
      || InpServerToNyHours < -24 || InpServerToNyHours > 24
      || InpReferenceMinute < 0 || InpReferenceMinute >= InpEntryStartMinute || InpEntryStartMinute >= InpEntryEndMinute
      || InpEntryEndMinute >= InpFlatMinute || InpFlatMinute > 1440
      || InpAtrPeriod != 14
      || !MathIsValidNumber(InpStretchAtr) || InpStretchAtr <= 0.0 || !MathIsValidNumber(InpSlAtr) || InpSlAtr <= 0.0
      || !MathIsValidNumber(InpTpAtr) || InpTpAtr <= 0.0 || !MathIsValidNumber(InpMinRewardAtr) || InpMinRewardAtr < 0.0)
      return INIT_PARAMETERS_INCORRECT;
   if(!Context_Init(g_ctx, InpMagicNumber, _Symbol, _Period, InpMaxPositions, InpDiagnosticMode))
      return INIT_FAILED;
   return INIT_SUCCEEDED;
  }

void OnDeinit(const int reason)
  {
  }

void OnTick()
  {
   MqlTick tick;
   if(!SymbolInfoTick(_Symbol, tick) || tick.time <= 0 || tick.time < g_last_tick || !MathIsValidNumber(tick.bid) || !MathIsValidNumber(tick.ask) || tick.bid <= 0.0 || tick.ask < tick.bid)
     { g_uncertain = true; return; }
   g_last_tick = tick.time;
   const int shift = InpServerToNyHours * 3600;
   MqlDateTime ny;
   if(!TimeToStruct(tick.time - shift, ny)) { g_uncertain = true; return; }
   int day = ny.year * 10000 + ny.mon * 100 + ny.day;
   int minute = ny.hour * 60 + ny.min;
   if(day != g_day)
     {
      g_day = day; g_ref_set = false; g_spent = false; g_uncertain = false;
      g_ref = 0.0; g_low = 0.0; g_high = 0.0;
     }
   if(minute >= InpFlatMinute)
     {
      int own_flat = 0, pending_flat = 0;
      if(!Trade_ReadOwnBook(g_ctx, own_flat, pending_flat)) { g_uncertain = true; return; }
      if(own_flat > 0)
        {
         int closed = Trade_CloseAllOwn(g_ctx);
         if(closed < own_flat) g_uncertain = true;
        }
      return;
     }
   if(!Context_IsNewBar(g_ctx)) return;
   MqlRates bars[];
   ArraySetAsSeries(bars, true);
   if(CopyRates(_Symbol, _Period, 1, 2, bars) != 2) return;
   MqlDateTime sd;
   if(!TimeToStruct(bars[0].time, sd)) { g_uncertain = true; return; }
   int server_day = sd.year * 10000 + sd.mon * 100 + sd.day;
   if(server_day != g_dday)
     {
      if(g_dday != 0 && g_dvalid)
        {
         double hi = g_has_prev_close ? MathMax(g_dhigh, g_prev_close) : g_dhigh;
         double lo = g_has_prev_close ? MathMin(g_dlow, g_prev_close) : g_dlow;
         g_tr[g_tr_pos] = hi - lo;
         g_tr_pos = (g_tr_pos + 1) % 14;
         if(g_tr_count < 14) g_tr_count++;
        }
      if(g_dday != 0) { g_prev_close = g_dclose; g_has_prev_close = true; }
      g_dvalid = g_dday != 0;
      g_dday = server_day;
      g_dhigh = bars[0].high; g_dlow = bars[0].low; g_dclose = bars[0].close;
     }
   else
     {
      g_dhigh = MathMax(g_dhigh, bars[0].high);
      g_dlow = MathMin(g_dlow, bars[0].low);
      g_dclose = bars[0].close;
     }
   int span = (int)(bars[0].time - bars[1].time);
   if(span <= 0) return;
   MqlDateTime bn;
   if(!TimeToStruct(bars[0].time - shift, bn)) { g_uncertain = true; return; }
   int bar_day = bn.year * 10000 + bn.mon * 100 + bn.day;
   int bar_start = bn.hour * 60 + bn.min;
   int bar_end = bar_start + span / 60;
   if(bar_day != day) return;
   bool is_reference = !g_ref_set && bar_start <= InpReferenceMinute && bar_end > InpReferenceMinute;
   if(is_reference)
     { g_ref = bars[0].open; g_low = bars[0].low; g_high = bars[0].high; g_ref_set = true; return; }
   if(!g_ref_set) return;
   g_low = MathMin(g_low, bars[0].low);
   g_high = MathMax(g_high, bars[0].high);
   int own = 0, pending = 0;
   if(!Trade_ReadOwnBook(g_ctx, own, pending)) { g_uncertain = true; return; }
   if(_Point <= 0.0) return;
   if(g_tr_count < 14) return;
   double unit = 0.0;
   for(int i = 0; i < 14; i++) unit += g_tr[i];
   unit /= 14.0;
   if(!MathIsValidNumber(unit) || unit <= 0.0) return;
   bool in_window = bar_start >= InpEntryStartMinute && bar_end <= InpEntryEndMinute;
   double body = bars[0].close - bars[0].open;
   double prior = bars[1].close - bars[1].open;
   double range = bars[0].high - bars[0].low;
   double upper = bars[0].high - MathMax(bars[0].open, bars[0].close);
   double lower = MathMin(bars[0].open, bars[0].close) - bars[0].low;
   double mid = bars[0].low + range / 2.0;
   bool bull_engulf = prior < 0.0 && body > 0.0 && bars[0].open <= bars[1].close && bars[0].close >= bars[1].open;
   bool bear_engulf = prior > 0.0 && body < 0.0 && bars[0].open >= bars[1].close && bars[0].close <= bars[1].open;
   bool bull_pin = range > 0.0 && lower >= 0.5 * range && bars[0].close > mid;
   bool bear_pin = range > 0.0 && upper >= 0.5 * range && bars[0].close < mid;
   bool stretched_down = g_ref - g_low >= InpStretchAtr * unit;
   bool stretched_up = g_high - g_ref >= InpStretchAtr * unit;
   bool long_setup = stretched_down && bars[0].close < g_ref && (bull_engulf || bull_pin);
   bool short_setup = stretched_up && bars[0].close > g_ref && (bear_engulf || bear_pin);
   if(long_setup && short_setup) { long_setup = false; short_setup = false; }
   double reward = long_setup ? g_ref - tick.ask : (short_setup ? tick.bid - g_ref : 0.0);
   bool reward_ok = (long_setup || short_setup) && reward >= InpMinRewardAtr * unit && reward > 0.0;
   bool free_slot = own == 0 && pending == 0 && !g_spent && !g_uncertain;
   bool eligible = in_window && reward_ok && free_slot;
   double sl = long_setup ? tick.ask - InpSlAtr * unit : tick.bid + InpSlAtr * unit;
   double tp = long_setup ? MathMin(g_ref, tick.ask + InpTpAtr * unit) : MathMax(g_ref, tick.bid - InpTpAtr * unit);
   double lot = eligible ? Risk_LotForCashRisk(g_ctx, InpRiskPerTrade, InpSlAtr * unit / _Point) : 0.0;
   bool risk_ok = lot > 0.0;
   string signal = long_setup && eligible && risk_ok ? "long" : (short_setup && eligible && risk_ok ? "short" : "none");
   Signal_Log(g_ctx, "SIGNAL_EVAL", StringFormat("bar_time=%s;shift=1;signal=%s;own_count=%d;max_positions=%d;lot=%.8f;long_setup=%d;short_setup=%d;stretched_down=%d;stretched_up=%d;in_window=%d;reward_ok=%d;eligible=%d;risk_ok=%d", TimeToString(bars[0].time, TIME_DATE | TIME_SECONDS), signal, own, InpMaxPositions, signal == "none" ? 0.0 : lot, long_setup ? 1 : 0, short_setup ? 1 : 0, stretched_down ? 1 : 0, stretched_up ? 1 : 0, in_window ? 1 : 0, reward_ok ? 1 : 0, eligible ? 1 : 0, risk_ok ? 1 : 0));
   if(signal == "long")
     { g_spent = true; if(!Trade_OpenLong(g_ctx, lot, sl, tp)) g_uncertain = true; }
   else if(signal == "short")
     { g_spent = true; if(!Trade_OpenShort(g_ctx, lot, sl, tp)) g_uncertain = true; }
  }
