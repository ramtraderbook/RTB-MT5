// RTB_DEPENDENCY iSAR PERIOD_CURRENT g_sar_handle 0 1 120
#property strict
#include "../Include/RTB/StrategyContext.mqh"
#include "../Include/RTB/PositionOwnership.mqh"
#include "../Include/RTB/RiskSizing.mqh"
#include "../Include/RTB/TradeManagement.mqh"
#include "../Include/RTB/SignalLogger.mqh"

input long InpMagicNumber = 2026110801;
input int InpMaxPositions = 1;
input double InpRiskPerTrade = 50.0;
input double InpFixedLot = 0.0;
input bool InpDiagnosticMode = false;
input int InpMaPeriod = 28;
input int InpHighestPeriod = 29;
input int InpLowestPeriod = 40;
input int InpPersistBars = 7;
input double InpSlCoef = 3.2;
input double InpTpCoef = 3.0;
input int InpSlAtrPeriod = 55;
input int InpTpAtrPeriod = 60;
input int InpFridayExitHour = 22;

const int SECONDS_PER_DAY = 86400;
const int SECONDS_PER_WEEK = 604800;
const int MAX_HISTORY_BARS = 25000;

SStrategyContext g_ctx;
int g_sar_handle = INVALID_HANDLE;

int OnInit()
  {
   if(InpMaxPositions != 1 || InpFixedLot != 0.0 || InpRiskPerTrade <= 0.0 || InpRiskPerTrade > 50.0 || !MathIsValidNumber(InpRiskPerTrade)
      || InpMaPeriod < 2 || InpMaPeriod > 500 || InpHighestPeriod < 1 || InpHighestPeriod > 500 || InpLowestPeriod < 1 || InpLowestPeriod > 500
      || InpPersistBars < 1 || InpPersistBars > 50 || !MathIsValidNumber(InpSlCoef) || InpSlCoef <= 0.0 || !MathIsValidNumber(InpTpCoef) || InpTpCoef <= 0.0
      || InpSlAtrPeriod < 1 || InpSlAtrPeriod > 500 || InpTpAtrPeriod < 1 || InpTpAtrPeriod > 500 || InpFridayExitHour < 0 || InpFridayExitHour > 24)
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
   int per_week = SECONDS_PER_WEEK / PeriodSeconds(_Period);
   int needed = MathMax(2 * per_week + InpLowestPeriod + InpPersistBars + 10, InpHighestPeriod + InpPersistBars + 10);
   // EMA seed influence decays below exp(-38) over 20 periods; ATR needs its period plus one previous close.
   needed = MathMax(needed, MathMax(20 * InpMaPeriod, MathMax(InpSlAtrPeriod, InpTpAtrPeriod) + 2));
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
   if(CopyBuffer(g_sar_handle, 0, 1, 1, sar) != 1 || !MathIsValidNumber(sar[0]))
      return;
   // EMA of highs and of lows (MODE_EMA, alpha 2/(n+1)), seeded at the oldest copied bar and recursed to bar [1].
   double alpha = 2.0 / (InpMaPeriod + 1.0);
   double ema_high = rates[needed - 1].high, ema_low = rates[needed - 1].low;
   for(int i = needed - 2; i >= 0; i--)
     {
      ema_high += alpha * (rates[i].high - ema_high);
      ema_low += alpha * (rates[i].low - ema_low);
     }
   // ATR as MetaTrader's iATR: simple average of the true range over the period ending at bar [1].
   double tr_sum_sl = 0.0, tr_sum_tp = 0.0;
   for(int i = 0; i < MathMax(InpSlAtrPeriod, InpTpAtrPeriod); i++)
     {
      double true_range = MathMax(rates[i].high, rates[i + 1].close) - MathMin(rates[i].low, rates[i + 1].close);
      if(i < InpSlAtrPeriod)
         tr_sum_sl += true_range;
      if(i < InpTpAtrPeriod)
         tr_sum_tp += true_range;
     }
   double atr_sl = tr_sum_sl / InpSlAtrPeriod;
   double atr_tp = tr_sum_tp / InpTpAtrPeriod;
   if(!MathIsValidNumber(atr_sl) || !MathIsValidNumber(atr_tp) || atr_sl <= 0.0 || atr_tp <= 0.0)
      return;
   // Condition 1: closed bar [1] extreme against the EMA of that same price series.
   bool c1_long = rates[0].high > ema_high;
   bool c1_short = rates[0].low < ema_low;
   // Condition 2: SAR of bar [1] against the highest / lowest open of bars 1..InpHighestPeriod.
   double highest_open = rates[0].open, lowest_open = rates[0].open;
   for(int i = 1; i < InpHighestPeriod; i++)
     {
      highest_open = MathMax(highest_open, rates[i].open);
      lowest_open = MathMin(lowest_open, rates[i].open);
     }
   bool c2_long = sar[0] >= highest_open;
   bool c2_short = sar[0] <= lowest_open;
   // Condition 3: for each bar k = 1..InpPersistBars, the previous calendar week's low (high)
   // built from chart bars beats the lowest low (highest high) of InpLowestPeriod bars ending at k.
   bool c3_long = true, c3_short = true, history_ok = true;
   datetime oldest = rates[needed - 1].time;
   for(int k = 0; k < InpPersistBars && history_ok; k++)
     {
      double lowest_low = rates[k].low, highest_high = rates[k].high;
      for(int i = k + 1; i < k + InpLowestPeriod; i++)
        {
         lowest_low = MathMin(lowest_low, rates[i].low);
         highest_high = MathMax(highest_high, rates[i].high);
        }
      datetime week_start = WeekStart(rates[k].time);
      datetime prev_start = week_start - SECONDS_PER_WEEK;
      if(oldest >= prev_start)
        { history_ok = false; break; }
      double week_low = 0.0, week_high = 0.0;
      bool found = false;
      for(int i = k; i < needed; i++)
        {
         if(rates[i].time >= week_start)
            continue;
         if(rates[i].time < prev_start)
            break;
         week_low = found ? MathMin(week_low, rates[i].low) : rates[i].low;
         week_high = found ? MathMax(week_high, rates[i].high) : rates[i].high;
         found = true;
        }
      if(!found)
        { history_ok = false; break; }
      if(!(week_low > lowest_low))
         c3_long = false;
      if(!(week_high < highest_high))
         c3_short = false;
     }
   if(!history_ok)
      return;
   bool long_setup = c1_long && c2_long && c3_long;
   bool short_setup = c1_short && c2_short && c3_short && !long_setup;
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
   double sl_distance = InpSlCoef * atr_sl;
   double sl = want == 1 ? price - sl_distance : price + sl_distance;
   double tp = want == 1 ? price + InpTpCoef * atr_tp : price - InpTpCoef * atr_tp;
   bool flat = own == 0 && pending == 0;
   double lot = want != 0 && flat ? Risk_LotForCashRisk(g_ctx, InpRiskPerTrade, sl_distance / _Point) : 0.0;
   bool risk_ok = lot > 0.0;
   string signal = want == 1 && flat && risk_ok ? "long" : (want == -1 && flat && risk_ok ? "short" : "none");
   Signal_Log(g_ctx, "SIGNAL_EVAL", StringFormat("bar_time=%s;shift=1;signal=%s;own_count=%d;max_positions=%d;lot=%.8f;long_setup=%d;short_setup=%d;c1_long=%d;c2_long=%d;c3_long=%d;c1_short=%d;c2_short=%d;c3_short=%d;weekend_block=%d;reversed=%d;risk_ok=%d",
              TimeToString(rates[0].time, TIME_DATE | TIME_SECONDS), signal, own, InpMaxPositions, signal == "none" ? 0.0 : lot,
              long_setup ? 1 : 0, short_setup ? 1 : 0, c1_long ? 1 : 0, c2_long ? 1 : 0, c3_long ? 1 : 0,
              c1_short ? 1 : 0, c2_short ? 1 : 0, c3_short ? 1 : 0, blocked ? 1 : 0, reversed, risk_ok ? 1 : 0));
   if(signal == "long")
     {
      if(!Trade_OpenLong(g_ctx, lot, sl, tp))
         return;
     }
   else if(signal == "short")
     {
      if(!Trade_OpenShort(g_ctx, lot, sl, tp))
         return;
     }
  }
