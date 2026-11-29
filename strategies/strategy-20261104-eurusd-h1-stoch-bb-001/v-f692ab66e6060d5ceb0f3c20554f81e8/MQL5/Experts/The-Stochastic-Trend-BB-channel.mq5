#property strict

// RTB_DEPENDENCY bb_middle_closed PERIOD_CURRENT g_bands_handle 0 1 64
// RTB_DEPENDENCY bb_middle_lagged PERIOD_CURRENT g_bands_handle 0 11 64
// RTB_DEPENDENCY bb_upper_1 PERIOD_CURRENT g_bands_handle 1 1 64
// RTB_DEPENDENCY bb_upper_2 PERIOD_CURRENT g_bands_handle 1 2 64
// RTB_DEPENDENCY bb_upper_3 PERIOD_CURRENT g_bands_handle 1 3 64
// RTB_DEPENDENCY bb_lower_1 PERIOD_CURRENT g_bands_handle 2 1 64
// RTB_DEPENDENCY bb_lower_2 PERIOD_CURRENT g_bands_handle 2 2 64
// RTB_DEPENDENCY bb_lower_3 PERIOD_CURRENT g_bands_handle 2 3 64
// RTB_DEPENDENCY stoch_k_closed PERIOD_CURRENT g_stoch_handle 0 1 64
// RTB_DEPENDENCY stoch_k_prev PERIOD_CURRENT g_stoch_handle 0 2 64
// RTB_DEPENDENCY stoch_d_closed PERIOD_CURRENT g_stoch_handle 1 1 64
// RTB_DEPENDENCY stoch_d_prev PERIOD_CURRENT g_stoch_handle 1 2 64
#include "../Include/RTB/StrategyContext.mqh"
#include "../Include/RTB/PositionOwnership.mqh"
#include "../Include/RTB/RiskSizing.mqh"
#include "../Include/RTB/TradeManagement.mqh"
#include "../Include/RTB/SignalLogger.mqh"

input long InpMagicNumber = 2026110401;
input int InpMaxPositions = 1;
input double InpRiskPerTrade = 50.0;
input double InpFixedLot = 0.10;
input bool InpDiagnosticMode = false;
input int InpBandsPeriod = 20;
input double InpBandsDeviation = 2.0;
input int InpStochK = 5;
input int InpStochD = 3;
input int InpStochSlowing = 3;
input double InpZoneLevel = 20.0;
input double InpFlatMaxDriftRatio = 0.25;

SStrategyContext g_ctx;
int g_bands_handle = INVALID_HANDLE;
int g_stoch_handle = INVALID_HANDLE;
bool g_exit_requested = false;

int OnInit()
  {
   // The method is defined for M30 and higher chart timeframes only.
   if(PeriodSeconds(_Period) < 1800)
      return INIT_PARAMETERS_INCORRECT;
   if(InpBandsPeriod < 2 || InpStochK < 1 || InpStochD < 1 || InpStochSlowing < 1
      || !MathIsValidNumber(InpBandsDeviation) || InpBandsDeviation <= 0.0
      || !MathIsValidNumber(InpRiskPerTrade) || InpRiskPerTrade <= 0.0
      || !MathIsValidNumber(InpZoneLevel) || InpZoneLevel <= 0.0 || InpZoneLevel >= 50.0
      || !MathIsValidNumber(InpFlatMaxDriftRatio) || InpFlatMaxDriftRatio <= 0.0)
      return INIT_PARAMETERS_INCORRECT;
   if(!Context_Init(g_ctx, InpMagicNumber, _Symbol, _Period,
                    InpMaxPositions, InpDiagnosticMode))
      return INIT_FAILED;

   g_bands_handle = iBands(_Symbol, PERIOD_CURRENT, InpBandsPeriod, 0, InpBandsDeviation, PRICE_CLOSE);
   g_stoch_handle = iStochastic(_Symbol, PERIOD_CURRENT, InpStochK, InpStochD, InpStochSlowing,
                                MODE_SMA, STO_LOWHIGH);
   if(g_bands_handle == INVALID_HANDLE || g_stoch_handle == INVALID_HANDLE)
      return INIT_FAILED;
   return INIT_SUCCEEDED;
  }

void OnDeinit(const int reason)
  {
   if(g_bands_handle != INVALID_HANDLE)
      IndicatorRelease(g_bands_handle);
   if(g_stoch_handle != INVALID_HANDLE)
      IndicatorRelease(g_stoch_handle);
  }

