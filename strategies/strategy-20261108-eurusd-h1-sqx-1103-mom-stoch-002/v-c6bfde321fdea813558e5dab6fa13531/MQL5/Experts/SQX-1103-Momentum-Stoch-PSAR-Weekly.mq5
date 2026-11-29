// RTB_DEPENDENCY iSAR PERIOD_CURRENT g_sar_handle 0 1 120
#property strict
#include "../Include/RTB/StrategyContext.mqh"
#include "../Include/RTB/PositionOwnership.mqh"
#include "../Include/RTB/RiskSizing.mqh"
#include "../Include/RTB/TradeManagement.mqh"
#include "../Include/RTB/SignalLogger.mqh"

input long InpMagicNumber = 2026110811;
input int InpMaxPositions = 1;
input double InpRiskPerTrade = 50.0;
input double InpFixedLot = 0.0;
input bool InpDiagnosticMode = false;
input int InpMomentumPeriod = 20;
input int InpStdDevPeriod = 20;
input int InpSlowKPeriod = 96;
input int InpSlowDPeriod = 70;
input int InpFastKPeriod = 9;
input int InpFastDPeriod = 3;
input int InpStochSlowing = 7;
input int InpMomentumBars = 8;
input int InpStochBars = 7;
input int InpExitBars = 30;
input double InpSlCoef = 3.4;
input int InpSlAtrPeriod = 94;
input int InpFridayExitHour = 22;

const int SECONDS_PER_DAY = 86400;
const int SECONDS_PER_WEEK = 604800;
const int MAX_HISTORY_BARS = 25000;

SStrategyContext g_ctx;
int g_sar_handle = INVALID_HANDLE;
int g_bars_held = 0;

int OnInit()
  {
   if(InpMaxPositions != 1 || InpFixedLot != 0.0 || InpRiskPerTrade <= 0.0 || InpRiskPerTrade > 50.0 || !MathIsValidNumber(InpRiskPerTrade)
      || InpMomentumPeriod < 1 || InpMomentumPeriod > 500 || InpStdDevPeriod < 2 || InpStdDevPeriod > 500
      || InpSlowKPeriod < 1 || InpSlowKPeriod > 500 || InpSlowDPeriod < 1 || InpSlowDPeriod > 500
      || InpFastKPeriod < 1 || InpFastKPeriod > 500 || InpFastDPeriod < 1 || InpFastDPeriod > 500
      || InpStochSlowing < 1 || InpStochSlowing > 100 || InpMomentumBars < 1 || InpMomentumBars > 100
      || InpStochBars < 1 || InpStochBars > 100 || InpExitBars < 1 || InpExitBars > 1000
      || !MathIsValidNumber(InpSlCoef) || InpSlCoef <= 0.0 || InpSlAtrPeriod < 1 || InpSlAtrPeriod > 500
      || InpFridayExitHour < 0 || InpFridayExitHour > 24)
      return INIT_PARAMETERS_INCORRECT;
   if(!Context_Init(g_ctx, InpMagicNumber, _Symbol, _Period, InpMaxPositions, InpDiagnosticMode))
      return INIT_FAILED;
   g_sar_handle = iSAR(_Symbol, _Period, 0.02, 0.10);
   if(g_sar_handle == INVALID_HANDLE)
      return INIT_FAILED;
   return INIT_SUCCEEDED;
  }

void OnDeinit(const int reason)
  {
   if(g_sar_handle != INVALID_HANDLE)
      IndicatorRelease(g_sar_handle);
  }

// Monday-based weekday of a server time (1970-01-01 was a Thursday): 0 = Monday .. 6 = Sunday.
int WeekdayMonday(const datetime t)
  {
   long day = (long)t / SECONDS_PER_DAY;
   return (int)((day + 3) % 7);
  }

datetime WeekStart(const datetime t)
  {
   long day = (long)t / SECONDS_PER_DAY;
   return (datetime)((day - WeekdayMonday(t)) * SECONDS_PER_DAY);
  }

// Friday from InpFridayExitHour until the end of the week: close everything, open nothing.
bool WeekendBlocked(const datetime t)
  {
   int weekday = WeekdayMonday(t);
   int hour = (int)(((long)t % SECONDS_PER_DAY) / 3600);
   return (weekday == 4 && hour >= InpFridayExitHour) || weekday == 5 || weekday == 6;
  }

