#property strict
#include "../Include/RTB/StrategyContext.mqh"
#include "../Include/RTB/PositionOwnership.mqh"
#include "../Include/RTB/RiskSizing.mqh"
#include "../Include/RTB/TradeManagement.mqh"
#include "../Include/RTB/SignalLogger.mqh"

// Fractals + OsMA with a D1 SMA trend filter (fractals-osma-trend), revision 1.
// Evaluated once per new chart bar on closed bars only:
// Trend: SMA(5) and SMA(22) of the close on the last CLOSED D1 bar.
// Fractals: standard 5-bar Bill Williams rule computed from chart rates; the
// center is closed bar [3] and it is confirmed by the close of bar [1]
// (strictly beyond both newer bars, at least equal to both older bars).
// OsMA(12,26,9) of the close on the chart timeframe: rising when [1] > [2].
// BUY: D1 SMA5 > SMA22, a new lower fractal and rising OsMA; SELL mirror with
// D1 SMA5 < SMA22, a new upper fractal and falling OsMA. Entry at the open of
// the next bar (first tick after the fractal is confirmed).
// Stop beyond the fractal extreme by sl_buffer_points; take profit at
// tp_ratio_x10 / 10 times the stop distance. No entry when the stop distance
// is below min_sl_points. A full opposite signal closes and reverses.
// Lot sized for InpRiskPerTrade price-stop risk; one position at a time.
// Chart symbol and timeframe agnostic (any chart below D1); no evaluation
// window is encoded. Trailing is permitted by the idea but not used.

// RTB_DEPENDENCY D1SMAFAST PERIOD_D1 g_sma_fast 0 1 1
// RTB_DEPENDENCY D1SMASLOW PERIOD_D1 g_sma_slow 0 1 1
// RTB_DEPENDENCY OSMA PERIOD_CURRENT g_osma 0 1 2

input long InpMagicNumber = 2026112301;
input int InpMaxPositions = 1;
input double InpRiskPerTrade = 50.0;
input double InpFixedLot = 0.0;
input bool InpDiagnosticMode = false;
input int tp_ratio_x10 = 25;
input int sl_buffer_points = 10;
input int min_sl_points = 50;

const int RATES_HISTORY = 5;

SStrategyContext g_ctx;
int g_sma_fast = INVALID_HANDLE;
int g_sma_slow = INVALID_HANDLE;
int g_osma = INVALID_HANDLE;
bool g_uncertain = false;

int OnInit()
  {
   if(InpMaxPositions != 1 || InpFixedLot != 0.0 || !MathIsValidNumber(InpRiskPerTrade) || InpRiskPerTrade <= 0.0 || InpRiskPerTrade > 50.0
      || tp_ratio_x10 < 10 || tp_ratio_x10 > 60 || sl_buffer_points < 0 || sl_buffer_points > 1000
      || min_sl_points < 1 || min_sl_points > 10000)
      return INIT_PARAMETERS_INCORRECT;
   if(PeriodSeconds(_Period) <= 0 || PeriodSeconds(_Period) >= 86400)
      return INIT_PARAMETERS_INCORRECT;
   if(!Context_Init(g_ctx, InpMagicNumber, _Symbol, _Period, InpMaxPositions, InpDiagnosticMode))
      return INIT_FAILED;
   g_sma_fast = iMA(_Symbol, PERIOD_D1, 5, 0, MODE_SMA, PRICE_CLOSE);
   if(g_sma_fast == INVALID_HANDLE) return INIT_FAILED;
   g_sma_slow = iMA(_Symbol, PERIOD_D1, 22, 0, MODE_SMA, PRICE_CLOSE);
   if(g_sma_slow == INVALID_HANDLE) return INIT_FAILED;
   g_osma = iOsMA(_Symbol, _Period, 12, 26, 9, PRICE_CLOSE);
   if(g_osma == INVALID_HANDLE) return INIT_FAILED;
   return INIT_SUCCEEDED;
  }

void OnDeinit(const int reason)
  {
   if(g_sma_fast != INVALID_HANDLE) IndicatorRelease(g_sma_fast);
   if(g_sma_slow != INVALID_HANDLE) IndicatorRelease(g_sma_slow);
   if(g_osma != INVALID_HANDLE) IndicatorRelease(g_osma);
  }

double OnGrid(const double price)
  {
   double tick_size = SymbolInfoDouble(_Symbol, SYMBOL_TRADE_TICK_SIZE);
   if(!MathIsValidNumber(tick_size) || tick_size <= 0.0)
      tick_size = _Point;
   return NormalizeDouble(MathRound(price / tick_size) * tick_size, _Digits);
  }