void OnTick()
  {
   if(!Context_IsNewBar(g_ctx))
      return;

   int own_positions = 0;
   int own_pending = 0;
   if(!Trade_ReadOwnBook(g_ctx, own_positions, own_pending))
      return;

   // bars[0] is the closed crossing bar [1], bars[1] is [2], bars[2] is [3].
   MqlRates bars[];
   ArraySetAsSeries(bars, true);
   if(CopyRates(_Symbol, _Period, 1, 3, bars) != 3)
      return;

   double mid1[], mid11[], up1[], up2[], up3[], lo1[], lo2[], lo3[];
   double k1[], k2[], d1[], d2[];
   if(CopyBuffer(g_bands_handle, 0, 1, 1, mid1) != 1
      || CopyBuffer(g_bands_handle, 0, 11, 1, mid11) != 1
      || CopyBuffer(g_bands_handle, 1, 1, 1, up1) != 1
      || CopyBuffer(g_bands_handle, 1, 2, 1, up2) != 1
      || CopyBuffer(g_bands_handle, 1, 3, 1, up3) != 1
      || CopyBuffer(g_bands_handle, 2, 1, 1, lo1) != 1
      || CopyBuffer(g_bands_handle, 2, 2, 1, lo2) != 1
      || CopyBuffer(g_bands_handle, 2, 3, 1, lo3) != 1
      || CopyBuffer(g_stoch_handle, 0, 1, 1, k1) != 1
      || CopyBuffer(g_stoch_handle, 0, 2, 1, k2) != 1
      || CopyBuffer(g_stoch_handle, 1, 1, 1, d1) != 1
      || CopyBuffer(g_stoch_handle, 1, 2, 1, d2) != 1)
      return;
   if(!MathIsValidNumber(mid1[0]) || !MathIsValidNumber(mid11[0])
      || !MathIsValidNumber(up1[0]) || !MathIsValidNumber(up2[0]) || !MathIsValidNumber(up3[0])
      || !MathIsValidNumber(lo1[0]) || !MathIsValidNumber(lo2[0]) || !MathIsValidNumber(lo3[0])
      || !MathIsValidNumber(k1[0]) || !MathIsValidNumber(k2[0])
      || !MathIsValidNumber(d1[0]) || !MathIsValidNumber(d2[0])
      || lo1[0] <= 0.0 || up1[0] <= lo1[0])
      return;

   const double oversold = InpZoneLevel;
   const double overbought = 100.0 - InpZoneLevel;

   // Stochastic crossing on the closed bar, starting inside the extreme zone.
   const bool cross_up = k2[0] <= d2[0] && k1[0] > d1[0];
   const bool cross_down = k2[0] >= d2[0] && k1[0] < d1[0];
   const bool oversold_cross = k2[0] < oversold && d2[0] < oversold;
   const bool overbought_cross = k2[0] > overbought && d2[0] > overbought;

   // Price turning from the channel border within the last three closed bars.
   const bool lower_touch = bars[0].low <= lo1[0] || bars[1].low <= lo2[0] || bars[2].low <= lo3[0];
   const bool upper_touch = bars[0].high >= up1[0] || bars[1].high >= up2[0] || bars[2].high >= up3[0];
   const bool turn_up = bars[0].close > lo1[0] && bars[0].close > bars[1].close;
   const bool turn_down = bars[0].close < up1[0] && bars[0].close < bars[1].close;

   // Flat market: the middle band drifted little relative to the channel width.
   const double band_width = up1[0] - lo1[0];
   const double mid_drift_ratio = MathAbs(mid1[0] - mid11[0]) / band_width;
   const bool flat_market = mid_drift_ratio <= InpFlatMaxDriftRatio;

   const bool buy_setup = cross_up && oversold_cross && lower_touch && turn_up && flat_market;
   const bool sell_setup = cross_down && overbought_cross && upper_touch && turn_down && flat_market;

   const bool had_position = own_positions > 0;
   if(!had_position)
      g_exit_requested = false;

   int position_side = -1;
   bool side_known = false;
   if(had_position)
     {
      STradeStopSnapshot snapshot;
      if(own_positions == 1 && Trade_ReadOwnStopAt(g_ctx, 0, snapshot))
        {
         position_side = (int)snapshot.side;
         side_known = true;
        }
     }
   const bool reversal_against = side_known
                                 && ((position_side == POSITION_TYPE_BUY && sell_setup)
                                     || (position_side == POSITION_TYPE_SELL && buy_setup));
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
            own_positions = remaining_positions;
            own_pending = remaining_pending;
           }
        }
      if(!exit_done)
         exit_blocked = true;
     }

   // Entry (or the reversal leg) only on a confirmed flat book.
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
            stop = MathMin(bars[0].low, MathMin(bars[1].low, bars[2].low));
            if(MathIsValidNumber(stop) && stop > 0.0 && stop < quote.bid)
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
            stop = MathMax(bars[0].high, MathMax(bars[1].high, bars[2].high));
            if(MathIsValidNumber(stop) && stop > quote.ask)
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
              StringFormat("bar_time=%s;shift=1;signal=%s;own_count=%d;max_positions=%d;lot=%.8f;exit=%d;cross_up=%d;cross_down=%d;oversold_cross=%d;overbought_cross=%d;lower_touch=%d;upper_touch=%d;turn_up=%d;turn_down=%d;flat_market=%d;buy_setup=%d;sell_setup=%d;flat_book=%d;risk_ok=%d;had_position=%d;side_known=%d;reversal_against=%d;exit_pending=%d;exit_blocked=%d;stoch_k=%.6f;stoch_k_prev=%.6f;stoch_d=%.6f;stoch_d_prev=%.6f;bb_upper=%.10f;bb_lower=%.10f;mid_drift_ratio=%.6f",
                           TimeToString(bars[0].time, TIME_DATE | TIME_SECONDS),
                           signal, own_positions, InpMaxPositions, lot, (int)exit_done,
                           (int)cross_up, (int)cross_down, (int)oversold_cross, (int)overbought_cross,
                           (int)lower_touch, (int)upper_touch, (int)turn_up, (int)turn_down,
                           (int)flat_market, (int)buy_setup, (int)sell_setup,
                           (int)flat_book, (int)risk_ok, (int)had_position, (int)side_known,
                           (int)reversal_against, (int)exit_pending, (int)exit_blocked,
                           k1[0], k2[0], d1[0], d2[0], up1[0], lo1[0], mid_drift_ratio));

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
