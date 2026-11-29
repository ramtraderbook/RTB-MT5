#property strict
// RTB_DEPENDENCY rsi_1 PERIOD_CURRENT g_rsi_handle 0 1 400
// RTB_DEPENDENCY rsi_oldest PERIOD_CURRENT g_rsi_handle 0 50 400
// RTB_DEPENDENCY atr_1 PERIOD_CURRENT g_atr_handle 0 1 400
#include "../Include/RTB/StrategyContext.mqh"
#include "../Include/RTB/PositionOwnership.mqh"
#include "../Include/RTB/RiskSizing.mqh"
#include "../Include/RTB/TradeManagement.mqh"
#include "../Include/RTB/SignalLogger.mqh"

input long InpMagicNumber = 2026110601;
input int InpMaxPositions = 1;
input double InpRiskPerTrade = 50.0;
input double InpFixedLot = 0.10;
input bool InpDiagnosticMode = false;
input int InpDonchianLen = 96;
input int InpVolMaPeriod = 30;
input int InpRsiPeriod = 14;
input double InpRsiLow = 30.0;
input double InpRsiHigh = 70.0;
input int InpRsiLookback = 10;
input double InpWidthRatio = 0.8;
input int InpWidthAvgPeriod = 96;
input int InpSwingLookback = 10;
input int InpAtrPeriod = 14;
input double InpMinSlAtr = 0.5;
input double InpRrRatio = 1.5;
SStrategyContext g_ctx;
int g_rsi_handle = INVALID_HANDLE;
int g_atr_handle = INVALID_HANDLE;

int OnInit()
  {
   if(InpMaxPositions != 1 || InpDonchianLen < 2 || InpDonchianLen > 300
      || InpVolMaPeriod < 2 || InpVolMaPeriod > 100 || InpRsiPeriod < 2
      || InpRsiLookback < 1 || InpRsiLookback > 50 || InpWidthAvgPeriod < 1
      || InpWidthAvgPeriod > 300 || InpSwingLookback < 1 || InpSwingLookback > 50
      || InpAtrPeriod < 2 || !MathIsValidNumber(InpRsiLow) || !MathIsValidNumber(InpRsiHigh)
      || InpRsiLow <= 0 || InpRsiHigh >= 100 || InpRsiLow >= InpRsiHigh
      || !MathIsValidNumber(InpWidthRatio) || InpWidthRatio <= 0
      || !MathIsValidNumber(InpMinSlAtr) || InpMinSlAtr <= 0
      || !MathIsValidNumber(InpRrRatio) || InpRrRatio <= 0
      || !MathIsValidNumber(InpRiskPerTrade) || InpRiskPerTrade <= 0)
      return INIT_PARAMETERS_INCORRECT;
   if(!Context_Init(g_ctx, InpMagicNumber, _Symbol, _Period, InpMaxPositions, InpDiagnosticMode))
      return INIT_FAILED;
   g_rsi_handle = iRSI(_Symbol, PERIOD_CURRENT, InpRsiPeriod, PRICE_CLOSE);
   g_atr_handle = iATR(_Symbol, PERIOD_CURRENT, InpAtrPeriod);
   if(g_rsi_handle == INVALID_HANDLE || g_atr_handle == INVALID_HANDLE)
      return INIT_FAILED;
   return INIT_SUCCEEDED;
  }
void OnDeinit(const int reason)
  {
   if(g_rsi_handle != INVALID_HANDLE) IndicatorRelease(g_rsi_handle);
   if(g_atr_handle != INVALID_HANDLE) IndicatorRelease(g_atr_handle);
  }
