#property strict
#include "../Include/RTB/StrategyContext.mqh"
#include "../Include/RTB/PositionOwnership.mqh"
#include "../Include/RTB/RiskSizing.mqh"
#include "../Include/RTB/TradeManagement.mqh"
#include "../Include/RTB/SignalLogger.mqh"

// RTB_RSI_MEAN_REVERSION — Portable closed-bar RSI mean reversion with EMA trend filter, EMA close exit, and swing/capped fixed SL.
// RTB_DEPENDENCY rsi PERIOD_CURRENT g_rsi 0 1 30
// RTB_DEPENDENCY rsi_prev PERIOD_CURRENT g_rsi 0 2 30
// RTB_DEPENDENCY trend_ema PERIOD_CURRENT g_trend_ema 0 1 110
// RTB_DEPENDENCY exit_ema PERIOD_CURRENT g_exit_ema 0 1 40

input long   InpMagicNumber    = 2026121301;
input int    InpMaxPositions   = 1;
input double InpRiskPerTrade   = 50.0;
input double InpFixedLot       = 0.0;
input bool   InpDiagnosticMode = false;
input int    InpRsiPeriod      = 14;
input double InpRsiOversold    = 30.0;
input double InpRsiOverbought  = 70.0;
input int    InpTrendEmaPeriod = 100;
input int    InpExitEmaPeriod  = 21;
input int    InpSwingPeriod    = 10;
input double InpMaxStopPips    = 40.0;

SStrategyContext g_ctx;
int g_rsi = INVALID_HANDLE;
int g_trend_ema = INVALID_HANDLE;
int g_exit_ema = INVALID_HANDLE;
datetime g_bar = 0;
bool g_fault = false;

bool ValidValue(const double value)
  {
   return MathIsValidNumber(value) && value != EMPTY_VALUE;
  }

void LogEvaluation(const datetime bar_time, const int own_count, const int side, const double lot,
                   const bool exit_flag, const bool buy_cross, const bool sell_cross,
                   const bool above_trend, const bool below_trend, const bool buy_sig,
                   const bool sell_sig, const bool ema_exit_close, const bool flat_flag,
                   const bool entry_ready)
  {
   if(!InpDiagnosticMode)
      return;
   if(!buy_cross && !sell_cross && !exit_flag && side == 0 && !ema_exit_close)
      return;
   const string signal_str = side == 1 ? "long" : (side == -1 ? "short" : "none");
   Signal_Log(
      g_ctx,
      "SIGNAL_EVAL",
      StringFormat(
         "bar_time=%s;shift=1;signal=%s;exit=%d;own_count=%d;max_positions=%d;lot=%.8f;buy_cross=%d;sell_cross=%d;above_trend=%d;below_trend=%d;buy_signal=%d;sell_signal=%d;ema_exit_close=%d;flat=%d;entry_ready=%d",
         TimeToString(bar_time, TIME_DATE | TIME_SECONDS),
         signal_str,
         (int)exit_flag,
         own_count,
         InpMaxPositions,
         lot,
         (int)buy_cross,
         (int)sell_cross,
         (int)above_trend,
         (int)below_trend,
         (int)buy_sig,
         (int)sell_sig,
         (int)ema_exit_close,
         (int)flat_flag,
         (int)entry_ready
      )
   );
  }

int OnInit()
  {
   if(InpMaxPositions != 1 || InpFixedLot != 0.0
      || !ValidValue(InpRiskPerTrade) || InpRiskPerTrade <= 0.0
      || InpRsiPeriod < 2 || InpTrendEmaPeriod < 2 || InpExitEmaPeriod < 2 || InpSwingPeriod < 1
      || !ValidValue(InpRsiOversold) || !ValidValue(InpRsiOverbought)
      || InpRsiOversold <= 0.0 || InpRsiOverbought >= 100.0
      || InpRsiOversold >= InpRsiOverbought
      || !ValidValue(InpMaxStopPips) || InpMaxStopPips <= 0.0)
      return INIT_PARAMETERS_INCORRECT;
   if(!Context_Init(g_ctx, InpMagicNumber, _Symbol, _Period, InpMaxPositions, InpDiagnosticMode))
      return INIT_FAILED;
   g_rsi = iRSI(_Symbol, PERIOD_CURRENT, InpRsiPeriod, PRICE_CLOSE);
   g_trend_ema = iMA(_Symbol, PERIOD_CURRENT, InpTrendEmaPeriod, 0, MODE_EMA, PRICE_CLOSE);
   g_exit_ema = iMA(_Symbol, PERIOD_CURRENT, InpExitEmaPeriod, 0, MODE_EMA, PRICE_CLOSE);
   if(g_rsi == INVALID_HANDLE || g_trend_ema == INVALID_HANDLE || g_exit_ema == INVALID_HANDLE)
      return INIT_FAILED;
   return INIT_SUCCEEDED;
  }

