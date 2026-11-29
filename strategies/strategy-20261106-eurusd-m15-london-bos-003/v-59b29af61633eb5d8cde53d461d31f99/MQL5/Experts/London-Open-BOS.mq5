#property strict
#include "../Include/RTB/StrategyContext.mqh"
#include "../Include/RTB/PositionOwnership.mqh"
#include "../Include/RTB/RiskSizing.mqh"
#include "../Include/RTB/TradeManagement.mqh"
#include "../Include/RTB/SignalLogger.mqh"

input long InpMagicNumber = 2026110602;
input int InpMaxPositions = 1;
input double InpRiskPerTrade = 50.0;
input double InpFixedLot = 0.10;
input bool InpDiagnosticMode = false;
input int InpRangeStartHour = 8;
input int InpRangeStartMinute = 0;
input int InpRangeEndHour = 10;
input int InpRangeEndMinute = 30;
input int InpWindowEndHour = 11;
input int InpWindowEndMinute = 30;
input double InpStopPips = 11.0;
input double InpRewardRisk = 2.0;
input int InpTimeExitMinutes = 240;
input int InpUseFvgFilter = 0;
input int InpFvgLookbackBars = 4;

SStrategyContext g_ctx;
datetime g_entry_time = 0;
datetime g_entry_day = 0;

int OnInit()
  {
   int start = InpRangeStartHour * 60 + InpRangeStartMinute;
   int end = InpRangeEndHour * 60 + InpRangeEndMinute;
   int window_end = InpWindowEndHour * 60 + InpWindowEndMinute;
   if(InpMaxPositions != 1 || InpRangeStartHour < 0 || InpRangeStartHour > 23
      || InpRangeEndHour < 0 || InpRangeEndHour > 23 || InpWindowEndHour < 0 || InpWindowEndHour > 23
      || InpRangeStartMinute < 0 || InpRangeStartMinute > 59 || InpRangeEndMinute < 0
      || InpRangeEndMinute > 59 || InpWindowEndMinute < 0 || InpWindowEndMinute > 59
      || start >= end || end >= window_end || InpUseFvgFilter < 0 || InpUseFvgFilter > 1
      || InpFvgLookbackBars < 1 || InpFvgLookbackBars > 20 || InpTimeExitMinutes < 1
      || !MathIsValidNumber(InpStopPips) || InpStopPips <= 0
      || !MathIsValidNumber(InpRewardRisk) || InpRewardRisk <= 0
      || !MathIsValidNumber(InpRiskPerTrade) || InpRiskPerTrade <= 0)
      return INIT_PARAMETERS_INCORRECT;
   if(!Context_Init(g_ctx, InpMagicNumber, _Symbol, _Period, InpMaxPositions, InpDiagnosticMode))
      return INIT_FAILED;
   return INIT_SUCCEEDED;
  }

void OnDeinit(const int reason)
  {
   // No indicator handles or resources to release.
  }