// MetaTrader iStochastic main line (MODE_SMA, STO_LOWHIGH) for series indexes 0..count-1:
// each value sums close-minus-lowest and the high-low range over `slowing` bars.
void StochMainSeries(const MqlRates &rates[], const int count, const int k_period, const int slowing, double &main[])
  {
   int span = count + slowing - 1;
   double close_minus_low[], range[];
   ArrayResize(close_minus_low, span);
   ArrayResize(range, span);
   for(int j = 0; j < span; j++)
     {
      double lowest = rates[j].low, highest = rates[j].high;
      for(int m = j + 1; m < j + k_period; m++)
        {
         lowest = MathMin(lowest, rates[m].low);
         highest = MathMax(highest, rates[m].high);
        }
      close_minus_low[j] = rates[j].close - lowest;
      range[j] = highest - lowest;
     }
   ArrayResize(main, count);
   for(int i = 0; i < count; i++)
     {
      double num = 0.0, den = 0.0;
      for(int j = i; j < i + slowing; j++)
        {
         num += close_minus_low[j];
         den += range[j];
        }
      main[i] = den > 0.0 ? 100.0 * num / den : 100.0;
     }
  }

// MetaTrader iStdDev (MODE_SMA, PRICE_CLOSE): population deviation of closes around their SMA.
double CloseStdDev(const MqlRates &rates[], const int i, const int period)
  {
   double mean = 0.0;
   for(int j = i; j < i + period; j++)
      mean += rates[j].close;
   mean /= period;
   double acc = 0.0;
   for(int j = i; j < i + period; j++)
      acc += (rates[j].close - mean) * (rates[j].close - mean);
   return MathSqrt(acc / period);
  }

// Close of the last chart bar strictly before a server-time boundary; false when absent.
bool CloseBefore(const MqlRates &rates[], const int count, const datetime boundary, double &value)
  {
   for(int i = 0; i < count; i++)
     {
      if(rates[i].time < boundary)
        {
         value = rates[i].close;
         return true;
        }
     }
   return false;
  }

