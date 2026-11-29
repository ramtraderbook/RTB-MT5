#property strict

// RTB_DEPENDENCY macd_main_1 PERIOD_CURRENT g_macd_handle 0 1 200
// RTB_DEPENDENCY macd_main_2 PERIOD_CURRENT g_macd_handle 0 2 200
// RTB_DEPENDENCY macd_signal_1 PERIOD_CURRENT g_macd_handle 1 1 200
// RTB_DEPENDENCY macd_signal_2 PERIOD_CURRENT g_macd_handle 1 2 200
// RTB_DEPENDENCY psar_1 PERIOD_CURRENT g_sar_handle 0 1 200
#include "../Include/RTB/StrategyContext.mqh"
#include "../Include/RTB/PositionOwnership.mqh"
#include "../Include/RTB/RiskSizing.mqh"
#include "../Include/RTB/TradeManagement.mqh"
#include "../Include/RTB/SignalLogger.mqh"

input long InpMagicNumber = 2026110501;
input int InpMaxPositions = 1;
input double InpRiskPerTrade = 50.0;
input double InpFixedLot = 0.10;
input bool InpDiagnosticMode = false;
input int InpMacdFast = 12;
input int InpMacdSlow = 26;
input int InpMacdSignal = 9;
input double InpSarStep = 0.02;
input double InpSarMax = 0.2;
input int InpUsePsar = 1;
input double InpSlOffsetPips = 10.0;
input double InpEntryBufferPips = 1.0;

SStrategyContext g_ctx;
int g_macd_handle = INVALID_HANDLE;
int g_sar_handle = INVALID_HANDLE;

// Virtual stop order armed on a key bar; valid only during the following bar.
int g_armed_dir = 0;
double g_armed_level = 0.0;
double g_armed_sl = 0.0;

int OnInit()
  {
   if(InpMacdFast < 1 || InpMacdSlow <= InpMacdFast || InpMacdSignal < 1
      || !MathIsValidNumber(InpRiskPerTrade) || InpRiskPerTrade <= 0.0
      || !MathIsValidNumber(InpSarStep) || InpSarStep <= 0.0
      || !MathIsValidNumber(InpSarMax) || InpSarMax < InpSarStep
      || (InpUsePsar != 0 && InpUsePsar != 1)
      || !MathIsValidNumber(InpSlOffsetPips) || InpSlOffsetPips < 0.0
      || !MathIsValidNumber(InpEntryBufferPips) || InpEntryBufferPips < 0.0)
      return INIT_PARAMETERS_INCORRECT;
   if(!Context_Init(g_ctx, InpMagicNumber, _Symbol, _Period,
                    InpMaxPositions, InpDiagnosticMode))
      return INIT_FAILED;

   g_macd_handle = iMACD(_Symbol, PERIOD_CURRENT, InpMacdFast, InpMacdSlow, InpMacdSignal, PRICE_CLOSE);
   g_sar_handle = iSAR(_Symbol, PERIOD_CURRENT, InpSarStep, InpSarMax);
   if(g_macd_handle == INVALID_HANDLE || g_sar_handle == INVALID_HANDLE)
      return INIT_FAILED;
   return INIT_SUCCEEDED;
  }

void OnDeinit(const int reason)
  {
   if(g_macd_handle != INVALID_HANDLE)
      IndicatorRelease(g_macd_handle);
   if(g_sar_handle != INVALID_HANDLE)
      IndicatorRelease(g_sar_handle);
  }