void OnTick()
  {
   if(!Context_IsNewBar(g_ctx)) return;
   int own_positions = 0, own_pending = 0;
   if(!Trade_ReadOwnBook(g_ctx, own_positions, own_pending)) return;
   int count = MathMax(InpDonchianLen + InpWidthAvgPeriod - 1, InpDonchianLen + 1);
   count = MathMax(count, MathMax(InpVolMaPeriod, InpSwingLookback));
   MqlRates bars[];
   double rsi[], atr[];
   ArraySetAsSeries(bars, true);
   ArraySetAsSeries(rsi, true);
   ArraySetAsSeries(atr, true);
   if(CopyRates(_Symbol, _Period, 1, count, bars) != count
      || CopyBuffer(g_rsi_handle, 0, 1, InpRsiLookback, rsi) != InpRsiLookback
      || CopyBuffer(g_atr_handle, 0, 1, 1, atr) != 1) return;
   if(!MathIsValidNumber(atr[0]) || atr[0] <= 0.0) return;
   double min_rsi = 100.0, max_rsi = 0.0;
   for(int i = 0; i < InpRsiLookback; i++)
     {
      if(!MathIsValidNumber(rsi[i]) || rsi[i] < 0 || rsi[i] > 100) return;
      min_rsi = MathMin(min_rsi, rsi[i]);
      max_rsi = MathMax(max_rsi, rsi[i]);
     }
   double width_sum = 0.0, width = 0.0, mid1 = 0.0, mid2 = 0.0;
   for(int i = 0; i < MathMax(InpWidthAvgPeriod, 2); i++)
     {
      double upper = bars[i].high, lower = bars[i].low;
      for(int j = 0; j < InpDonchianLen; j++)
        {
         if(!MathIsValidNumber(bars[i+j].high) || !MathIsValidNumber(bars[i+j].low)
            || bars[i+j].low <= 0 || bars[i+j].high < bars[i+j].low) return;
         upper = MathMax(upper, bars[i+j].high);
         lower = MathMin(lower, bars[i+j].low);
        }
      if(i < InpWidthAvgPeriod) width_sum += upper - lower;
      if(i == 0) { width = upper - lower; mid1 = (upper + lower) / 2.0; }
      if(i == 1) mid2 = (upper + lower) / 2.0;
     }
   double volume_sum = 0.0, swing_low = bars[0].low, swing_high = bars[0].high;
   for(int i = 0; i < InpVolMaPeriod; i++) volume_sum += (double)bars[i].tick_volume;
   for(int i = 0; i < InpSwingLookback; i++)
     { swing_low = MathMin(swing_low, bars[i].low); swing_high = MathMax(swing_high, bars[i].high); }
   const bool cross_up = bars[0].close > bars[0].open && bars[0].close > mid1 && bars[1].close <= mid2;
   const bool cross_down = bars[0].close < bars[0].open && bars[0].close < mid1 && bars[1].close >= mid2;
   const bool volume_ok = (double)bars[0].tick_volume > volume_sum / InpVolMaPeriod;
   const bool rsi_long = min_rsi < InpRsiLow && rsi[0] < InpRsiHigh;
   const bool rsi_short = max_rsi > InpRsiHigh && rsi[0] > InpRsiLow;
   const bool width_ok = width >= InpWidthRatio * width_sum / InpWidthAvgPeriod;
   MqlTick quote;
   double tick_size = 0.0;
   if(!SymbolInfoTick(_Symbol, quote) || quote.bid <= 0 || quote.ask < quote.bid
      || !SymbolInfoDouble(_Symbol, SYMBOL_TRADE_TICK_SIZE, tick_size) || tick_size <= 0) return;
   if(own_positions == 1 && !width_ok)
     {
      STradeStopSnapshot position;
      if(!Trade_ReadOwnStopAt(g_ctx, 0, position)) return;
      if((position.side == POSITION_TYPE_BUY && quote.bid > position.opened)
         || (position.side == POSITION_TYPE_SELL && quote.ask < position.opened))
        {
         if(Trade_CloseAllOwn(g_ctx) != own_positions) return;
        }
      return;
     }
   bool flat_book = own_positions == 0 && own_pending == 0;
   bool buy = flat_book && cross_up && volume_ok && rsi_long && width_ok;
   bool sell = flat_book && cross_down && volume_ok && rsi_short && width_ok;
   double stop = 0.0, target = 0.0, lot = 0.0;
   bool risk_ok = false;
   string signal = "none";
   if(buy)
     {
      stop = NormalizeDouble(MathFloor(MathMin(swing_low, quote.ask - InpMinSlAtr * atr[0]) / tick_size) * tick_size, _Digits);
      target = NormalizeDouble(MathCeil((quote.ask + InpRrRatio * (quote.ask - stop)) / tick_size) * tick_size, _Digits);
      if(stop > 0 && stop < quote.bid)
        {
         lot = Risk_LotForCashRisk(g_ctx, InpRiskPerTrade, (quote.ask - stop) / _Point);
         if(lot > 0) { risk_ok = true; signal = "long"; }
        }
     }
   else if(sell)
     {
      stop = NormalizeDouble(MathCeil(MathMax(swing_high, quote.bid + InpMinSlAtr * atr[0]) / tick_size) * tick_size, _Digits);
      target = NormalizeDouble(MathFloor((quote.bid - InpRrRatio * (stop - quote.bid)) / tick_size) * tick_size, _Digits);
      if(stop > quote.ask && target > 0)
        {
         lot = Risk_LotForCashRisk(g_ctx, InpRiskPerTrade, (stop - quote.bid) / _Point);
         if(lot > 0) { risk_ok = true; signal = "short"; }
        }
     }
   Signal_Log(g_ctx, "SIGNAL_EVAL", StringFormat("bar_time=%s;shift=1;signal=%s;own_count=%d;max_positions=%d;lot=%.8f;cross_up=%d;cross_down=%d;volume_ok=%d;rsi_long=%d;rsi_short=%d;width_ok=%d;flat_book=%d;risk_ok=%d",
      TimeToString(bars[0].time, TIME_DATE | TIME_SECONDS), signal, own_positions, InpMaxPositions, lot,
      (int)cross_up, (int)cross_down, (int)volume_ok, (int)rsi_long, (int)rsi_short, (int)width_ok, (int)flat_book, (int)risk_ok));
   if(signal == "long") { if(!Trade_OpenLong(g_ctx, lot, stop, target)) return; }
   else if(signal == "short") { if(!Trade_OpenShort(g_ctx, lot, stop, target)) return; }
  }
