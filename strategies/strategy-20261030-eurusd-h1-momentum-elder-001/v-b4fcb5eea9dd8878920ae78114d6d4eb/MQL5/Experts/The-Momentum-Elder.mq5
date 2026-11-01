#property strict
#include "../Include/RTB/StrategyContext.mqh"
#include "../Include/RTB/PositionOwnership.mqh"
#include "../Include/RTB/RiskSizing.mqh"
#include "../Include/RTB/TradeManagement.mqh"
#include "../Include/RTB/SignalLogger.mqh"

// RTB_DEPENDENCY EMA PERIOD_CURRENT g_ema 0 1 201
// RTB_DEPENDENCY MOMENTUM PERIOD_CURRENT g_momentum 0 1 203
// RTB_DEPENDENCY ATR PERIOD_CURRENT g_atr 0 1 201
input long InpMagicNumber = 20261030;
input int InpMaxPositions = 1;
input double InpRiskPerTrade = 50.0;
input double InpFixedLot = 0.10;
input bool InpDiagnosticMode = false;
input int InpEMAPeriod = 19;
input int InpMomentumPeriod = 18;
input int InpATRPeriod = 14;
input double InpStopATRMultiple = 2.0;

SStrategyContext g_ctx;
int g_ema = INVALID_HANDLE;
int g_momentum = INVALID_HANDLE;
int g_atr = INVALID_HANDLE;
bool g_exit_pending = false;
datetime g_last_exit_bar = 0;

int OnInit()
  {
   if(PeriodSeconds(_Period) < 3600 || InpMaxPositions != 1
      || !MathIsValidNumber(InpRiskPerTrade) || InpRiskPerTrade <= 0.0
      || !MathIsValidNumber(InpStopATRMultiple) || InpStopATRMultiple < 1.0
      || InpStopATRMultiple > 3.0 || InpEMAPeriod < 2 || InpEMAPeriod > 200
      || InpMomentumPeriod < 2 || InpMomentumPeriod > 200
      || InpATRPeriod < 2 || InpATRPeriod > 200)
      return INIT_PARAMETERS_INCORRECT;
   if(!Context_Init(g_ctx, InpMagicNumber, _Symbol, _Period,
                    InpMaxPositions, InpDiagnosticMode))
      return INIT_FAILED;
   g_ema = iMA(_Symbol, _Period, InpEMAPeriod, 0, MODE_EMA, PRICE_CLOSE);
   g_momentum = iMomentum(_Symbol, _Period, InpMomentumPeriod, PRICE_CLOSE);
   g_atr = iATR(_Symbol, _Period, InpATRPeriod);
   if(g_ema == INVALID_HANDLE || g_momentum == INVALID_HANDLE || g_atr == INVALID_HANDLE)
      return INIT_FAILED;
   return INIT_SUCCEEDED;
  }

void OnDeinit(const int reason)
  {
   if(g_ema != INVALID_HANDLE) IndicatorRelease(g_ema);
   if(g_momentum != INVALID_HANDLE) IndicatorRelease(g_momentum);
   if(g_atr != INVALID_HANDLE) IndicatorRelease(g_atr);
  }