void OnTick()
  {
   if(Context_IsNewBar(g_ctx))
     {
      EvaluateClosedBar();
      return;
     }
   if(g_armed_dir == 0)
      return;

   // Intrabar: trigger the armed virtual stop once when price touches its level.
   int own_positions = 0;
   int own_pending = 0;
   if(!Trade_ReadOwnBook(g_ctx, own_positions, own_pending))
      return;
   if(own_positions != 0 || own_pending != 0)
     {
      g_armed_dir = 0;
      return;
     }
   MqlTick quote;
   if(!SymbolInfoTick(_Symbol, quote) || !MathIsValidNumber(quote.ask) || !MathIsValidNumber(quote.bid)
      || quote.ask <= 0.0 || quote.bid <= 0.0 || quote.ask < quote.bid)
      return;

   if(g_armed_dir > 0 && quote.ask >= g_armed_level)
     {
      const int dir = g_armed_dir;
      g_armed_dir = 0;
      if(dir > 0 && g_armed_sl > 0.0 && g_armed_sl < quote.bid)
        {
         const double lot = Risk_LotForCashRisk(g_ctx, InpRiskPerTrade, (quote.ask - g_armed_sl) / _Point);
         if(lot > 0.0)
           {
            if(!Trade_OpenLong(g_ctx, lot, g_armed_sl, 0.0))
               return;
           }
        }
     }
   else if(g_armed_dir < 0 && quote.bid <= g_armed_level)
     {
      const int dir = g_armed_dir;
      g_armed_dir = 0;
      if(dir < 0 && g_armed_sl > quote.ask)
        {
         const double lot = Risk_LotForCashRisk(g_ctx, InpRiskPerTrade, (g_armed_sl - quote.bid) / _Point);
         if(lot > 0.0)
           {
            if(!Trade_OpenShort(g_ctx, lot, g_armed_sl, 0.0))
               return;
           }
        }
     }
  }

