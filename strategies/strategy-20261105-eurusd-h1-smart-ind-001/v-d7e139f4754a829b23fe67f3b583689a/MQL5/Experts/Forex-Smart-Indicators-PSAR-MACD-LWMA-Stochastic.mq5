#property strict

// RTB_DEPENDENCY psar_1 PERIOD_CURRENT g_sar_handle 0 1 200
// RTB_DEPENDENCY macd_1 PERIOD_CURRENT g_macd_handle 0 1 200
// RTB_DEPENDENCY macd_2 PERIOD_CURRENT g_macd_handle 0 2 200
// RTB_DEPENDENCY fast_ma_1 PERIOD_CURRENT g_fast_handle 0 1 200
// RTB_DEPENDENCY fast_ma_2 PERIOD_CURRENT g_fast_handle 0 2 200
// RTB_DEPENDENCY slow_ma_1 PERIOD_CURRENT g_slow_handle 0 1 200
// RTB_DEPENDENCY slow_ma_2 PERIOD_CURRENT g_slow_handle 0 2 200
// RTB_DEPENDENCY stoch_1 PERIOD_CURRENT g_stoch_handle 0 1 200
// RTB_DEPENDENCY stoch_2 PERIOD_CURRENT g_stoch_handle 0 2 200
// RTB_DEPENDENCY stoch_oldest PERIOD_CURRENT g_stoch_handle 0 21 200
#include "../Include/RTB/StrategyContext.mqh"
#include "../Include/RTB/PositionOwnership.mqh"
#include "../Include/RTB/RiskSizing.mqh"
#include "../Include/RTB/TradeManagement.mqh"
#include "../Include/RTB/SignalLogger.mqh"

input long InpMagicNumber = 2026110521;
input int InpMaxPositions = 1;
input double InpRiskPerTrade = 50.0;
input double InpFixedLot = 0.10;
input bool InpDiagnosticMode = false;
input double InpSarStep = 0.02;
input double InpSarMax = 0.2;
input int InpMacdFast = 8;
input int InpMacdSlow = 21;
input int InpMacdSignal = 1;
input int InpFastMa = 5;
input int InpSlowMa = 36;
input int InpStochK = 12;
input int InpStochD = 12;
input int InpStochSlowing = 5;
input double InpStochBuyLevel = 40.0;
input double InpStochSellLevel = 60.0;
input int InpStochLookback = 5;
input double InpTrailPips = 12.0;
input double InpMinSlPips = 10.0;

SStrategyContext g_ctx;
int g_sar_handle = INVALID_HANDLE;
int g_macd_handle = INVALID_HANDLE;
int g_fast_handle = INVALID_HANDLE;
int g_slow_handle = INVALID_HANDLE;
int g_stoch_handle = INVALID_HANDLE;

int OnInit()
  {
   if(!MathIsValidNumber(InpSarStep) || InpSarStep <= 0.0
      || !MathIsValidNumber(InpSarMax) || InpSarMax < InpSarStep
      || InpMacdFast < 1 || InpMacdSlow <= InpMacdFast || InpMacdSignal < 1
      || InpFastMa < 1 || InpSlowMa <= InpFastMa
      || InpStochK < 1 || InpStochD < 1 || InpStochSlowing < 1
      || InpStochLookback < 1 || InpStochLookback > 20
      || !MathIsValidNumber(InpStochBuyLevel) || InpStochBuyLevel <= 0.0 || InpStochBuyLevel >= 100.0
      || !MathIsValidNumber(InpStochSellLevel) || InpStochSellLevel <= 0.0 || InpStochSellLevel >= 100.0
      || !MathIsValidNumber(InpRiskPerTrade) || InpRiskPerTrade <= 0.0
      || !MathIsValidNumber(InpTrailPips) || InpTrailPips <= 0.0
      || !MathIsValidNumber(InpMinSlPips) || InpMinSlPips < 0.0)
      return INIT_PARAMETERS_INCORRECT;
   if(!Context_Init(g_ctx, InpMagicNumber, _Symbol, _Period,
                    InpMaxPositions, InpDiagnosticMode))
      return INIT_FAILED;

   g_sar_handle = iSAR(_Symbol, PERIOD_CURRENT, InpSarStep, InpSarMax);
   g_macd_handle = iMACD(_Symbol, PERIOD_CURRENT, InpMacdFast, InpMacdSlow, InpMacdSignal, PRICE_CLOSE);
   g_fast_handle = iMA(_Symbol, PERIOD_CURRENT, InpFastMa, 0, MODE_LWMA, PRICE_TYPICAL);
   g_slow_handle = iMA(_Symbol, PERIOD_CURRENT, InpSlowMa, 0, MODE_LWMA, PRICE_TYPICAL);
   g_stoch_handle = iStochastic(_Symbol, PERIOD_CURRENT, InpStochK, InpStochD, InpStochSlowing, MODE_LWMA, STO_LOWHIGH);
   if(g_sar_handle == INVALID_HANDLE || g_macd_handle == INVALID_HANDLE
      || g_fast_handle == INVALID_HANDLE || g_slow_handle == INVALID_HANDLE
      || g_stoch_handle == INVALID_HANDLE)
      return INIT_FAILED;
   return INIT_SUCCEEDED;
  }

