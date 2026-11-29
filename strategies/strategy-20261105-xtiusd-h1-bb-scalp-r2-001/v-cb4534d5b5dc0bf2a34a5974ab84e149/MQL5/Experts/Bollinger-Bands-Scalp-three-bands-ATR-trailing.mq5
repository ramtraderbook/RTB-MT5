#property strict

// RTB_DEPENDENCY yellow_upper_1 PERIOD_CURRENT g_yellow_handle 1 1 200
// RTB_DEPENDENCY yellow_upper_2 PERIOD_CURRENT g_yellow_handle 1 2 200
// RTB_DEPENDENCY yellow_upper_oldest PERIOD_CURRENT g_yellow_handle 1 100 200
// RTB_DEPENDENCY yellow_lower_1 PERIOD_CURRENT g_yellow_handle 2 1 200
// RTB_DEPENDENCY yellow_lower_2 PERIOD_CURRENT g_yellow_handle 2 2 200
// RTB_DEPENDENCY yellow_lower_oldest PERIOD_CURRENT g_yellow_handle 2 100 200
// RTB_DEPENDENCY blue_upper_1 PERIOD_CURRENT g_blue_handle 1 1 200
// RTB_DEPENDENCY blue_upper_2 PERIOD_CURRENT g_blue_handle 1 2 200
// RTB_DEPENDENCY blue_lower_1 PERIOD_CURRENT g_blue_handle 2 1 200
// RTB_DEPENDENCY blue_lower_2 PERIOD_CURRENT g_blue_handle 2 2 200
// RTB_DEPENDENCY red_upper_1 PERIOD_CURRENT g_red_handle 1 1 200
// RTB_DEPENDENCY red_lower_1 PERIOD_CURRENT g_red_handle 2 1 200
// RTB_DEPENDENCY rsi_1 PERIOD_CURRENT g_rsi_handle 0 1 200
// RTB_DEPENDENCY rsi_2 PERIOD_CURRENT g_rsi_handle 0 2 200
// RTB_DEPENDENCY rsi_3 PERIOD_CURRENT g_rsi_handle 0 3 200
// RTB_DEPENDENCY stoch_1 PERIOD_CURRENT g_stoch_handle 0 1 200
// RTB_DEPENDENCY stoch_2 PERIOD_CURRENT g_stoch_handle 0 2 200
// RTB_DEPENDENCY stoch_3 PERIOD_CURRENT g_stoch_handle 0 3 200
// RTB_DEPENDENCY atr_1 PERIOD_CURRENT g_atr_handle 0 1 200
#include "../Include/RTB/StrategyContext.mqh"
#include "../Include/RTB/PositionOwnership.mqh"
#include "../Include/RTB/RiskSizing.mqh"
#include "../Include/RTB/TradeManagement.mqh"
#include "../Include/RTB/SignalLogger.mqh"

input long InpMagicNumber = 2026110512;
input int InpMaxPositions = 1;
input double InpRiskPerTrade = 50.0;
input double InpFixedLot = 0.10;
input bool InpDiagnosticMode = false;
input int InpBandsPeriod = 50;
input double InpYellowDev = 2.0;
input double InpBlueDev = 3.0;
input double InpRedDev = 4.0;
input int InpRsiPeriod = 8;
input double InpRsiZone = 30.0;
input int InpStochK = 14;
input int InpStochD = 3;
input int InpStochSlowing = 3;
input double InpStochZone = 20.0;
input double InpWidthMult = 1.0;
input int InpAtrPeriod = 14;
input double InpTrailAtrMult = 1.0;
input double InpMinSlPips = 5.0;

SStrategyContext g_ctx;
int g_yellow_handle = INVALID_HANDLE;
int g_blue_handle = INVALID_HANDLE;
int g_red_handle = INVALID_HANDLE;
int g_rsi_handle = INVALID_HANDLE;
int g_stoch_handle = INVALID_HANDLE;
int g_atr_handle = INVALID_HANDLE;