void EvaluateClosedBar()
  {
   // Any virtual stop from the previous key bar expires at this bar open.
   g_armed_dir = 0;
   g_armed_level = 0.0;
   g_armed_sl = 0.0;

   int own_positions = 0;
   int own_pending = 0;
   if(!Trade_ReadOwnBook(g_ctx, own_positions, own_pending))
      return;

   // bars[0] is the key bar (closed bar [1]).
   MqlRates bars[];
   ArraySetAsSeries(bars, true);
   if(CopyRates(_Symbol, _Period, 1, 1, bars) != 1)
      return;

   double macd_main[], macd_signal[], sar[];
   ArraySetAsSeries(macd_main, true);
   ArraySetAsSeries(macd_signal, true);
   ArraySetAsSeries(sar, true);
   if(CopyBuffer(g_macd_handle, 0, 1, 2, macd_main) != 2
      || CopyBuffer(g_macd_handle, 1, 1, 2, macd_signal) != 2
      || CopyBuffer(g_sar_handle, 0, 1, 1, sar) != 1)
      return;
   if(!MathIsValidNumber(macd_main[0]) || !MathIsValidNumber(macd_main[1])
      || !MathIsValidNumber(macd_signal[0]) || !MathIsValidNumber(macd_signal[1])
      || !MathIsValidNumber(sar[0]) || sar[0] <= 0.0)
      return;

   const double pip = (_Digits == 3 || _Digits == 5) ? 10.0 * _Point : _Point;
   const double offset = InpSlOffsetPips * pip;
   const double buffer = InpEntryBufferPips * pip;
   const bool use_psar = InpUsePsar == 1;

   const bool macd_cross_up = macd_main[0] > macd_signal[0] && macd_main[1] <= macd_signal[1];
   const bool macd_cross_dn = macd_main[0] < macd_signal[0] && macd_main[1] >= macd_signal[1];
   const bool hist_up = macd_main[0] > macd_main[1];
   const bool hist_dn = macd_main[0] < macd_main[1];
   const bool psar_bull = sar[0] < bars[0].low;
   const bool psar_bear = sar[0] > bars[0].high;
   const bool psar_ok_long = !use_psar || psar_bull;
   const bool psar_ok_short = !use_psar || psar_bear;

   const bool buy_setup = macd_cross_up && hist_up && psar_ok_long;
   const bool sell_setup = macd_cross_dn && hist_dn && psar_ok_short;

   // Return signal: the opposite MACD cross against the open own position.
   const bool had_position = own_positions > 0;
   STradeStopSnapshot snapshot;
   bool side_known = false;
   if(had_position && own_positions == 1 && Trade_ReadOwnStopAt(g_ctx, 0, snapshot))
      side_known = true;
   const bool return_signal = side_known
                              && ((snapshot.side == POSITION_TYPE_BUY && macd_cross_dn)
                                  || (snapshot.side == POSITION_TYPE_SELL && macd_cross_up));

   bool exit_done = false;
   bool exit_blocked = false;
   if(return_signal)
     {
      if(Trade_CloseAllOwn(g_ctx) == own_positions)
        {
         int remaining_positions = 0;
         int remaining_pending = 0;
         if(Trade_ReadOwnBook(g_ctx, remaining_positions, remaining_pending)
            && remaining_positions == 0 && remaining_pending == 0)
           {
            exit_done = true;
            own_positions = remaining_positions;
            own_pending = remaining_pending;
           }
        }
      if(!exit_done)
         exit_blocked = true;
     }

   const bool flat_book = own_positions == 0 && own_pending == 0 && !exit_blocked;

   double level = 0.0;
   double stop = 0.0;
   double lot = 0.0;
   bool stop_ok = false;
   bool risk_ok = false;
   string signal = "none";
   if(flat_book && (buy_setup || sell_setup))
     {
      MqlTick quote;
      if(SymbolInfoTick(_Symbol, quote)
         && MathIsValidNumber(quote.ask) && MathIsValidNumber(quote.bid)
         && quote.ask > 0.0 && quote.bid > 0.0 && quote.ask >= quote.bid)
        {
         if(buy_setup)
           {
            level = NormalizeDouble(bars[0].high + buffer, _Digits);
            stop = NormalizeDouble(bars[0].low - offset, _Digits);
            if(stop > 0.0 && stop < level && stop < quote.bid)
              {
               stop_ok = true;
               lot = Risk_LotForCashRisk(g_ctx, InpRiskPerTrade, (MathMax(level, quote.ask) - stop) / _Point);
               if(lot > 0.0)
                 {
                  risk_ok = true;
                  signal = "long";
                  g_armed_dir = 1;
                 }
              }
           }
         else if(sell_setup)
           {
            level = NormalizeDouble(bars[0].low - buffer, _Digits);
            stop = NormalizeDouble(bars[0].high + offset, _Digits);
            if(level > 0.0 && stop > level && stop > quote.ask)
              {
               stop_ok = true;
               lot = Risk_LotForCashRisk(g_ctx, InpRiskPerTrade, (stop - MathMin(level, quote.bid)) / _Point);
               if(lot > 0.0)
                 {
                  risk_ok = true;
                  signal = "short";
                  g_armed_dir = -1;
                 }
              }
           }
         if(g_armed_dir != 0)
           {
            g_armed_level = level;
            g_armed_sl = stop;
           }
        }
     }

   Signal_Log(g_ctx, "SIGNAL_EVAL",
              StringFormat("bar_time=%s;shift=1;signal=%s;own_count=%d;max_positions=%d;lot=%.8f;exit=%d;macd_cross_up=%d;macd_cross_dn=%d;hist_up=%d;hist_dn=%d;psar_bull=%d;psar_bear=%d;use_psar=%d;buy_setup=%d;sell_setup=%d;flat_book=%d;stop_ok=%d;risk_ok=%d;had_position=%d;side_known=%d;return_signal=%d;exit_blocked=%d;macd_main=%.10f;macd_signal=%.10f;sar=%.10f;level=%.10f;stop=%.10f",
                           TimeToString(bars[0].time, TIME_DATE | TIME_SECONDS),
                           signal, own_positions, InpMaxPositions, lot, (int)exit_done,
                           (int)macd_cross_up, (int)macd_cross_dn, (int)hist_up, (int)hist_dn,
                           (int)psar_bull, (int)psar_bear, (int)use_psar, (int)buy_setup, (int)sell_setup,
                           (int)flat_book, (int)stop_ok, (int)risk_ok, (int)had_position, (int)side_known,
                           (int)return_signal, (int)exit_blocked,
                           macd_main[0], macd_signal[0], sar[0], level, stop));
  }