void OnDeinit(const int reason)
  {
   if(g_sar_handle != INVALID_HANDLE)
      IndicatorRelease(g_sar_handle);
   if(g_macd_handle != INVALID_HANDLE)
      IndicatorRelease(g_macd_handle);
   if(g_fast_handle != INVALID_HANDLE)
      IndicatorRelease(g_fast_handle);
   if(g_slow_handle != INVALID_HANDLE)
      IndicatorRelease(g_slow_handle);
   if(g_stoch_handle != INVALID_HANDLE)
      IndicatorRelease(g_stoch_handle);
  }

void OnTick()
  {
   const double pip = (_Digits == 3 || _Digits == 5) ? 10.0 * _Point : _Point;

   if(!Context_IsNewBar(g_ctx))
     {
      // Intrabar trailing stop, armed once profit exceeds the trailing distance.
      int tick_positions = 0;
      int tick_pending = 0;
      if(!Trade_ReadOwnBook(g_ctx, tick_positions, tick_pending) || tick_positions != 1)
         return;
      STradeStopSnapshot trail;
      if(!Trade_ReadOwnStopAt(g_ctx, 0, trail))
         return;
      MqlTick now;
      double tick_size = 0.0;
      if(!SymbolInfoTick(_Symbol, now) || !MathIsValidNumber(now.ask) || !MathIsValidNumber(now.bid)
         || now.bid <= 0.0 || now.ask < now.bid
         || !SymbolInfoDouble(_Symbol, SYMBOL_TRADE_TICK_SIZE, tick_size) || tick_size <= 0.0)
         return;
      const double distance = InpTrailPips * pip;
      double target = 0.0;
      if(trail.side == POSITION_TYPE_BUY && now.bid - trail.opened > distance)
        {
         target = NormalizeDouble(MathFloor((now.bid - distance) / tick_size) * tick_size, _Digits);
         if(!(target > trail.sl + pip * 0.5))
            target = 0.0;
        }
      else if(trail.side == POSITION_TYPE_SELL && trail.opened - now.ask > distance)
        {
         target = NormalizeDouble(MathCeil((now.ask + distance) / tick_size) * tick_size, _Digits);
         if(!(trail.sl <= 0.0 || target < trail.sl - pip * 0.5))
            target = 0.0;
        }
      if(target > 0.0)
        {
         if(!Trade_TightenOwnStopByTicket(g_ctx, trail.ticket, target))
            return;
        }
      return;
     }

   int own_positions = 0;
   int own_pending = 0;
   if(!Trade_ReadOwnBook(g_ctx, own_positions, own_pending))
      return;

   // bars[0] is the closed bar [1].
   MqlRates bars[];
   ArraySetAsSeries(bars, true);
   if(CopyRates(_Symbol, _Period, 1, 1, bars) != 1)
      return;

   const int stoch_count = InpStochLookback + 1;
   double sar[], macd[], fast[], slow[], stoch[];
   ArraySetAsSeries(sar, true);
   ArraySetAsSeries(macd, true);
   ArraySetAsSeries(fast, true);
   ArraySetAsSeries(slow, true);
   ArraySetAsSeries(stoch, true);
   if(CopyBuffer(g_sar_handle, 0, 1, 1, sar) != 1
      || CopyBuffer(g_macd_handle, 0, 1, 2, macd) != 2
      || CopyBuffer(g_fast_handle, 0, 1, 2, fast) != 2
      || CopyBuffer(g_slow_handle, 0, 1, 2, slow) != 2
      || CopyBuffer(g_stoch_handle, 0, 1, stoch_count, stoch) != stoch_count)
      return;
   if(!MathIsValidNumber(sar[0]) || sar[0] <= 0.0)
      return;
   for(int i = 0; i < 2; i++)
      if(!MathIsValidNumber(macd[i]) || !MathIsValidNumber(fast[i]) || !MathIsValidNumber(slow[i]))
         return;
   for(int i = 0; i < stoch_count; i++)
      if(!MathIsValidNumber(stoch[i]))
         return;

   // First signal: Stochastic %K turned up below the buy level (down above the sell level)
   // on one of the last InpStochLookback closed bars.
   bool stoch_turn_up = false;
   bool stoch_turn_dn = false;
   for(int i = 0; i < InpStochLookback; i++)
     {
      if(stoch[i] > stoch[i + 1] && stoch[i + 1] < InpStochBuyLevel)
         stoch_turn_up = true;
      if(stoch[i] < stoch[i + 1] && stoch[i + 1] > InpStochSellLevel)
         stoch_turn_dn = true;
     }
   const bool ma_cross_up = fast[0] > slow[0] && fast[1] <= slow[1];
   const bool ma_cross_dn = fast[0] < slow[0] && fast[1] >= slow[1];
   const bool psar_bull = sar[0] < bars[0].low;
   const bool psar_bear = sar[0] > bars[0].high;
   const bool macd_up = macd[0] > macd[1];
   const bool macd_dn = macd[0] < macd[1];

   const bool buy_setup = ma_cross_up && stoch_turn_up && psar_bull && macd_up;
   const bool sell_setup = ma_cross_dn && stoch_turn_dn && psar_bear && macd_dn;

   // Reverse signal: the opposite setup closes the open own position.
   const bool had_position = own_positions > 0;
   STradeStopSnapshot snapshot;
   bool side_known = false;
   if(had_position && own_positions == 1 && Trade_ReadOwnStopAt(g_ctx, 0, snapshot))
      side_known = true;
   const bool reverse_signal = side_known
                               && ((snapshot.side == POSITION_TYPE_BUY && sell_setup)
                                   || (snapshot.side == POSITION_TYPE_SELL && buy_setup));

   bool exit_done = false;
   bool exit_blocked = false;
   if(reverse_signal)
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

   double lot = 0.0;
   double stop = 0.0;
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
            stop = NormalizeDouble(MathMin(sar[0], quote.ask - InpMinSlPips * pip), _Digits);
            if(stop > 0.0 && stop < quote.bid)
              {
               lot = Risk_LotForCashRisk(g_ctx, InpRiskPerTrade, (quote.ask - stop) / _Point);
               if(lot > 0.0)
                 {
                  risk_ok = true;
                  signal = "long";
                 }
              }
           }
         else if(sell_setup)
           {
            stop = NormalizeDouble(MathMax(sar[0], quote.bid + InpMinSlPips * pip), _Digits);
            if(stop > quote.ask)
              {
               lot = Risk_LotForCashRisk(g_ctx, InpRiskPerTrade, (stop - quote.bid) / _Point);
               if(lot > 0.0)
                 {
                  risk_ok = true;
                  signal = "short";
                 }
              }
           }
        }
     }

   Signal_Log(g_ctx, "SIGNAL_EVAL",
              StringFormat("bar_time=%s;shift=1;signal=%s;own_count=%d;max_positions=%d;lot=%.8f;exit=%d;ma_cross_up=%d;ma_cross_dn=%d;stoch_turn_up=%d;stoch_turn_dn=%d;psar_bull=%d;psar_bear=%d;macd_up=%d;macd_dn=%d;buy_setup=%d;sell_setup=%d;flat_book=%d;risk_ok=%d;had_position=%d;side_known=%d;reverse_signal=%d;exit_blocked=%d;stoch=%.6f;macd=%.10f;sar=%.10f;stop=%.10f",
                           TimeToString(bars[0].time, TIME_DATE | TIME_SECONDS),
                           signal, own_positions, InpMaxPositions, lot, (int)exit_done,
                           (int)ma_cross_up, (int)ma_cross_dn, (int)stoch_turn_up, (int)stoch_turn_dn,
                           (int)psar_bull, (int)psar_bear, (int)macd_up, (int)macd_dn,
                           (int)buy_setup, (int)sell_setup, (int)flat_book, (int)risk_ok,
                           (int)had_position, (int)side_known, (int)reverse_signal, (int)exit_blocked,
                           stoch[0], macd[0], sar[0], stop));

   if(signal == "long")
     {
      if(!Trade_OpenLong(g_ctx, lot, stop, 0.0))
         return;
     }
   else if(signal == "short")
     {
      if(!Trade_OpenShort(g_ctx, lot, stop, 0.0))
         return;
     }
  }
