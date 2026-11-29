#property strict

// RTB_DEPENDENCY bb_middle_1 PERIOD_CURRENT g_bands_handle 0 1 200
// RTB_DEPENDENCY bb_middle_2 PERIOD_CURRENT g_bands_handle 0 2 200
// RTB_DEPENDENCY bb_middle_3 PERIOD_CURRENT g_bands_handle 0 3 200
// RTB_DEPENDENCY bb_upper_1 PERIOD_CURRENT g_bands_handle 1 1 200
// RTB_DEPENDENCY bb_upper_2 PERIOD_CURRENT g_bands_handle 1 2 200
// RTB_DEPENDENCY bb_upper_3 PERIOD_CURRENT g_bands_handle 1 3 200
// RTB_DEPENDENCY bb_upper_oldest PERIOD_CURRENT g_bands_handle 1 50 200
// RTB_DEPENDENCY bb_lower_1 PERIOD_CURRENT g_bands_handle 2 1 200
// RTB_DEPENDENCY bb_lower_2 PERIOD_CURRENT g_bands_handle 2 2 200
// RTB_DEPENDENCY bb_lower_3 PERIOD_CURRENT g_bands_handle 2 3 200
// RTB_DEPENDENCY bb_lower_oldest PERIOD_CURRENT g_bands_handle 2 50 200
// RTB_DEPENDENCY rsi_closed PERIOD_CURRENT g_rsi_handle 0 1 200
// RTB_DEPENDENCY rsi_previous PERIOD_CURRENT g_rsi_handle 0 2 200
// RTB_DEPENDENCY adx_closed PERIOD_CURRENT g_adx_handle 0 1 200
#include "../Include/RTB/StrategyContext.mqh"
#include "../Include/RTB/PositionOwnership.mqh"
#include "../Include/RTB/RiskSizing.mqh"
#include "../Include/RTB/TradeManagement.mqh"
#include "../Include/RTB/SignalLogger.mqh"

input long InpMagicNumber = 2026110402;
input int InpMaxPositions = 1;
input double InpRiskPerTrade = 50.0;
input double InpFixedLot = 0.10;
input bool InpDiagnosticMode = false;
input int InpBandsPeriod = 20;
input double InpBandsDeviation = 2.0;
input int InpRsiPeriod = 7;
input double InpRsiZone = 30.0;
input int InpAdxPeriod = 14;
input double InpAdxMax = 32.0;
input double InpFlatWidthRatio = 0.6;
input double InpSpecWidthRatio = 2.0;
input double InpTrailR = 1.0;



SStrategyContext g_ctx;
int g_bands_handle = INVALID_HANDLE;
int g_rsi_handle = INVALID_HANDLE;
int g_adx_handle = INVALID_HANDLE;
bool g_exit_requested = false;
double g_entry_risk = 0.0;

int OnInit()
  {
   // The method is defined for M30 and higher chart timeframes only.
   if(PeriodSeconds(_Period) < 1800)
      return INIT_PARAMETERS_INCORRECT;
   if(InpBandsPeriod < 2 || InpRsiPeriod < 2 || InpAdxPeriod < 2
      || !MathIsValidNumber(InpBandsDeviation) || InpBandsDeviation <= 0.0
      || !MathIsValidNumber(InpRiskPerTrade) || InpRiskPerTrade <= 0.0
      || !MathIsValidNumber(InpRsiZone) || InpRsiZone <= 0.0 || InpRsiZone >= 50.0
      || !MathIsValidNumber(InpAdxMax) || InpAdxMax <= 0.0
      || !MathIsValidNumber(InpFlatWidthRatio) || InpFlatWidthRatio <= 0.0
      || !MathIsValidNumber(InpSpecWidthRatio) || InpSpecWidthRatio <= InpFlatWidthRatio
      || !MathIsValidNumber(InpTrailR) || InpTrailR <= 0.0)
      return INIT_PARAMETERS_INCORRECT;
   if(!Context_Init(g_ctx, InpMagicNumber, _Symbol, _Period,
                    InpMaxPositions, InpDiagnosticMode))
      return INIT_FAILED;

   g_bands_handle = iBands(_Symbol, PERIOD_CURRENT, InpBandsPeriod, 0, InpBandsDeviation, PRICE_CLOSE);
   g_rsi_handle = iRSI(_Symbol, PERIOD_CURRENT, InpRsiPeriod, PRICE_CLOSE);
   g_adx_handle = iADX(_Symbol, PERIOD_CURRENT, InpAdxPeriod);
   if(g_bands_handle == INVALID_HANDLE || g_rsi_handle == INVALID_HANDLE
      || g_adx_handle == INVALID_HANDLE)
      return INIT_FAILED;
   return INIT_SUCCEEDED;
  }