void OnDeinit(const int reason)
  {
   if(g_rsi != INVALID_HANDLE) IndicatorRelease(g_rsi);
   if(g_trend_ema != INVALID_HANDLE) IndicatorRelease(g_trend_ema);
   if(g_exit_ema != INVALID_HANDLE) IndicatorRelease(g_exit_ema);
  }

void OnTick()
  {
   MqlRates cur_bar[];
   if(CopyRates(_Symbol, _Period, 0, 1, cur_bar) != 1 || cur_bar[0].time <= g_bar)
      return;
   const datetime prev_bar = g_bar;
   g_bar = cur_bar[0].time;
   if(prev_bar == 0 || !Context_IsNewBar(g_ctx))
      return;
   if(g_fault)
      return;

   if(BarsCalculated(g_rsi) < InpRsiPeriod + 2
      || BarsCalculated(g_trend_ema) < InpTrendEmaPeriod + 2
      || BarsCalculated(g_exit_ema) < InpExitEmaPeriod + 2
      || Bars(_Symbol, PERIOD_CURRENT) < InpSwingPeriod + 2)
      return;

   double rsi_buf[];
   double trend_buf[];
   double exit_buf[];
   double close_buf[];
   double low_buf[];
   double high_buf[];
   ArraySetAsSeries(rsi_buf, true);
   ArraySetAsSeries(trend_buf, true);
   ArraySetAsSeries(exit_buf, true);
   ArraySetAsSeries(close_buf, true);
   ArraySetAsSeries(low_buf, true);
   ArraySetAsSeries(high_buf, true);

   if(CopyBuffer(g_rsi, 0, 1, 2, rsi_buf) != 2
      || CopyBuffer(g_trend_ema, 0, 1, 1, trend_buf) != 1
      || CopyBuffer(g_exit_ema, 0, 1, 1, exit_buf) != 1
      || CopyClose(_Symbol, PERIOD_CURRENT, 1, 1, close_buf) != 1
      || CopyLow(_Symbol, PERIOD_CURRENT, 1, InpSwingPeriod, low_buf) != InpSwingPeriod
      || CopyHigh(_Symbol, PERIOD_CURRENT, 1, InpSwingPeriod, high_buf) != InpSwingPeriod)
      return;

   const double rsi1 = rsi_buf[0];
   const double rsi2 = rsi_buf[1];
   const double trend_ema1 = trend_buf[0];
   const double exit_ema1 = exit_buf[0];
   const double close1 = close_buf[0];
   if(!ValidValue(rsi1) || !ValidValue(rsi2)
      || !ValidValue(trend_ema1) || trend_ema1 <= 0.0
      || !ValidValue(exit_ema1) || exit_ema1 <= 0.0
      || !ValidValue(close1) || close1 <= 0.0)
      return;

   double swing_low = low_buf[0];
   double swing_high = high_buf[0];
   if(!ValidValue(swing_low) || swing_low <= 0.0 || !ValidValue(swing_high) || swing_high <= 0.0)
      return;
   for(int i = 1; i < InpSwingPeriod; i++)
     {
      if(!ValidValue(low_buf[i]) || low_buf[i] <= 0.0 || !ValidValue(high_buf[i]) || high_buf[i] <= 0.0)
         return;
      if(low_buf[i] < swing_low)
         swing_low = low_buf[i];
      if(high_buf[i] > swing_high)
         swing_high = high_buf[i];
     }

   const datetime signal_bar = iTime(_Symbol, PERIOD_CURRENT, 1);
   if(signal_bar <= 0)
      return;

   int own = 0;
   int pending = 0;
   if(!Trade_ReadOwnBook(g_ctx, own, pending) || own > 1)
      return;

   STradePositionIdentity identity;
   if(own == 1 && !Trade_ReadOwnIdentityAt(g_ctx, 0, identity))
      return;

   const bool buy_cross = (rsi2 < InpRsiOversold) && (rsi1 >= InpRsiOversold);
   const bool sell_cross = (rsi2 > InpRsiOverbought) && (rsi1 <= InpRsiOverbought);
   const bool above_trend = (close1 > trend_ema1);
   const bool below_trend = (close1 < trend_ema1);
   const bool buy_sig = buy_cross && above_trend;
   const bool sell_sig = sell_cross && below_trend;
   const bool exit_long_cond = (close1 >= exit_ema1);
   const bool exit_short_cond = (close1 <= exit_ema1);

   bool exit_triggered = false;
   if(own == 1)
     {
      const bool is_long = (identity.side == POSITION_TYPE_BUY);
      const bool opposite_sig = is_long ? sell_sig : buy_sig;
      const bool ema_exit = is_long ? exit_long_cond : exit_short_cond;
      if(!opposite_sig && !ema_exit)
        {
         LogEvaluation(signal_bar, own, 0, 0.0, false, buy_cross, sell_cross, above_trend, below_trend, buy_sig, sell_sig, false, false, false);
         return;
        }
      if(Trade_CloseAllOwn(g_ctx) != 1 || !Trade_ReadOwnBook(g_ctx, own, pending) || own != 0 || pending != 0)
        {
         LogEvaluation(signal_bar, own, 0, 0.0, false, buy_cross, sell_cross, above_trend, below_trend, buy_sig, sell_sig, false, (own == 0), false);
         return;
        }
      exit_triggered = true;
      if(!opposite_sig)
        {
         LogEvaluation(signal_bar, own, 0, 0.0, true, buy_cross, sell_cross, above_trend, below_trend, buy_sig, sell_sig, true, true, false);
         return;
        }
     }

   if(pending != 0 || Trade_IsBlocked())
     {
      LogEvaluation(signal_bar, own, 0, 0.0, exit_triggered, buy_cross, sell_cross, above_trend, below_trend, buy_sig, sell_sig, false, (own == 0), false);
      return;
     }

   const int side = buy_sig ? 1 : (sell_sig ? -1 : 0);
   if(side == 0)
     {
      LogEvaluation(signal_bar, own, 0, 0.0, exit_triggered, buy_cross, sell_cross, above_trend, below_trend, buy_sig, sell_sig, false, true, false);
      return;
     }

   MqlTick tick;
   if(!SymbolInfoTick(_Symbol, tick) || tick.bid <= 0.0 || tick.ask < tick.bid || _Point <= 0.0)
     {
      LogEvaluation(signal_bar, own, 0, 0.0, exit_triggered, buy_cross, sell_cross, above_trend, below_trend, buy_sig, sell_sig, false, true, false);
      return;
     }

   const double ticksize = SymbolInfoDouble(_Symbol, SYMBOL_TRADE_TICK_SIZE);
   if(!ValidValue(ticksize) || ticksize <= 0.0)
     {
      LogEvaluation(signal_bar, own, 0, 0.0, exit_triggered, buy_cross, sell_cross, above_trend, below_trend, buy_sig, sell_sig, false, true, false);
      return;
     }

   const double pip_size = 10.0 * ticksize;
   const double level_a = (side == 1) ? swing_low : swing_high;
   const double level_b = (side == 1) ? (close1 - InpMaxStopPips * pip_size) : (close1 + InpMaxStopPips * pip_size);
   const double raw_sl = (side == 1) ? MathMax(level_a, level_b) : MathMin(level_a, level_b);
   const double sl = NormalizeDouble(MathRound(raw_sl / ticksize) * ticksize, _Digits);
   const double tp = 0.0;

   const double stops_dist = (double)SymbolInfoInteger(_Symbol, SYMBOL_TRADE_STOPS_LEVEL) * _Point;
   const double entry = (side == 1) ? tick.ask : tick.bid;
   const bool valid_levels = (side == 1)
      ? (sl > 0.0 && sl < tick.bid - stops_dist && entry > sl)
      : (sl > tick.ask + stops_dist && sl > entry);
   if(!valid_levels)
     {
      LogEvaluation(signal_bar, own, 0, 0.0, exit_triggered, buy_cross, sell_cross, above_trend, below_trend, buy_sig, sell_sig, false, true, false);
      return;
     }

   const double distance = (side == 1) ? (entry - sl) : (sl - entry);
   const double tickvalue = SymbolInfoDouble(_Symbol, SYMBOL_TRADE_TICK_VALUE);
   const double lossvalue = SymbolInfoDouble(_Symbol, SYMBOL_TRADE_TICK_VALUE_LOSS);
   if(!ValidValue(distance) || distance <= 0.0
      || !ValidValue(tickvalue) || tickvalue <= 0.0
      || !ValidValue(lossvalue) || lossvalue <= 0.0)
     {
      LogEvaluation(signal_bar, own, 0, 0.0, exit_triggered, buy_cross, sell_cross, above_trend, below_trend, buy_sig, sell_sig, false, true, false);
      return;
     }

   const double lot = Risk_LotForCashRisk(g_ctx, InpRiskPerTrade * tickvalue / lossvalue, distance / _Point);
   if(!ValidValue(lot) || lot <= 0.0)
     {
      LogEvaluation(signal_bar, own, 0, 0.0, exit_triggered, buy_cross, sell_cross, above_trend, below_trend, buy_sig, sell_sig, false, true, false);
      return;
     }

   LogEvaluation(signal_bar, own, side, lot, exit_triggered, buy_cross, sell_cross, above_trend, below_trend, buy_sig, sell_sig, false, true, true);
   if(side == 1)
     {
      const ENUM_TRADE_MARKET_RESULT result = Trade_OpenLongChecked(g_ctx, lot, sl, tp);
      if(result == TRADE_MARKET_UNCERTAIN || result == TRADE_MARKET_REFUSED_BLOCKED)
         g_fault = true;
     }
   if(side == -1)
     {
      const ENUM_TRADE_MARKET_RESULT result = Trade_OpenShortChecked(g_ctx, lot, sl, tp);
      if(result == TRADE_MARKET_UNCERTAIN || result == TRADE_MARKET_REFUSED_BLOCKED)
         g_fault = true;
     }
  }