// First exit signal seen for the open own position; arms the trailing stop.
bool g_exit1_seen = false;
// Trailing distance in price units: TrailAtrMult x ATR of the last closed bar.
double g_trail_distance = 0.0;

int OnInit()
  {
   if(InpBandsPeriod < 2 || InpRsiPeriod < 2 || InpAtrPeriod < 1 || InpStochK < 1 || InpStochD < 1 || InpStochSlowing < 1
      || !MathIsValidNumber(InpYellowDev) || InpYellowDev <= 0.0
      || !MathIsValidNumber(InpBlueDev) || InpBlueDev <= InpYellowDev
      || !MathIsValidNumber(InpRedDev) || InpRedDev <= InpBlueDev
      || !MathIsValidNumber(InpRiskPerTrade) || InpRiskPerTrade <= 0.0
      || !MathIsValidNumber(InpRsiZone) || InpRsiZone <= 0.0 || InpRsiZone >= 50.0
      || !MathIsValidNumber(InpStochZone) || InpStochZone <= 0.0 || InpStochZone >= 50.0
      || !MathIsValidNumber(InpWidthMult) || InpWidthMult < 0.0
      || !MathIsValidNumber(InpTrailAtrMult) || InpTrailAtrMult <= 0.0
      || !MathIsValidNumber(InpMinSlPips) || InpMinSlPips < 0.0)
      return INIT_PARAMETERS_INCORRECT;
   if(!Context_Init(g_ctx, InpMagicNumber, _Symbol, _Period,
                    InpMaxPositions, InpDiagnosticMode))
      return INIT_FAILED;

   g_yellow_handle = iBands(_Symbol, PERIOD_CURRENT, InpBandsPeriod, 0, InpYellowDev, PRICE_CLOSE);
   g_blue_handle = iBands(_Symbol, PERIOD_CURRENT, InpBandsPeriod, 0, InpBlueDev, PRICE_CLOSE);
   g_red_handle = iBands(_Symbol, PERIOD_CURRENT, InpBandsPeriod, 0, InpRedDev, PRICE_CLOSE);
   g_rsi_handle = iRSI(_Symbol, PERIOD_CURRENT, InpRsiPeriod, PRICE_CLOSE);
   g_stoch_handle = iStochastic(_Symbol, PERIOD_CURRENT, InpStochK, InpStochD, InpStochSlowing, MODE_SMA, STO_LOWHIGH);
   g_atr_handle = iATR(_Symbol, PERIOD_CURRENT, InpAtrPeriod);
   if(g_yellow_handle == INVALID_HANDLE || g_blue_handle == INVALID_HANDLE
      || g_red_handle == INVALID_HANDLE || g_rsi_handle == INVALID_HANDLE
      || g_stoch_handle == INVALID_HANDLE || g_atr_handle == INVALID_HANDLE)
      return INIT_FAILED;
   return INIT_SUCCEEDED;
  }

void OnDeinit(const int reason)
  {
   if(g_yellow_handle != INVALID_HANDLE)
      IndicatorRelease(g_yellow_handle);
   if(g_blue_handle != INVALID_HANDLE)
      IndicatorRelease(g_blue_handle);
   if(g_red_handle != INVALID_HANDLE)
      IndicatorRelease(g_red_handle);
   if(g_rsi_handle != INVALID_HANDLE)
      IndicatorRelease(g_rsi_handle);
   if(g_stoch_handle != INVALID_HANDLE)
      IndicatorRelease(g_stoch_handle);
   if(g_atr_handle != INVALID_HANDLE)
      IndicatorRelease(g_atr_handle);
  }