void OnDeinit(const int reason)
  {
   if(g_bands_handle != INVALID_HANDLE)
      IndicatorRelease(g_bands_handle);
   if(g_rsi_handle != INVALID_HANDLE)
      IndicatorRelease(g_rsi_handle);
   if(g_adx_handle != INVALID_HANDLE)
      IndicatorRelease(g_adx_handle);
  }

void OnTick()
  {
   if(!Context_IsNewBar(g_ctx))
      return;

   int own_positions = 0;
   int own_pending = 0;
   if(!Trade_ReadOwnBook(g_ctx, own_positions, own_pending))
      return;

   // bars[0] is the closed bar [1], bars[1] is [2], bars[2] is [3].
   MqlRates bars[];
   ArraySetAsSeries(bars, true);
   if(CopyRates(_Symbol, _Period, 1, 3, bars) != 3)
      return;

   double mid[], up[], lo[], rsi[], adx[];
   ArraySetAsSeries(mid, true);
   ArraySetAsSeries(up, true);
   ArraySetAsSeries(lo, true);
   ArraySetAsSeries(rsi, true);
   ArraySetAsSeries(adx, true);
   if(CopyBuffer(g_bands_handle, 0, 1, 3, mid) != 3
      || CopyBuffer(g_bands_handle, 1, 1, 50, up) != 50
      || CopyBuffer(g_bands_handle, 2, 1, 50, lo) != 50
      || CopyBuffer(g_rsi_handle, 0, 1, 2, rsi) != 2
      || CopyBuffer(g_adx_handle, 0, 1, 1, adx) != 1)
      return;

   double width_sum = 0.0;
   for(int i = 0; i < 50; i++)
     {
      if(!MathIsValidNumber(up[i]) || !MathIsValidNumber(lo[i]) || up[i] <= lo[i])
         return;
      width_sum += up[i] - lo[i];
     }
   for(int i = 0; i < 3; i++)
      if(!MathIsValidNumber(mid[i]))
         return;
   if(!MathIsValidNumber(rsi[0]) || !MathIsValidNumber(rsi[1]) || !MathIsValidNumber(adx[0]))
      return;

   // Channel regime: no trading while the bands are squeezed (flat) or exploding (speculation).
   const double width_ratio = (up[0] - lo[0]) / (width_sum / 50.0);
   const bool flat_regime = width_ratio < InpFlatWidthRatio;
   const bool spec_regime = width_ratio > InpSpecWidthRatio;
   const bool regime_ok = !flat_regime && !spec_regime;

   // Price in the zone of the lower (or middle) border within the last three closed bars.
   const bool lower_zone = bars[0].low <= mid[0] || bars[1].low <= mid[1] || bars[2].low <= mid[2];
   const bool upper_zone = bars[0].high >= mid[0] || bars[1].high >= mid[1] || bars[2].high >= mid[2];
   const bool turn_up = bars[0].close > bars[1].close && bars[0].close > bars[0].open;
   const bool turn_down = bars[0].close < bars[1].close && bars[0].close < bars[0].open;
   const bool rsi_oversold = rsi[0] < InpRsiZone || rsi[1] < InpRsiZone;
   const bool rsi_overbought = rsi[0] > 100.0 - InpRsiZone || rsi[1] > 100.0 - InpRsiZone;
   const bool adx_ok = adx[0] <= InpAdxMax;

   const bool buy_setup = lower_zone && turn_up && rsi_oversold && adx_ok && regime_ok;
   const bool sell_setup = upper_zone && turn_down && rsi_overbought && adx_ok && regime_ok;

   const bool had_position = own_positions > 0;
   if(!had_position)
     {
      g_exit_requested = false;
      g_entry_risk = 0.0;
     }

   STradeStopSnapshot snapshot;
   bool side_known = false;
   if(had_position && own_positions == 1 && Trade_ReadOwnStopAt(g_ctx, 0, snapshot))
      side_known = true;
   const bool reversal_against = side_known
                                 && ((snapshot.side == POSITION_TYPE_BUY && sell_setup)
                                     || (snapshot.side == POSITION_TYPE_SELL && buy_setup));
   if(reversal_against)
      g_exit_requested = true;

   bool exit_done = false;
   bool exit_blocked = false;
   const bool exit_pending = g_exit_requested;
   if(g_exit_requested)
     {
      if(Trade_CloseAllOwn(g_ctx) == own_positions)
        {
         int remaining_positions = 0;
         int remaining_pending = 0;
         if(Trade_ReadOwnBook(g_ctx, remaining_positions, remaining_pending)
            && remaining_positions == 0 && remaining_pending == 0)
           {
            exit_done = true;
            g_exit_requested = false;
            g_entry_risk = 0.0;
            own_positions = remaining_positions;
            own_pending = remaining_pending;
           }
        }
      if(!exit_done)
         exit_blocked = true;
     }

   // Trailing on the surviving position: break-even at +1R, then trail 1R behind the close.
   bool trail_moved = false;
   bool trail_refused = false;
   if(side_known && !exit_pending && own_positions == 1)
     {
      if(g_entry_risk <= 0.0 && snapshot.sl > 0.0)
         g_entry_risk = MathAbs(snapshot.opened - snapshot.sl);
      double tick_size = 0.0;
      if(g_entry_risk > 0.0 && SymbolInfoDouble(_Symbol, SYMBOL_TRADE_TICK_SIZE, tick_size)
         && tick_size > 0.0)
        {
         const double distance = InpTrailR * g_entry_risk;
         double target = 0.0;
         if(snapshot.side == POSITION_TYPE_BUY && bars[0].close - snapshot.opened >= distance)
           {
            target = MathMax(snapshot.opened, bars[0].close - distance);
            target = NormalizeDouble(MathFloor(target / tick_size) * tick_size, _Digits);
            if(!(target > snapshot.sl + tick_size * 0.5))
               target = 0.0;
           }
         else if(snapshot.side == POSITION_TYPE_SELL && snapshot.opened - bars[0].close >= distance)
           {
            target = MathMin(snapshot.opened, bars[0].close + distance);
            target = NormalizeDouble(MathCeil(target / tick_size) * tick_size, _Digits);
            if(!(snapshot.sl <= 0.0 || target < snapshot.sl - tick_size * 0.5))
               target = 0.0;
           }
         if(target > 0.0)
           {
            if(Trade_TightenOwnStopByTicket(g_ctx, snapshot.ticket, target))
               trail_moved = true;
            else
               trail_refused = true;
           }
        }
     }

   // Entry (or the reversal leg) only on a confirmed flat book.
   const bool flat_book = own_positions == 0 && own_pending == 0 && !exit_blocked;

   double lot = 0.0;
   double stop = 0.0;
   double risk_distance = 0.0;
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
            stop = MathMin(bars[0].low, MathMin(bars[1].low, bars[2].low));
            if(MathIsValidNumber(stop) && stop > 0.0 && stop < quote.bid)
              {
               risk_distance = quote.ask - stop;
               lot = Risk_LotForCashRisk(g_ctx, InpRiskPerTrade, risk_distance / _Point);
               if(lot > 0.0)
                 {
                  risk_ok = true;
                  signal = "long";
                 }
              }
           }
         else if(sell_setup)
           {
            stop = MathMax(bars[0].high, MathMax(bars[1].high, bars[2].high));
            if(MathIsValidNumber(stop) && stop > quote.ask)
              {
               risk_distance = stop - quote.bid;
               lot = Risk_LotForCashRisk(g_ctx, InpRiskPerTrade, risk_distance / _Point);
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
              StringFormat("bar_time=%s;shift=1;signal=%s;own_count=%d;max_positions=%d;lot=%.8f;exit=%d;lower_zone=%d;upper_zone=%d;turn_up=%d;turn_down=%d;rsi_oversold=%d;rsi_overbought=%d;adx_ok=%d;regime_ok=%d;flat_regime=%d;spec_regime=%d;buy_setup=%d;sell_setup=%d;flat_book=%d;risk_ok=%d;had_position=%d;side_known=%d;reversal_against=%d;exit_pending=%d;exit_blocked=%d;trail_moved=%d;trail_refused=%d;rsi=%.6f;rsi_prev=%.6f;adx=%.6f;width_ratio=%.6f;bb_middle=%.10f",
                           TimeToString(bars[0].time, TIME_DATE | TIME_SECONDS),
                           signal, own_positions, InpMaxPositions, lot, (int)exit_done,
                           (int)lower_zone, (int)upper_zone, (int)turn_up, (int)turn_down,
                           (int)rsi_oversold, (int)rsi_overbought, (int)adx_ok, (int)regime_ok,
                           (int)flat_regime, (int)spec_regime, (int)buy_setup, (int)sell_setup,
                           (int)flat_book, (int)risk_ok, (int)had_position, (int)side_known,
                           (int)reversal_against, (int)exit_pending, (int)exit_blocked,
                           (int)trail_moved, (int)trail_refused,
                           rsi[0], rsi[1], adx[0], width_ratio, mid[0]));

   if(signal == "long")
     {
      if(!Trade_OpenLong(g_ctx, lot, stop, 0.0))
         return;
      g_entry_risk = risk_distance;
     }
   else if(signal == "short")
     {
      if(!Trade_OpenShort(g_ctx, lot, stop, 0.0))
         return;
      g_entry_risk = risk_distance;
     }
  }