void OnTick()
  {
   MqlTick tick;
   if(!SymbolInfoTick(_Symbol, tick) || tick.time <= 0 || !MathIsValidNumber(tick.bid) || !MathIsValidNumber(tick.ask) || tick.bid <= 0.0 || tick.ask < tick.bid)
      return;
   bool blocked = WeekendBlocked(tick.time);
   int own = 0, pending = 0;
   if(blocked)
     {
      if(!Trade_ReadOwnBook(g_ctx, own, pending))
         return;
      if(own > 0)
        {
         int closed = Trade_CloseAllOwn(g_ctx);
         if(closed < own)
            return;
        }
     }
   if(!Context_IsNewBar(g_ctx))
      return;
   if(!Trade_ReadOwnBook(g_ctx, own, pending))
      return;
   // Time exit: a position closes once it has been held for InpExitBars completed bars.
   int time_exit = 0;
   if(own > 0)
     {
      g_bars_held++;
      if(g_bars_held >= InpExitBars)
        {
         int closed = Trade_CloseAllOwn(g_ctx);
         time_exit = closed > 0 ? 1 : 0;
         if(!Trade_ReadOwnBook(g_ctx, own, pending))
            return;
        }
     }
   if(own == 0)
      g_bars_held = 0;
   int per_week = SECONDS_PER_WEEK / PeriodSeconds(_Period);
   int stoch_depth = MathMax(InpStochBars + InpSlowDPeriod + InpStochSlowing + InpSlowKPeriod,
                             InpStochBars + InpStochSlowing + InpFastKPeriod);
   int needed = MathMax(3 * per_week + 10, stoch_depth + 10);
   needed = MathMax(needed, MathMax(InpMomentumBars + InpMomentumPeriod, InpMomentumBars + InpStdDevPeriod) + 10);
   needed = MathMax(needed, InpSlAtrPeriod + 2);
   if(needed > MAX_HISTORY_BARS)
      return;
   MqlRates rates[];
   ArraySetAsSeries(rates, true);
   if(CopyRates(_Symbol, _Period, 1, needed, rates) != needed)
      return;
   if(BarsCalculated(g_sar_handle) < needed)
      return;
   double sar[];
   ArraySetAsSeries(sar, true);
   if(CopyBuffer(g_sar_handle, 0, 1, 2, sar) != 2 || !MathIsValidNumber(sar[0]) || !MathIsValidNumber(sar[1]))
      return;
   // ATR as MetaTrader's iATR: simple average of the true range over the period ending at bar [1].
   double tr_sum = 0.0;
   for(int i = 0; i < InpSlAtrPeriod; i++)
      tr_sum += MathMax(rates[i].high, rates[i + 1].close) - MathMin(rates[i].low, rates[i + 1].close);
   double atr = tr_sum / InpSlAtrPeriod;
   if(!MathIsValidNumber(atr) || atr <= 0.0)
      return;
   // Condition 1: Momentum (close ratio x 100) against StdDev of closes on bars 1..InpMomentumBars.
   bool c_mom_long = true, c_mom_short = true;
   for(int i = 0; i < InpMomentumBars; i++)
     {
      double base = rates[i + InpMomentumPeriod].close;
      if(base <= 0.0)
         return;
      double momentum = rates[i].close * 100.0 / base;
      double deviation = CloseStdDev(rates, i, InpStdDevPeriod);
      if(!(momentum > deviation))
         c_mom_long = false;
      if(!(momentum < deviation))
         c_mom_short = false;
     }
   // Condition 2: slow Stochastic signal %D against fast Stochastic main %K on bars 1..InpStochBars.
   // The signal line is the simple average of the main line over InpSlowDPeriod bars.
   double slow_main[], fast_main[];
   StochMainSeries(rates, InpStochBars + InpSlowDPeriod - 1, InpSlowKPeriod, InpStochSlowing, slow_main);
   StochMainSeries(rates, InpStochBars, InpFastKPeriod, InpStochSlowing, fast_main);
   bool c_stoch_long = true, c_stoch_short = true;
   for(int i = 0; i < InpStochBars; i++)
     {
      double slow_d = 0.0;
      for(int j = i; j < i + InpSlowDPeriod; j++)
         slow_d += slow_main[j];
      slow_d /= InpSlowDPeriod;
      double fast_k = fast_main[i];
      if(!(slow_d < fast_k))
         c_stoch_long = false;
      if(!(slow_d > fast_k))
         c_stoch_short = false;
     }
   // Condition 3: last completed week's close (chart bars, Monday..Sunday server time) crosses SAR.
   datetime this_week = WeekStart(tick.time);
   double close_w1 = 0.0, close_w2 = 0.0;
   if(rates[needed - 1].time >= this_week - 2 * SECONDS_PER_WEEK)
      return;
   if(!CloseBefore(rates, needed, this_week, close_w1) || !CloseBefore(rates, needed, this_week - SECONDS_PER_WEEK, close_w2))
      return;
   bool c_cross_long = close_w1 < sar[0] && close_w2 >= sar[1];
   bool c_cross_short = close_w1 > sar[0] && close_w2 <= sar[1];
   bool long_setup = c_mom_long && c_stoch_long && c_cross_long;
   bool short_setup = c_mom_short && c_stoch_short && c_cross_short && !long_setup;
   int want = long_setup ? 1 : (short_setup ? -1 : 0);
   if(blocked)
      want = 0;
   int reversed = 0;
   if(want != 0 && own > 0)
     {
      STradeStopSnapshot held;
      if(!Trade_ReadSingleOwnStop(g_ctx, held))
         want = 0;
      else if((want == 1 && held.side == POSITION_TYPE_BUY) || (want == -1 && held.side == POSITION_TYPE_SELL))
         want = 0;
      else
        {
         int closed = Trade_CloseAllOwn(g_ctx);
         reversed = closed > 0 ? 1 : 0;
         if(!Trade_ReadOwnBook(g_ctx, own, pending) || own != 0)
            want = 0;
        }
     }
   double price = want == 1 ? tick.ask : tick.bid;
   double sl_distance = InpSlCoef * atr;
   double sl = want == 1 ? price - sl_distance : price + sl_distance;
   bool flat = own == 0 && pending == 0;
   double lot = want != 0 && flat ? Risk_LotForCashRisk(g_ctx, InpRiskPerTrade, sl_distance / _Point) : 0.0;
   bool risk_ok = lot > 0.0;
   string signal = want == 1 && flat && risk_ok ? "long" : (want == -1 && flat && risk_ok ? "short" : "none");
   Signal_Log(g_ctx, "SIGNAL_EVAL", StringFormat("bar_time=%s;shift=1;signal=%s;own_count=%d;max_positions=%d;lot=%.8f;long_setup=%d;short_setup=%d;c_mom_long=%d;c_stoch_long=%d;c_cross_long=%d;c_mom_short=%d;c_stoch_short=%d;c_cross_short=%d;weekend_block=%d;flat=%d;time_exit=%d;reversed=%d;risk_ok=%d",
              TimeToString(rates[0].time, TIME_DATE | TIME_SECONDS), signal, own, InpMaxPositions, signal == "none" ? 0.0 : lot,
              long_setup ? 1 : 0, short_setup ? 1 : 0, c_mom_long ? 1 : 0, c_stoch_long ? 1 : 0, c_cross_long ? 1 : 0,
              c_mom_short ? 1 : 0, c_stoch_short ? 1 : 0, c_cross_short ? 1 : 0, blocked ? 1 : 0, flat ? 1 : 0, time_exit, reversed, risk_ok ? 1 : 0));
   if(signal == "long")
     {
      if(!Trade_OpenLong(g_ctx, lot, sl, 0.0))
         return;
      g_bars_held = 0;
     }
   else if(signal == "short")
     {
      if(!Trade_OpenShort(g_ctx, lot, sl, 0.0))
         return;
      g_bars_held = 0;
     }
  }