void OnTick()
  {
   if(!Context_IsNewBar(g_ctx)) return;
   int own = 0;
   int pending = 0;
   if(!Trade_ReadOwnBook(g_ctx, own, pending)) return;
   if(pending != 0 || own > 1) return;
   if(own == 0) g_exit_pending = false;

   double e[];
   double m[];
   double a[];
   ArraySetAsSeries(e, true);
   ArraySetAsSeries(m, true);
   ArraySetAsSeries(a, true);
   if(CopyBuffer(g_ema, 0, 1, 1, e) != 1) return;
   if(CopyBuffer(g_momentum, 0, 1, 3, m) != 3) return;
   if(CopyBuffer(g_atr, 0, 1, 1, a) != 1) return;
   MqlRates bars[];
   ArraySetAsSeries(bars, true);
   if(CopyRates(_Symbol, _Period, 1, 1, bars) != 1) return;
   if(!MathIsValidNumber(e[0]) || e[0] == EMPTY_VALUE
      || !MathIsValidNumber(a[0]) || a[0] == EMPTY_VALUE || a[0] <= 0.0
      || !MathIsValidNumber(m[0]) || !MathIsValidNumber(m[1])
      || !MathIsValidNumber(m[2]) || m[0] == EMPTY_VALUE
      || m[1] == EMPTY_VALUE || m[2] == EMPTY_VALUE
      || !MathIsValidNumber(bars[0].close) || bars[0].close <= 0.0)
      return;

   const bool cross_up = m[1] <= 100.0 && m[0] > 100.0;
   const bool cross_down = m[1] >= 100.0 && m[0] < 100.0;
   const bool above = bars[0].close > e[0];
   const bool below = bars[0].close < e[0];
   const bool turn_down = m[2] < m[1] && m[0] < m[1];
   const bool turn_up = m[2] > m[1] && m[0] > m[1];
   bool long_open = false;
   bool short_open = false;
   if(own == 1)
     {
      STradeStopSnapshot held;
      if(!Trade_ReadOwnStopAt(g_ctx, 0, held)) return;
      long_open = held.side == POSITION_TYPE_BUY;
      short_open = held.side == POSITION_TYPE_SELL;
     }
   const bool triggered_exit = (long_open && (turn_down || cross_down))
                              || (short_open && (turn_up || cross_up));
   if(triggered_exit) g_exit_pending = true;
   const bool want_exit = own == 1 && g_exit_pending;
   bool closed = false;
   if(want_exit)
     {
      // Keep the close intention after a refusal; never assume flatness.
      if(Trade_CloseAllOwn(g_ctx) >= own)
        {
         closed = true;
         g_exit_pending = false;
         g_last_exit_bar = iTime(_Symbol, _Period, 0);
        }
     }

   bool entry_blocked = g_last_exit_bar == iTime(_Symbol, _Period, 0);
   if(own == 0 && !entry_blocked && ((cross_up && above) || (cross_down && below)))
     {
      bool closed_on_bar = false;
      if(!Trade_ReadOwnCloseBetween(g_ctx, iTime(_Symbol, _Period, 0),
                                    TimeCurrent(), closed_on_bar)) return;
      entry_blocked = closed_on_bar;
     }
   const bool buy_setup = own == 0 && !entry_blocked && cross_up && above;
   const bool sell_setup = own == 0 && !entry_blocked && cross_down && below;
   double lot = 0.0;
   double sl = 0.0;
   if(buy_setup || sell_setup)
     {
      MqlTick quote;
      const double point = SymbolInfoDouble(_Symbol, SYMBOL_POINT);
      const double tick_size = SymbolInfoDouble(_Symbol, SYMBOL_TRADE_TICK_SIZE);
      if(!SymbolInfoTick(_Symbol, quote) || !MathIsValidNumber(point) || point <= 0.0
         || !MathIsValidNumber(tick_size) || tick_size <= 0.0
         || !MathIsValidNumber(quote.ask) || !MathIsValidNumber(quote.bid)
         || quote.ask <= 0.0 || quote.bid <= 0.0 || quote.ask < quote.bid) return;
      const double distance = a[0] * InpStopATRMultiple;
      if(!MathIsValidNumber(distance) || distance <= 0.0) return;
      if(buy_setup)
        {
         sl = MathFloor((quote.ask - distance) / tick_size) * tick_size;
         if(!MathIsValidNumber(sl) || sl <= 0.0 || sl >= quote.bid) return;
         lot = Risk_LotForCashRisk(g_ctx, InpRiskPerTrade, (quote.ask - sl) / point);
        }
      else
        {
         sl = MathCeil((quote.bid + distance) / tick_size) * tick_size;
         if(!MathIsValidNumber(sl) || sl <= quote.ask) return;
         lot = Risk_LotForCashRisk(g_ctx, InpRiskPerTrade, (sl - quote.bid) / point);
        }
     }
   const bool sized = MathIsValidNumber(lot) && lot > 0.0;
   const bool enter_long = buy_setup && sized;
   const bool enter_short = sell_setup && sized;
   const string signal = enter_long ? "long" : (enter_short ? "short" : "none");
   Signal_Log(g_ctx, "SIGNAL_EVAL", StringFormat(
      "bar_time=%s;shift=1;signal=%s;own_count=%d;max_positions=%d;lot=%.8f;exit=%d;cross_up=%d;cross_down=%d;above_ema=%d;below_ema=%d;turn_down=%d;turn_up=%d;flat=%d;entry_blocked=%d;sized=%d;long_open=%d;short_open=%d;want_exit=%d;close_confirmed=%d",
      TimeToString(bars[0].time, TIME_DATE|TIME_MINUTES), signal, own, InpMaxPositions,
      lot, closed ? 1 : 0, cross_up ? 1 : 0, cross_down ? 1 : 0, above ? 1 : 0,
      below ? 1 : 0, turn_down ? 1 : 0, turn_up ? 1 : 0, own == 0 ? 1 : 0,
      entry_blocked ? 1 : 0, sized ? 1 : 0, long_open ? 1 : 0, short_open ? 1 : 0,
      want_exit ? 1 : 0, closed ? 1 : 0));
   if(want_exit) return;
   if(enter_long)
     {
      if(!Trade_OpenLong(g_ctx, lot, sl, 0.0)) return;
     }
   if(enter_short)
     {
      if(!Trade_OpenShort(g_ctx, lot, sl, 0.0)) return;
     }
  }
