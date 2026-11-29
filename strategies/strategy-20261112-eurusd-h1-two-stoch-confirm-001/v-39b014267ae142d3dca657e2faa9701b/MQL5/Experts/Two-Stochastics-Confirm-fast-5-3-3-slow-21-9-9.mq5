#property strict
#include "../Include/RTB/StrategyContext.mqh"
#include "../Include/RTB/PositionOwnership.mqh"
#include "../Include/RTB/RiskSizing.mqh"
#include "../Include/RTB/TradeManagement.mqh"
#include "../Include/RTB/SignalLogger.mqh"

// RTB_DEPENDENCY iATR PERIOD_CURRENT g_atr_handle 0 1 20
// RTB_DEPENDENCY iStochastic PERIOD_CURRENT g_slow_handle 0 1 60
input long InpMagicNumber = 2026111201;
input int InpMaxPositions = 1;
input double InpRiskPerTrade = 50.0;
input double InpFixedLot = 0.0;
input bool InpDiagnosticMode = false;
input int InpFastK = 5;
input int InpFastD = 3;
input int InpFastSlowing = 3;
input double InpFastLow = 30.0;
input double InpFastHigh = 70.0;
input int InpSlowK = 21;
input int InpSlowD = 9;
input int InpSlowSlowing = 9;
input double InpSlowLow = 20.0;
input double InpSlowHigh = 80.0;
input int InpConfirmWindow = 10;
input double InpSlAtrMult = 2.0;

SStrategyContext g_ctx;
int g_atr_handle = INVALID_HANDLE;
int g_slow_handle = INVALID_HANDLE;
bool g_uncertain = false;

int OnInit()
  {
   if(InpMaxPositions != 1 || InpFixedLot != 0.0 || !MathIsValidNumber(InpRiskPerTrade) || InpRiskPerTrade <= 0.0 || InpRiskPerTrade > 50.0)
      return INIT_PARAMETERS_INCORRECT;
   if(InpFastK < 1 || InpFastK > 100 || InpFastD < 1 || InpFastD > 50 || InpFastSlowing < 1 || InpFastSlowing > 50)
      return INIT_PARAMETERS_INCORRECT;
   if(InpSlowK < 1 || InpSlowK > 200 || InpSlowD < 1 || InpSlowD > 100 || InpSlowSlowing < 1 || InpSlowSlowing > 100)
      return INIT_PARAMETERS_INCORRECT;
   if(!(InpFastLow > 0.0 && InpFastLow < InpFastHigh && InpFastHigh < 100.0) || !(InpSlowLow > 0.0 && InpSlowLow < InpSlowHigh && InpSlowHigh < 100.0))
      return INIT_PARAMETERS_INCORRECT;
   if(InpConfirmWindow < 1 || InpConfirmWindow > 50 || !MathIsValidNumber(InpSlAtrMult) || InpSlAtrMult < 0.5 || InpSlAtrMult > 5.0)
      return INIT_PARAMETERS_INCORRECT;
   if(!Context_Init(g_ctx, InpMagicNumber, _Symbol, _Period, InpMaxPositions, InpDiagnosticMode)) return INIT_FAILED;
   g_atr_handle = iATR(_Symbol, _Period, 14);
   g_slow_handle = iStochastic(_Symbol, _Period, InpSlowK, InpSlowD, InpSlowSlowing, MODE_SMA, STO_LOWHIGH);
   if(g_atr_handle == INVALID_HANDLE || g_slow_handle == INVALID_HANDLE) return INIT_FAILED;
   return INIT_SUCCEEDED;
  }

void OnDeinit(const int reason)
  {
   if(g_atr_handle != INVALID_HANDLE) IndicatorRelease(g_atr_handle);
   if(g_slow_handle != INVALID_HANDLE) IndicatorRelease(g_slow_handle);
  }

// Fast %K at series shift s, MT5 MODE_SMA / STO_LOWHIGH: 100 * sum(close-LL) / sum(HH-LL)
// over InpFastSlowing bars. Returns false when unavailable or the denominator sum is zero.
bool FastK(const MqlRates &bars[], const int s, double &k)
  {
   double num = 0.0, den = 0.0;
   for(int j = s; j < s + InpFastSlowing; j++)
     {
      double hh = bars[j].high, ll = bars[j].low;
      for(int i = j; i < j + InpFastK; i++)
        {
         hh = MathMax(hh, bars[i].high);
         ll = MathMin(ll, bars[i].low);
        }
      num += bars[j].close - ll;
      den += hh - ll;
     }
   if(!(den > 0.0)) return false;
   k = 100.0 * num / den;
   return true;
  }