void OnTick()
  {
   MqlTick tick;
   if(!SymbolInfoTick(_Symbol, tick) || tick.time <= 0 || !MathIsValidNumber(tick.bid) || !MathIsValidNumber(tick.ask) || tick.bid <= 0.0 || tick.ask < tick.bid)
      return;
   if(_Point <= 0.0) return;
   if(!Context_IsNewBar(g_ctx)) return;

   MqlRates bars[];
   ArraySetAsSeries(bars, true);
   if(CopyRates(_Symbol, _Period, 1, RATES_HISTORY, bars) != RATES_HISTORY) return;
   for(int i = 0; i < RATES_HISTORY; i++)
      if(!MathIsValidNumber(bars[i].high) || !MathIsValidNumber(bars[i].low) || bars[i].low <= 0.0 || bars[i].high < bars[i].low) return;

   double fast[];
   if(CopyBuffer(g_sma_fast, 0, 1, 1, fast) != 1) return;
   double slow[];
   if(CopyBuffer(g_sma_slow, 0, 1, 1, slow) != 1) return;
   double osma[];
   ArraySetAsSeries(osma, true);
   if(CopyBuffer(g_osma, 0, 1, 2, osma) != 2) return;
   if(!MathIsValidNumber(fast[0]) || !MathIsValidNumber(slow[0]) || !MathIsValidNumber(osma[0]) || !MathIsValidNumber(osma[1])
      || fast[0] <= 0.0 || slow[0] <= 0.0)
      return;

   // bars[0] is closed bar [1]; the fractal center bars[2] is closed bar [3].
   double center_low = bars[2].low;
   double center_high = bars[2].high;
   bool lower_fractal = center_low < bars[1].low && center_low < bars[0].low && center_low <= bars[3].low && center_low <= bars[4].low;
   bool upper_fractal = center_high > bars[1].high && center_high > bars[0].high && center_high >= bars[3].high && center_high >= bars[4].high;
   bool trend_up = fast[0] > slow[0];
   bool trend_dn = fast[0] < slow[0];
   bool osma_up = osma[0] > osma[1];
   bool osma_dn = osma[0] < osma[1];
   bool long_setup = trend_up && lower_fractal && osma_up;
   bool short_setup = trend_dn && upper_fractal && osma_dn;

   int own = 0, pending = 0;
   if(!Trade_ReadOwnBook(g_ctx, own, pending) || own > 1) { g_uncertain = true; return; }
   bool held_long = false, held_short = false;
   if(own == 1)
     {
      STradeStopSnapshot snap;
      if(!Trade_ReadOwnStopAt(g_ctx, 0, snap)) { g_uncertain = true; return; }
      held_long = snap.side == POSITION_TYPE_BUY;
      held_short = snap.side == POSITION_TYPE_SELL;
     }
   int held = own;
   bool reverse = (held_long && short_setup) || (held_short && long_setup);
   bool exited = false;
   if(reverse)
     {
      int closed = Trade_CloseAllOwn(g_ctx);
      if(closed < own) { g_uncertain = true; return; }
      int remaining = 0, remaining_pending = 0;
      if(!Trade_ReadOwnBook(g_ctx, remaining, remaining_pending) || remaining != 0) { g_uncertain = true; return; }
      own = 0;
      exited = true;
     }

   bool can_long = own == 0 && pending == 0 && !g_uncertain && !Trade_IsBlocked();
   bool can_short = can_long;
   double long_sl = OnGrid(center_low - sl_buffer_points * _Point);
   double short_sl = OnGrid(center_high + sl_buffer_points * _Point);
   double long_dist = (tick.ask - long_sl) / _Point;
   double short_dist = (short_sl - tick.bid) / _Point;
   double long_tp = OnGrid(tick.ask + long_dist * _Point * tp_ratio_x10 / 10.0);
   double short_tp = OnGrid(tick.bid - short_dist * _Point * tp_ratio_x10 / 10.0);
   bool sl_ok = false;
   double lot = 0.0;
   if(long_setup)
     {
      sl_ok = long_sl > 0.0 && long_sl < tick.bid && long_dist >= min_sl_points && long_tp > tick.ask;
      if(sl_ok) lot = Risk_LotForCashRisk(g_ctx, InpRiskPerTrade, long_dist);
     }
   else if(short_setup)
     {
      sl_ok = short_sl > tick.ask && short_dist >= min_sl_points && short_tp > 0.0 && short_tp < tick.bid;
      if(sl_ok) lot = Risk_LotForCashRisk(g_ctx, InpRiskPerTrade, short_dist);
     }
   bool risk_ok = sl_ok && MathIsValidNumber(lot) && lot > 0.0;
   string signal = long_setup && can_long && risk_ok ? "long" : (short_setup && can_short && risk_ok ? "short" : "none");

   Signal_Log(g_ctx, "SIGNAL_EVAL", StringFormat("bar_time=%s;shift=1;signal=%s;exit=%d;own_count=%d;max_positions=%d;lot=%.8f;held=%d;trend_up=%d;trend_dn=%d;lower_fractal=%d;upper_fractal=%d;osma_up=%d;osma_dn=%d;long_setup=%d;short_setup=%d;can_long=%d;can_short=%d;sl_ok=%d;risk_ok=%d;reverse=%d", TimeToString(bars[0].time, TIME_DATE | TIME_SECONDS), signal, exited ? 1 : 0, own, InpMaxPositions, signal == "none" ? 0.0 : lot, held, trend_up ? 1 : 0, trend_dn ? 1 : 0, lower_fractal ? 1 : 0, upper_fractal ? 1 : 0, osma_up ? 1 : 0, osma_dn ? 1 : 0, long_setup ? 1 : 0, short_setup ? 1 : 0, can_long ? 1 : 0, can_short ? 1 : 0, sl_ok ? 1 : 0, risk_ok ? 1 : 0, reverse ? 1 : 0));

   if(signal == "long")
     {
      const ENUM_TRADE_MARKET_RESULT result = Trade_OpenLongChecked(g_ctx, lot, long_sl, long_tp);
      if(result == TRADE_MARKET_UNCERTAIN || result == TRADE_MARKET_REFUSED_BLOCKED)
         g_uncertain = true;
      return;
     }
   if(signal == "short")
     {
      const ENUM_TRADE_MARKET_RESULT sresult = Trade_OpenShortChecked(g_ctx, lot, short_sl, short_tp);
      if(sresult == TRADE_MARKET_UNCERTAIN || sresult == TRADE_MARKET_REFUSED_BLOCKED)
         g_uncertain = true;
      return;
     }
  }