void OnTick()
  {
   int own_positions = 0, own_pending = 0;
   if(!Trade_ReadOwnBook(g_ctx, own_positions, own_pending)) return;
   datetime now = TimeCurrent();
   if(now <= 0) return;
   bool new_bar = Context_IsNewBar(g_ctx);
   bool exited = false;
   if(own_positions == 1)
     {
      // Reinitialization loses the entry clock, including in the tester: restart it on the first evaluated bar.
      if(g_entry_time == 0 && new_bar) g_entry_time = now;
      if(g_entry_time > 0 && now - g_entry_time >= InpTimeExitMinutes * 60)
        {
         if(Trade_CloseAllOwn(g_ctx) != own_positions) return;
         exited = true;
         own_positions = 0;
         g_entry_time = 0;
        }
     }
   else g_entry_time = 0;
   if(!new_bar) return;
   MqlRates bars[];
   ArraySetAsSeries(bars, true);
   int period_seconds = PeriodSeconds(_Period);
   if(period_seconds <= 0) return;
   // One server day of bars plus the FVG lookback covers every bar the rules read.
   int count = CopyRates(_Symbol, _Period, 1, 86400 / period_seconds + InpFvgLookbackBars + 3, bars);
   if(count < InpFvgLookbackBars + 2) return;
   MqlDateTime dt;
   if(!TimeToStruct(bars[0].time, dt)) return;
   dt.hour = 0; dt.min = 0; dt.sec = 0;
   datetime day = StructToTime(dt);
   if(day <= 0) return;
   bool closed_today = false;
   if(!Trade_ReadOwnCloseBetween(g_ctx, day, now, closed_today)) return;
   bool traded_today = closed_today || g_entry_day == day;
   int minutes = (int)((bars[0].time - day) / 60);
   int start = InpRangeStartHour * 60 + InpRangeStartMinute;
   int end = InpRangeEndHour * 60 + InpRangeEndMinute;
   int window_end = InpWindowEndHour * 60 + InpWindowEndMinute;
   double hi = 0.0, lo = 0.0;
   int range_count = 0;
   for(int i = 0; i < count; i++)
     {
      if(bars[i].time < day) break;
      int t = (int)((bars[i].time - day) / 60);
      if(t >= start && t < end)
        {
         if(!MathIsValidNumber(bars[i].high) || !MathIsValidNumber(bars[i].low)
            || bars[i].low <= 0 || bars[i].high < bars[i].low) return;
         if(range_count == 0) { hi = bars[i].high; lo = bars[i].low; }
         else { hi = MathMax(hi, bars[i].high); lo = MathMin(lo, bars[i].low); }
         range_count++;
        }
     }
   bool range_ready = range_count > 0 && minutes >= end;
   bool in_window = minutes >= end && minutes < window_end;
   bool break_up = range_ready && bars[0].close > hi;
   bool break_down = range_ready && bars[0].close < lo;
   bool bull_gap = false, bear_gap = false;
   for(int i = 0; i < InpFvgLookbackBars; i++)
     {
      if(bars[i].low > bars[i+2].high) bull_gap = true;
      if(bars[i].high < bars[i+2].low) bear_gap = true;
     }
   bool fvg_ok = InpUseFvgFilter == 0 || (break_up && bull_gap) || (break_down && bear_gap);
   bool flat_book = own_positions == 0 && own_pending == 0;
   bool buy = in_window && break_up && !traded_today && fvg_ok && flat_book && !exited;
   bool sell = in_window && break_down && !traded_today && fvg_ok && flat_book && !exited;
   double lot = 0.0, stop = 0.0, target = 0.0;
   bool risk_ok = false;
   string signal = "none";
   MqlTick quote;
   if(buy || sell)
     {
      if(!SymbolInfoTick(_Symbol, quote) || quote.bid <= 0 || quote.ask < quote.bid) return;
      double pip = (_Digits == 3 || _Digits == 5) ? 10.0 * _Point : _Point;
      double distance = InpStopPips * pip;
      double price = buy ? quote.ask : quote.bid;
      stop = NormalizeDouble(buy ? price - distance : price + distance, _Digits);
      target = NormalizeDouble(buy ? price + InpRewardRisk * distance : price - InpRewardRisk * distance, _Digits);
      lot = Risk_LotForCashRisk(g_ctx, InpRiskPerTrade, distance / _Point);
      if(lot > 0 && stop > 0 && target > 0) { risk_ok = true; signal = buy ? "long" : "short"; }
     }
   Signal_Log(g_ctx, "SIGNAL_EVAL", StringFormat("bar_time=%s;shift=1;signal=%s;own_count=%d;max_positions=%d;lot=%.8f;in_window=%d;range_ready=%d;break_up=%d;break_down=%d;traded_today=%d;fvg_ok=%d;flat_book=%d;risk_ok=%d;exit=%d",
      TimeToString(bars[0].time, TIME_DATE | TIME_SECONDS), signal, own_positions, InpMaxPositions, lot,
      (int)in_window, (int)range_ready, (int)break_up, (int)break_down, (int)traded_today,
      (int)fvg_ok, (int)flat_book, (int)risk_ok, (int)exited));
   if(signal == "long") { if(!Trade_OpenLong(g_ctx, lot, stop, target)) return; g_entry_time = TimeCurrent(); g_entry_day = day; }
   else if(signal == "short") { if(!Trade_OpenShort(g_ctx, lot, stop, target)) return; g_entry_time = TimeCurrent(); g_entry_day = day; }
  }