// Fast %K and %D (SMA of %K over InpFastD) at shift s.
bool FastKD(const MqlRates &bars[], const int s, double &k, double &d)
  {
   double sum = 0.0, v = 0.0;
   for(int i = s; i < s + InpFastD; i++)
     {
      if(!FastK(bars, i, v)) return false;
      if(i == s) k = v;
      sum += v;
     }
   d = sum / InpFastD;
   return true;
  }

// Fast cross at shift s: +1 bullish below the low level, -1 bearish above the high level, 0 none, -2 unavailable.
int FastCross(const MqlRates &bars[], const int s)
  {
   double k1 = 0.0, d1 = 0.0, k2 = 0.0, d2 = 0.0;
   if(!FastKD(bars, s, k1, d1) || !FastKD(bars, s + 1, k2, d2)) return -2;
   if(k2 <= d2 && k1 > d1 && k1 < InpFastLow && d1 < InpFastLow) return 1;
   if(k2 >= d2 && k1 < d1 && k1 > InpFastHigh && d1 > InpFastHigh) return -1;
   return 0;
  }

void OnTick()
  {
   if(!Context_IsNewBar(g_ctx)) return;
   int need = InpConfirmWindow + InpFastK + InpFastSlowing + InpFastD + 4;
   MqlRates bars[];
   ArraySetAsSeries(bars, true);
   if(CopyRates(_Symbol, _Period, 1, need, bars) != need) { Signal_Log(g_ctx, "rates_unavailable", "shift=1"); return; }
   for(int i = 0; i < need; i++)
      if(!MathIsValidNumber(bars[i].high) || !MathIsValidNumber(bars[i].low) || !MathIsValidNumber(bars[i].close) || bars[i].low <= 0.0 || bars[i].high < bars[i].low) return;
   double slow_main[], slow_signal[];
   ArraySetAsSeries(slow_main, true);
   ArraySetAsSeries(slow_signal, true);
   if(CopyBuffer(g_slow_handle, 0, 1, 2, slow_main) != 2 || CopyBuffer(g_slow_handle, 1, 1, 2, slow_signal) != 2) { Signal_Log(g_ctx, "slow_unavailable", "shift=1"); return; }
   for(int i = 0; i < 2; i++)
      if(!MathIsValidNumber(slow_main[i]) || !MathIsValidNumber(slow_signal[i])) return;
   // Series index 0 here is chart shift 1 (the last closed bar).
   bool slow_long_cross = slow_main[1] <= slow_signal[1] && slow_main[0] > slow_signal[0] && slow_main[0] < InpSlowLow && slow_signal[0] < InpSlowLow;
   bool slow_short_cross = slow_main[1] >= slow_signal[1] && slow_main[0] < slow_signal[0] && slow_main[0] > InpSlowHigh && slow_signal[0] > InpSlowHigh;
   // Most recent fast signal within the confirmation window (age 0..W bars before the slow cross).
   int fast_dir = 0, fast_age = -1;
   for(int age = 0; age <= InpConfirmWindow; age++)
     {
      int c = FastCross(bars, age);
      if(c == -2) return;
      if(c != 0) { fast_dir = c; fast_age = age; break; }
     }
   bool long_setup = slow_long_cross && fast_dir == 1;
   bool short_setup = slow_short_cross && fast_dir == -1;
   bool fast_long_in_window = fast_dir == 1;
   bool fast_short_in_window = fast_dir == -1;

   int own = 0, pending = 0;
   if(!Trade_ReadOwnBook(g_ctx, own, pending)) { g_uncertain = true; return; }
   if(own > 1) { g_uncertain = true; return; }
   STradeStopSnapshot snap;
   bool held_long = false, held_short = false;
   if(own == 1)
     {
      if(!Trade_ReadOwnStopAt(g_ctx, 0, snap)) { g_uncertain = true; return; }
      held_long = snap.side == POSITION_TYPE_BUY;
      held_short = snap.side == POSITION_TYPE_SELL;
      if(!held_long && !held_short) { g_uncertain = true; return; }
     }
   bool long_exit = held_long && short_setup;
   bool short_exit = held_short && long_setup;
   bool exited = false;
   if(long_exit || short_exit)
     {
      if(Trade_CloseAllOwn(g_ctx) < own) { g_uncertain = true; return; }
      exited = true;
      own = 0;
     }
   bool closed_this_bar = false;
   if(own == 0 && !exited)
     {
      datetime now = TimeCurrent();
      MqlRates current[];
      if(CopyRates(_Symbol, _Period, 0, 1, current) != 1) return;
      if(!Trade_ReadOwnCloseBetween(g_ctx, current[0].time, now, closed_this_bar)) { g_uncertain = true; return; }
     }
   bool free_slot = own == 0 && pending == 0 && !g_uncertain && !closed_this_bar;
   MqlTick tick;
   double lot = 0.0;
   bool risk_ok = false;
   bool want_long = false, want_short = false;
   double long_sl = 0.0, short_sl = 0.0;
   if(free_slot && (long_setup || short_setup))
     {
      double atr[];
      ArraySetAsSeries(atr, true);
      double tick_size = SymbolInfoDouble(_Symbol, SYMBOL_TRADE_TICK_SIZE);
      if(SymbolInfoTick(_Symbol, tick) && tick.time > 0 && MathIsValidNumber(tick.ask) && MathIsValidNumber(tick.bid) && tick.bid > 0 && tick.ask >= tick.bid && _Point > 0
         && CopyBuffer(g_atr_handle, 0, 1, 1, atr) == 1 && MathIsValidNumber(atr[0]) && atr[0] > 0.0 && MathIsValidNumber(tick_size) && tick_size > 0.0)
        {
         long_sl = NormalizeDouble(MathFloor((tick.ask - InpSlAtrMult * atr[0]) / tick_size) * tick_size, _Digits);
         short_sl = NormalizeDouble(MathCeil((tick.bid + InpSlAtrMult * atr[0]) / tick_size) * tick_size, _Digits);
         want_long = long_setup && long_sl > 0.0 && long_sl < tick.bid;
         want_short = short_setup && short_sl > tick.ask;
         if(want_long || want_short)
           {
            double dist = want_long ? (tick.ask - long_sl) / _Point : (short_sl - tick.bid) / _Point;
            lot = Risk_LotForCashRisk(g_ctx, InpRiskPerTrade, dist);
            risk_ok = MathIsValidNumber(lot) && lot > 0.0;
           }
        }
     }
   string signal = want_long && risk_ok ? "long" : (want_short && risk_ok ? "short" : "none");
   Signal_Log(g_ctx, "SIGNAL_EVAL", StringFormat("bar_time=%s;shift=1;signal=%s;exit=%d;own_count=%d;max_positions=%d;lot=%.8f;long_setup=%d;short_setup=%d;slow_long_cross=%d;slow_short_cross=%d;fast_long_in_window=%d;fast_short_in_window=%d;fast_age=%d;free_slot=%d;risk_ok=%d;long_exit=%d;short_exit=%d;held_long=%d;held_short=%d",
              TimeToString(bars[0].time, TIME_DATE | TIME_SECONDS), signal, exited ? 1 : 0, own, InpMaxPositions, signal == "none" ? 0.0 : lot,
              long_setup ? 1 : 0, short_setup ? 1 : 0, slow_long_cross ? 1 : 0, slow_short_cross ? 1 : 0, fast_long_in_window ? 1 : 0, fast_short_in_window ? 1 : 0, fast_age,
              free_slot ? 1 : 0, risk_ok ? 1 : 0, long_exit ? 1 : 0, short_exit ? 1 : 0, held_long ? 1 : 0, held_short ? 1 : 0));
   if(signal == "long") { if(!Trade_OpenLong(g_ctx, lot, long_sl, 0.0)) Signal_Log(g_ctx, "entry_refused", "side=long"); return; }
   if(signal == "short") { if(!Trade_OpenShort(g_ctx, lot, short_sl, 0.0)) Signal_Log(g_ctx, "entry_refused", "side=short"); return; }
  }
