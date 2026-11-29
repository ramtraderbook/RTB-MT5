#property strict
#include "../Include/RTB/StrategyContext.mqh"
#include "../Include/RTB/PositionOwnership.mqh"
#include "../Include/RTB/RiskSizing.mqh"
#include "../Include/RTB/TradeManagement.mqh"
#include "../Include/RTB/SignalLogger.mqh"

// Ninja + G-Channel Cross, revision 1.
// Ninja oscillator (NISS, SuperNinja sets): fast = mean of EMA(close)
// 3,5..23; slow = mean of EMA(close) 25,28..70; osc = (fast - slow) / slow
// * 100; signal = EMA(osc, InpNinjaSignal); green when osc > signal, red
// when osc < signal. G-Channel (AlexGrover / jaggedsoft): a = max(close,
// a1) - (a1 - b1) / len, b = min(close, b1) + (a1 - b1) / len; crossup =
// b1 < close1 and b > close, crossdn = a1 < close1 and a > close; bullish
// when bars since crossdn <= bars since crossup; the signal is the colour
// flip. LONG when the channel flips bullish and the Ninja crosses above its
// signal within InpConfluenceBars of each other, entering on the bar of the
// second event while still bullish and green and with the oscillator inside
// [-InpBoxLevel, +InpBoxLevel]. SHORT mirror. Stop at the lowest low /
// highest high of the last InpSwingBars closed bars, take profit at
// InpRewardRisk times the stop distance, no other exit, one position, lot
// sized for the declared cash risk to the stop. All series are computed
// from closed chart bars; symbol, timeframe and evaluation window agnostic.

input long InpMagicNumber = 2026111101;
input int InpMaxPositions = 1;
input double InpRiskPerTrade = 50.0;
input double InpFixedLot = 0.0;
input bool InpDiagnosticMode = false;
input int InpNinjaSignal = 144;
input int InpGChannelLen = 90;
input double InpBoxLevel = 0.2;
input int InpConfluenceBars = 2;
input int InpSwingBars = 10;
input double InpRewardRisk = 1.5;
input int InpWarmupBars = 2000;

SStrategyContext g_ctx;
bool g_uncertain = false;
bool g_seeded = false;
datetime g_last_time = 0;
int g_count = 0;
double g_fast[11];
double g_slow[16];
double g_osc = 0.0;
double g_sig = 0.0;
double g_ga = 0.0;
double g_gb = 0.0;
double g_gclose = 0.0;
int g_since_gup = 1000000;
int g_since_gdn = 1000000;
bool g_bull = false;
int g_since_flip_bull = 1000000;
int g_since_flip_bear = 1000000;
int g_since_cross_up = 1000000;
int g_since_cross_dn = 1000000;