void OnTick()
  {
   const double pip = (_Digits == 3 || _Digits == 5) ? 10.0 * _Point : _Point;

   if(!Context_IsNewBar(g_ctx))
     {
      // Intrabar trailing stop, armed by the first exit signal.
      if(!g_exit1_seen || g_trail_distance <= 0.0)
         return;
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
      double target = 0.0;
      if(trail.side == POSITION_TYPE_BUY)
        {
         target = NormalizeDouble(MathFloor((now.bid - g_trail_distance) / tick_size) * tick_size, _Digits);
         if(!(target > trail.sl + pip * 0.5))
            target = 0.0;
        }
      else if(trail.side == POSITION_TYPE_SELL)
        {
         target = NormalizeDouble(MathCeil((now.ask + g_trail_distance) / tick_size) * tick_size, _Digits);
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

   // bars[0] is the closed bar [1], bars[1] is [2], bars[2] is [3].
   MqlRates bars[];
   ArraySetAsSeries(bars, true);
   if(CopyRates(_Symbol, _Period, 1, 3, bars) != 3)
      return;

   double y_up[], y_lo[], b_up[], b_lo[], r_up[], r_lo[], rsi[], stoch[], atr[];
   ArraySetAsSeries(y_up, true);
   ArraySetAsSeries(y_lo, true);
   ArraySetAsSeries(b_up, true);
   ArraySetAsSeries(b_lo, true);
   ArraySetAsSeries(r_up, true);
   ArraySetAsSeries(r_lo, true);
   ArraySetAsSeries(rsi, true);
   ArraySetAsSeries(stoch, true);
   ArraySetAsSeries(atr, true);
   if(CopyBuffer(g_yellow_handle, 1, 1, 100, y_up) != 100
      || CopyBuffer(g_yellow_handle, 2, 1, 100, y_lo) != 100
      || CopyBuffer(g_blue_handle, 1, 1, 2, b_up) != 2
      || CopyBuffer(g_blue_handle, 2, 1, 2, b_lo) != 2
      || CopyBuffer(g_red_handle, 1, 1, 1, r_up) != 1
      || CopyBuffer(g_red_handle, 2, 1, 1, r_lo) != 1
      || CopyBuffer(g_rsi_handle, 0, 1, 3, rsi) != 3
      || CopyBuffer(g_stoch_handle, 0, 1, 3, stoch) != 3
      || CopyBuffer(g_atr_handle, 0, 1, 1, atr) != 1)
      return;

   double width_sum = 0.0;
   for(int i = 0; i < 100; i++)
     {
      if(!MathIsValidNumber(y_up[i]) || !MathIsValidNumber(y_lo[i]) || y_up[i] <= y_lo[i])
         return;
      width_sum += y_up[i] - y_lo[i];
     }
   for(int i = 0; i < 2; i++)
      if(!MathIsValidNumber(b_up[i]) || !MathIsValidNumber(b_lo[i]))
         return;
   for(int i = 0; i < 3; i++)
      if(!MathIsValidNumber(rsi[i]) || !MathIsValidNumber(stoch[i]))
         return;
   if(!MathIsValidNumber(r_up[0]) || !MathIsValidNumber(r_lo[0]) || !MathIsValidNumber(atr[0]) || atr[0] <= 0.0)
      return;
   g_trail_distance = InpTrailAtrMult * atr[0];

   // Large bandwidth: yellow band width at least WidthMult times its 100-bar average.
   const double width_ratio = (y_up[0] - y_lo[0]) / (width_sum / 100.0);
   const bool width_ok = width_ratio >= InpWidthMult;

   const bool blue_break_up = bars[1].close <= b_lo[1] && bars[0].close > b_lo[0];
   const bool blue_break_dn = bars[1].close >= b_up[1] && bars[0].close < b_up[0];
   const double rsi_min = MathMin(rsi[0], MathMin(rsi[1], rsi[2]));
   const double rsi_max = MathMax(rsi[0], MathMax(rsi[1], rsi[2]));
   const double stoch_min = MathMin(stoch[0], MathMin(stoch[1], stoch[2]));
   const double stoch_max = MathMax(stoch[0], MathMax(stoch[1], stoch[2]));
   const bool rsi_turn_up = rsi_min < InpRsiZone && rsi[0] > rsi[1];
   const bool rsi_turn_dn = rsi_max > 100.0 - InpRsiZone && rsi[0] < rsi[1];
   const bool stoch_turn_up = stoch_min < InpStochZone && stoch[0] > stoch[1];
   const bool stoch_turn_dn = stoch_max > 100.0 - InpStochZone && stoch[0] < stoch[1];

   const bool buy_setup = blue_break_up && rsi_turn_up && stoch_turn_up && width_ok;
   const bool sell_setup = blue_break_dn && rsi_turn_dn && stoch_turn_dn && width_ok;

   const bool had_position = own_positions > 0;
   if(!had_position)
      g_exit1_seen = false;

   STradeStopSnapshot snapshot;
   bool side_known = false;
   if(had_position && own_positions == 1 && Trade_ReadOwnStopAt(g_ctx, 0, snapshot))
      side_known = true;

   // Exit 1: close beyond the opposite blue band arms the trailing stop.
   bool exit1_now = false;
   if(side_known)
     {
      if(snapshot.side == POSITION_TYPE_BUY && bars[0].close > b_up[0])
         exit1_now = true;
      else if(snapshot.side == POSITION_TYPE_SELL && bars[0].close < b_lo[0])
         exit1_now = true;
     }
   if(exit1_now)
      g_exit1_seen = true;

   // Exit 2: after exit 1, close crosses back through the yellow band.
   const bool yellow_back_dn = bars[1].close >= y_up[1] && bars[0].close < y_up[0];
   const bool yellow_back_up = bars[1].close <= y_lo[1] && bars[0].close > y_lo[0];
   const bool exit2_signal = side_known && g_exit1_seen
                             && ((snapshot.side == POSITION_TYPE_BUY && yellow_back_dn)
                                 || (snapshot.side == POSITION_TYPE_SELL && yellow_back_up));

   bool exit_done = false;
   bool exit_blocked = false;
   if(exit2_signal)
     {
      if(Trade_CloseAllOwn(g_ctx) == own_positions)
        {
         int remaining_positions = 0;
         int remaining_pending = 0;
         if(Trade_ReadOwnBook(g_ctx, remaining_positions, remaining_pending)
            && remaining_positions == 0 && remaining_pending == 0)
           {
            exit_done = true;
            g_exit1_seen = false;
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
            stop = NormalizeDouble(MathMin(r_lo[0], quote.ask - InpMinSlPips * pip), _Digits);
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
            stop = NormalizeDouble(MathMax(r_up[0], quote.bid + InpMinSlPips * pip), _Digits);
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
              StringFormat("bar_time=%s;shift=1;signal=%s;own_count=%d;max_positions=%d;lot=%.8f;exit=%d;blue_break_up=%d;blue_break_dn=%d;rsi_turn_up=%d;rsi_turn_dn=%d;stoch_turn_up=%d;stoch_turn_dn=%d;width_ok=%d;buy_setup=%d;sell_setup=%d;flat_book=%d;risk_ok=%d;had_position=%d;side_known=%d;exit1_now=%d;exit1_seen=%d;exit2_signal=%d;exit_blocked=%d;rsi=%.6f;stoch=%.6f;width_ratio=%.6f;atr=%.10f;stop=%.10f",
                           TimeToString(bars[0].time, TIME_DATE | TIME_SECONDS),
                           signal, own_positions, InpMaxPositions, lot, (int)exit_done,
                           (int)blue_break_up, (int)blue_break_dn, (int)rsi_turn_up, (int)rsi_turn_dn,
                           (int)stoch_turn_up, (int)stoch_turn_dn, (int)width_ok,
                           (int)buy_setup, (int)sell_setup, (int)flat_book, (int)risk_ok,
                           (int)had_position, (int)side_known, (int)exit1_now, (int)g_exit1_seen,
                           (int)exit2_signal, (int)exit_blocked,
                           rsi[0], stoch[0], width_ratio, atr[0], stop));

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