int OnInit()
  {
   if(InpMaxPositions != 1 || InpFixedLot != 0.0 || !MathIsValidNumber(InpRiskPerTrade) || InpRiskPerTrade <= 0.0 || InpRiskPerTrade > 50.0
      || InpNinjaSignal < 1 || InpNinjaSignal > 1000 || InpGChannelLen < 2 || InpGChannelLen > 1000
      || !MathIsValidNumber(InpBoxLevel) || InpBoxLevel <= 0.0 || InpBoxLevel > 10.0
      || InpConfluenceBars < 0 || InpConfluenceBars > 20 || InpSwingBars < 2 || InpSwingBars > 500
      || !MathIsValidNumber(InpRewardRisk) || InpRewardRisk <= 0.0 || InpRewardRisk > 20.0
      || InpWarmupBars < 400 || InpWarmupBars > 100000 || InpWarmupBars <= InpSwingBars)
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
   if(!Context_IsNewBar(g_ctx)) return;
   MqlTick tick;
   if(!SymbolInfoTick(_Symbol, tick) || tick.time <= 0 || !MathIsValidNumber(tick.bid) || !MathIsValidNumber(tick.ask) || tick.bid <= 0.0 || tick.ask < tick.bid)
      return;
   if(_Point <= 0.0) return;
   double tick_size = SymbolInfoDouble(_Symbol, SYMBOL_TRADE_TICK_SIZE);
   if(!MathIsValidNumber(tick_size) || tick_size <= 0.0)
      tick_size = _Point;

   MqlRates rates[];
   ArraySetAsSeries(rates, false);
   int got = 0;
   int first = 0;
   if(g_seeded)
     {
      got = CopyRates(_Symbol, _Period, 1, InpSwingBars + 1, rates);
      if(got == InpSwingBars + 1 && rates[got - 1].time == g_last_time)
         return;
      if(got == InpSwingBars + 1 && rates[got - 2].time == g_last_time && rates[got - 1].time > g_last_time)
         first = got - 1;
      else
         g_seeded = false;
     }
   if(!g_seeded)
     {
      got = CopyRates(_Symbol, _Period, 1, InpWarmupBars, rates);
      if(got < 400 || got <= InpSwingBars)
         return;
      first = 0;
      g_count = 0;
     }

   // Advance every series over the closed bars not yet processed.
   for(int i = first; i < got; i++)
     {
      double c = rates[i].close;
      if(!MathIsValidNumber(c) || c <= 0.0)
        { g_seeded = false; return; }
      if(g_count == 0)
        {
         for(int k = 0; k < 11; k++) g_fast[k] = c;
         for(int k = 0; k < 16; k++) g_slow[k] = c;
         g_osc = 0.0; g_sig = 0.0;
         g_ga = c; g_gb = c; g_gclose = c;
         g_since_gup = 1000000; g_since_gdn = 1000000; g_bull = false;
         g_since_flip_bull = 1000000; g_since_flip_bear = 1000000;
         g_since_cross_up = 1000000; g_since_cross_dn = 1000000;
        }
      double prev_osc = g_osc;
      double prev_sig = g_sig;
      double prev_ga = g_ga;
      double prev_gb = g_gb;
      double prev_c = g_gclose;
      bool prev_bull = g_bull;

      double fast = 0.0;
      for(int k = 0; k < 11; k++)
        {
         double alpha = 2.0 / (3.0 + 2.0 * k + 1.0);
         g_fast[k] = g_fast[k] + alpha * (c - g_fast[k]);
         fast += g_fast[k];
        }
      fast = fast / 11.0;
      double slow = 0.0;
      for(int k = 0; k < 16; k++)
        {
         double alpha = 2.0 / (25.0 + 3.0 * k + 1.0);
         g_slow[k] = g_slow[k] + alpha * (c - g_slow[k]);
         slow += g_slow[k];
        }
      slow = slow / 16.0;
      g_osc = slow > 0.0 ? (fast - slow) / slow * 100.0 : 0.0;
      double sig_alpha = 2.0 / (InpNinjaSignal + 1.0);
      g_sig = g_sig + sig_alpha * (g_osc - g_sig);

      double width = (prev_ga - prev_gb) / InpGChannelLen;
      double next_a = MathMax(c, prev_ga) - width;
      double next_b = MathMin(c, prev_gb) + width;
      bool g_crossup = prev_gb < prev_c && next_b > c;
      bool g_crossdn = prev_ga < prev_c && next_a > c;
      g_ga = next_a; g_gb = next_b; g_gclose = c;
      if(g_crossup) g_since_gup = 0; else if(g_since_gup < 1000000) g_since_gup++;
      if(g_crossdn) g_since_gdn = 0; else if(g_since_gdn < 1000000) g_since_gdn++;
      g_bull = g_since_gdn < 1000000 && g_since_gdn <= g_since_gup;

      bool flip_bull = g_bull && !prev_bull;
      bool flip_bear = !g_bull && prev_bull;
      bool n_cross_up = prev_osc <= prev_sig && g_osc > g_sig;
      bool n_cross_dn = prev_osc >= prev_sig && g_osc < g_sig;
      if(flip_bull) g_since_flip_bull = 0; else if(g_since_flip_bull < 1000000) g_since_flip_bull++;
      if(flip_bear) g_since_flip_bear = 0; else if(g_since_flip_bear < 1000000) g_since_flip_bear++;
      if(n_cross_up) g_since_cross_up = 0; else if(g_since_cross_up < 1000000) g_since_cross_up++;
      if(n_cross_dn) g_since_cross_dn = 0; else if(g_since_cross_dn < 1000000) g_since_cross_dn++;
      if(g_count < 1000000) g_count++;
      g_last_time = rates[i].time;
     }
   g_seeded = true;

   int own = 0, pending = 0;
   if(!Trade_ReadOwnBook(g_ctx, own, pending)) { g_uncertain = true; return; }
   bool held = own > 0;
   bool warm = g_count >= 400;
   bool in_box = g_osc >= -InpBoxLevel && g_osc <= InpBoxLevel;
   bool green = g_osc > g_sig;
   bool red = g_osc < g_sig;
   bool long_events = (g_since_flip_bull == 0 && g_since_cross_up <= InpConfluenceBars) || (g_since_cross_up == 0 && g_since_flip_bull <= InpConfluenceBars);
   bool short_events = (g_since_flip_bear == 0 && g_since_cross_dn <= InpConfluenceBars) || (g_since_cross_dn == 0 && g_since_flip_bear <= InpConfluenceBars);
   bool long_setup = warm && g_bull && green && in_box && long_events;
   bool short_setup = warm && !g_bull && red && in_box && short_events;
   bool free_slot = !held && pending == 0 && !g_uncertain;

   // Structural extremes of the last InpSwingBars closed bars.
   double swing_low = rates[got - 1].low;
   double swing_high = rates[got - 1].high;
   for(int j = got - InpSwingBars; j < got; j++)
     {
      swing_low = MathMin(swing_low, rates[j].low);
      swing_high = MathMax(swing_high, rates[j].high);
     }
   double long_sl = NormalizeDouble((double)((long)(swing_low / tick_size)) * tick_size, _Digits);
   double high_grid = (double)((long)(swing_high / tick_size)) * tick_size;
   if(high_grid < swing_high) high_grid += tick_size;
   double short_sl = NormalizeDouble(high_grid, _Digits);
   double long_risk = tick.ask - long_sl;
   double short_risk = short_sl - tick.bid;
   double long_tp = NormalizeDouble((double)((long)((tick.ask + InpRewardRisk * long_risk) / tick_size + 0.5)) * tick_size, _Digits);
   double short_tp = NormalizeDouble((double)((long)((tick.bid - InpRewardRisk * short_risk) / tick_size + 0.5)) * tick_size, _Digits);
   bool want_long = long_setup && free_slot && long_sl > 0.0 && long_sl < tick.bid && long_risk > 0.0 && long_tp > tick.ask;
   bool want_short = short_setup && free_slot && short_sl > tick.ask && short_risk > 0.0 && short_tp > 0.0 && short_tp < tick.bid;
   double dist = want_long ? long_risk / _Point : short_risk / _Point;
   double lot = (want_long || want_short) ? Risk_LotForCashRisk(g_ctx, InpRiskPerTrade, dist) : 0.0;
   bool risk_ok = MathIsValidNumber(lot) && lot > 0.0;
   string signal = want_long && risk_ok ? "long" : (want_short && risk_ok ? "short" : "none");

   Signal_Log(g_ctx, "SIGNAL_EVAL", StringFormat("bar_time=%s;shift=1;signal=%s;own_count=%d;max_positions=%d;lot=%.8f;warm=%d;bull=%d;green=%d;red=%d;in_box=%d;flip_bull=%d;flip_bear=%d;cross_up=%d;cross_dn=%d;long_events=%d;short_events=%d;long_setup=%d;short_setup=%d;held=%d;free_slot=%d;risk_ok=%d", TimeToString(rates[got - 1].time, TIME_DATE | TIME_SECONDS), signal, own, InpMaxPositions, signal == "none" ? 0.0 : lot, warm ? 1 : 0, g_bull ? 1 : 0, green ? 1 : 0, red ? 1 : 0, in_box ? 1 : 0, g_since_flip_bull == 0 ? 1 : 0, g_since_flip_bear == 0 ? 1 : 0, g_since_cross_up == 0 ? 1 : 0, g_since_cross_dn == 0 ? 1 : 0, long_events ? 1 : 0, short_events ? 1 : 0, long_setup ? 1 : 0, short_setup ? 1 : 0, held ? 1 : 0, free_slot ? 1 : 0, risk_ok ? 1 : 0));

   if(signal == "long")
     {
      if(!Trade_OpenLong(g_ctx, lot, long_sl, long_tp))
         Signal_Log(g_ctx, "entry_refused", "side=long");
      return;
     }
   if(signal == "short")
     {
      if(!Trade_OpenShort(g_ctx, lot, short_sl, short_tp))
         Signal_Log(g_ctx, "entry_refused", "side=short");
      return;
     }
  }
