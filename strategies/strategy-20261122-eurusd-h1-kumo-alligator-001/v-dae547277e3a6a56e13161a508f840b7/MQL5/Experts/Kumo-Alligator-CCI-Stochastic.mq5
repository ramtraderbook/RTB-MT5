#property strict
#include "../Include/RTB/StrategyContext.mqh"
#include "../Include/RTB/PositionOwnership.mqh"
#include "../Include/RTB/RiskSizing.mqh"
#include "../Include/RTB/TradeManagement.mqh"
#include "../Include/RTB/SignalLogger.mqh"

// Kumo + double Alligator + CCI + Stochastic (kumo-alligator-cci-stoch), revision 1.
// Evaluated on the closed bar [1] at the first tick of each new bar:
// Kumo: Ichimoku 9/26/52 cloud as drawn above bar [1], computed from rates
// (Span A = (Tenkan + Kijun) / 2 and Span B = 52-bar midpoint, both computed
// 26 bars earlier). Alligators: fast 13/8/5 shifted 8/5/3 and slow 39/24/15
// shifted 24/15/9, SMMA of the median price; a line shifted by s drawn above
// bar [1] is the SMMA value of bar [1 + s].
// BUY: close[1] above the cloud top and above all six Alligator lines, CCI(50)
// above +cci_level and Stochastic(14,3,3) main above stoch_level.
// SELL mirror: close below the cloud bottom and all six lines, CCI below
// -cci_level, Stochastic below stoch_level. Entry at the open of the next bar.
// Exit: a closed bar against any Alligator line (long: close below any line;
// short: close above any line) closes at market; a full opposite signal closes
// and reverses. Fixed SL sl_pips / TP tp_pips; at be_pips of profit the stop
// moves to the entry price, then steps by trail_step_pips for every further
// trail_step_pips of profit. Lot sized for InpRiskPerTrade price-stop risk.
// One position at a time. Symbol, timeframe and evaluation window agnostic.

// RTB_DEPENDENCY FASTJAW PERIOD_CURRENT g_fast_jaw 0 9 1
// RTB_DEPENDENCY FASTTEETH PERIOD_CURRENT g_fast_teeth 0 6 1
// RTB_DEPENDENCY FASTLIPS PERIOD_CURRENT g_fast_lips 0 4 1
// RTB_DEPENDENCY SLOWJAW PERIOD_CURRENT g_slow_jaw 0 25 1
// RTB_DEPENDENCY SLOWTEETH PERIOD_CURRENT g_slow_teeth 0 16 1
// RTB_DEPENDENCY SLOWLIPS PERIOD_CURRENT g_slow_lips 0 10 1
// RTB_DEPENDENCY CCI PERIOD_CURRENT g_cci 0 1 1
// RTB_DEPENDENCY STOCHMAIN PERIOD_CURRENT g_stoch 0 1 1

input long InpMagicNumber = 2026112211;
input int InpMaxPositions = 1;
input double InpRiskPerTrade = 50.0;
input double InpFixedLot = 0.0;
input bool InpDiagnosticMode = false;
input int sl_pips = 42;
input int tp_pips = 125;
input int trail_step_pips = 25;
input int be_pips = 30;
input int cci_level = 50;
input int stoch_level = 50;

const int ICHI_TENKAN = 9;
const int ICHI_KIJUN = 26;
const int ICHI_SENKOU = 52;
const int RATES_HISTORY = 80;

SStrategyContext g_ctx;
int g_fast_jaw = INVALID_HANDLE;
int g_fast_teeth = INVALID_HANDLE;
int g_fast_lips = INVALID_HANDLE;
int g_slow_jaw = INVALID_HANDLE;
int g_slow_teeth = INVALID_HANDLE;
int g_slow_lips = INVALID_HANDLE;
int g_cci = INVALID_HANDLE;
int g_stoch = INVALID_HANDLE;
bool g_uncertain = false;
bool g_managed = false;
ulong g_ticket = 0;
int g_side = 0;
double g_open = 0.0;
double g_sl = 0.0;
double g_refused = 0.0;

int OnInit()
  {
   if(InpMaxPositions != 1 || InpFixedLot != 0.0 || !MathIsValidNumber(InpRiskPerTrade) || InpRiskPerTrade <= 0.0 || InpRiskPerTrade > 50.0
      || sl_pips < 5 || sl_pips > 500 || tp_pips < 10 || tp_pips > 1000 || trail_step_pips < 5 || trail_step_pips > 200
      || be_pips < 1 || be_pips > 500 || cci_level < 1 || cci_level > 300 || stoch_level < 1 || stoch_level > 99)
      return INIT_PARAMETERS_INCORRECT;
   if(!Context_Init(g_ctx, InpMagicNumber, _Symbol, _Period, InpMaxPositions, InpDiagnosticMode))
      return INIT_FAILED;
   g_fast_jaw = iMA(_Symbol, _Period, 13, 0, MODE_SMMA, PRICE_MEDIAN);
   if(g_fast_jaw == INVALID_HANDLE) return INIT_FAILED;
   g_fast_teeth = iMA(_Symbol, _Period, 8, 0, MODE_SMMA, PRICE_MEDIAN);
   if(g_fast_teeth == INVALID_HANDLE) return INIT_FAILED;
   g_fast_lips = iMA(_Symbol, _Period, 5, 0, MODE_SMMA, PRICE_MEDIAN);
   if(g_fast_lips == INVALID_HANDLE) return INIT_FAILED;
   g_slow_jaw = iMA(_Symbol, _Period, 39, 0, MODE_SMMA, PRICE_MEDIAN);
   if(g_slow_jaw == INVALID_HANDLE) return INIT_FAILED;
   g_slow_teeth = iMA(_Symbol, _Period, 24, 0, MODE_SMMA, PRICE_MEDIAN);
   if(g_slow_teeth == INVALID_HANDLE) return INIT_FAILED;
   g_slow_lips = iMA(_Symbol, _Period, 15, 0, MODE_SMMA, PRICE_MEDIAN);
   if(g_slow_lips == INVALID_HANDLE) return INIT_FAILED;
   g_cci = iCCI(_Symbol, _Period, 50, PRICE_TYPICAL);
   if(g_cci == INVALID_HANDLE) return INIT_FAILED;
   g_stoch = iStochastic(_Symbol, _Period, 14, 3, 3, MODE_SMA, STO_LOWHIGH);
   if(g_stoch == INVALID_HANDLE) return INIT_FAILED;
   return INIT_SUCCEEDED;
  }

void OnDeinit(const int reason)
  {
   if(g_fast_jaw != INVALID_HANDLE) IndicatorRelease(g_fast_jaw);
   if(g_fast_teeth != INVALID_HANDLE) IndicatorRelease(g_fast_teeth);
   if(g_fast_lips != INVALID_HANDLE) IndicatorRelease(g_fast_lips);
   if(g_slow_jaw != INVALID_HANDLE) IndicatorRelease(g_slow_jaw);
   if(g_slow_teeth != INVALID_HANDLE) IndicatorRelease(g_slow_teeth);
   if(g_slow_lips != INVALID_HANDLE) IndicatorRelease(g_slow_lips);
   if(g_cci != INVALID_HANDLE) IndicatorRelease(g_cci);
   if(g_stoch != INVALID_HANDLE) IndicatorRelease(g_stoch);
  }

double OnGrid(const double price)
  {
   double tick_size = SymbolInfoDouble(_Symbol, SYMBOL_TRADE_TICK_SIZE);
   if(!MathIsValidNumber(tick_size) || tick_size <= 0.0)
      tick_size = _Point;
   return NormalizeDouble(MathRound(price / tick_size) * tick_size, _Digits);
  }

// One pip in points: 10 points on 3/5-digit quotes, otherwise one point.
double PipPoints()
  {
   return (_Digits == 3 || _Digits == 5) ? 10.0 : 1.0;
  }

// Midpoint of the highest high and lowest low of `length` bars from `start`.
double Midpoint(const MqlRates &bars[], const int start, const int length)
  {
   double hi = bars[start].high;
   double lo = bars[start].low;
   for(int i = start + 1; i < start + length; i++)
     {
      hi = MathMax(hi, bars[i].high);
      lo = MathMin(lo, bars[i].low);
     }
   return (hi + lo) / 2.0;
  }

void OnTick()
  {
   MqlTick tick;
   if(!SymbolInfoTick(_Symbol, tick) || tick.time <= 0 || !MathIsValidNumber(tick.bid) || !MathIsValidNumber(tick.ask) || tick.bid <= 0.0 || tick.ask < tick.bid)
      return;
   if(_Point <= 0.0) return;
   double pip = PipPoints() * _Point;

   if(!Context_IsNewBar(g_ctx))
     {
      // Tick-level breakeven and stepped trailing of the managed position.
      if(!g_managed || g_uncertain || Trade_IsBlocked()) return;
      double profit = g_side == 1 ? (tick.bid - g_open) / pip : (g_open - tick.ask) / pip;
      if(profit < be_pips) return;
      double steps = MathFloor((profit - be_pips) / trail_step_pips);
      double target = g_side == 1 ? OnGrid(g_open + steps * trail_step_pips * pip) : OnGrid(g_open - steps * trail_step_pips * pip);
      bool better = g_side == 1 ? (target > g_sl && target < tick.bid) : (target < g_sl && target > tick.ask);
      if(!better || target == g_refused) return;
      STradeStopSnapshot cur;
      if(!Trade_ReadOwnStopByTicket(g_ctx, g_ticket, cur)) { g_managed = false; return; }
      g_sl = cur.sl;
      bool still = g_side == 1 ? target > cur.sl : target < cur.sl;
      if(!still) return;
      if(Trade_TightenOwnStopByTicket(g_ctx, g_ticket, target))
         g_sl = target;
      else
        {
         g_refused = target;
         Signal_Log(g_ctx, "trail_refused", StringFormat("ticket=%I64u;sl=%.10f", g_ticket, target));
        }
      return;
     }

   MqlRates bars[];
   ArraySetAsSeries(bars, true);
   if(CopyRates(_Symbol, _Period, 1, RATES_HISTORY, bars) != RATES_HISTORY) return;
   for(int i = 0; i < RATES_HISTORY; i++)
      if(!MathIsValidNumber(bars[i].high) || !MathIsValidNumber(bars[i].low) || !MathIsValidNumber(bars[i].close) || bars[i].low <= 0.0) return;

   double fjaw[];
   if(CopyBuffer(g_fast_jaw, 0, 9, 1, fjaw) != 1) return;
   double fteeth[];
   if(CopyBuffer(g_fast_teeth, 0, 6, 1, fteeth) != 1) return;
   double flips[];
   if(CopyBuffer(g_fast_lips, 0, 4, 1, flips) != 1) return;
   double sjaw[];
   if(CopyBuffer(g_slow_jaw, 0, 25, 1, sjaw) != 1) return;
   double steeth[];
   if(CopyBuffer(g_slow_teeth, 0, 16, 1, steeth) != 1) return;
   double slips[];
   if(CopyBuffer(g_slow_lips, 0, 10, 1, slips) != 1) return;
   double cci[];
   if(CopyBuffer(g_cci, 0, 1, 1, cci) != 1) return;
   double sto[];
   if(CopyBuffer(g_stoch, 0, 1, 1, sto) != 1) return;
   if(!MathIsValidNumber(fjaw[0]) || !MathIsValidNumber(fteeth[0]) || !MathIsValidNumber(flips[0]) || !MathIsValidNumber(sjaw[0])
      || !MathIsValidNumber(steeth[0]) || !MathIsValidNumber(slips[0]) || !MathIsValidNumber(cci[0]) || !MathIsValidNumber(sto[0])
      || fjaw[0] <= 0.0 || fteeth[0] <= 0.0 || flips[0] <= 0.0 || sjaw[0] <= 0.0 || steeth[0] <= 0.0 || slips[0] <= 0.0)
      return;

   double close1 = bars[0].close;
   double tenkan = Midpoint(bars, ICHI_KIJUN, ICHI_TENKAN);
   double kijun = Midpoint(bars, ICHI_KIJUN, ICHI_KIJUN);
   double span_a = (tenkan + kijun) / 2.0;
   double span_b = Midpoint(bars, ICHI_KIJUN, ICHI_SENKOU);
   double cloud_top = MathMax(span_a, span_b);
   double cloud_bottom = MathMin(span_a, span_b);
   double line_max = MathMax(MathMax(MathMax(fjaw[0], fteeth[0]), MathMax(flips[0], sjaw[0])), MathMax(steeth[0], slips[0]));
   double line_min = MathMin(MathMin(MathMin(fjaw[0], fteeth[0]), MathMin(flips[0], sjaw[0])), MathMin(steeth[0], slips[0]));
   bool above_cloud = close1 > cloud_top;
   bool below_cloud = close1 < cloud_bottom;
   bool above_lines = close1 > line_max;
   bool below_lines = close1 < line_min;
   bool cci_up = cci[0] > cci_level;
   bool cci_dn = cci[0] < -cci_level;
   bool sto_up = sto[0] > stoch_level;
   bool sto_dn = sto[0] < stoch_level;
   bool long_setup = above_cloud && above_lines && cci_up && sto_up;
   bool short_setup = below_cloud && below_lines && cci_dn && sto_dn;

   int own = 0, pending = 0;
   if(!Trade_ReadOwnBook(g_ctx, own, pending) || own > 1) { g_uncertain = true; return; }
   bool held_long = false, held_short = false;
   STradeStopSnapshot snap;
   if(own == 1)
     {
      if(!Trade_ReadOwnStopAt(g_ctx, 0, snap)) { g_uncertain = true; return; }
      held_long = snap.side == POSITION_TYPE_BUY;
      held_short = snap.side == POSITION_TYPE_SELL;
     }
   int held = own;
   bool exit_cond = (held_long && close1 < line_max) || (held_short && close1 > line_min);
   bool reverse = (held_long && short_setup) || (held_short && long_setup);
   bool exited = false;
   if(exit_cond)
     {
      int closed = Trade_CloseAllOwn(g_ctx);
      if(closed < own) { g_uncertain = true; return; }
      int remaining = 0, remaining_pending = 0;
      if(!Trade_ReadOwnBook(g_ctx, remaining, remaining_pending) || remaining != 0) { g_uncertain = true; return; }
      own = 0;
      exited = true;
      held_long = false;
      held_short = false;
      g_managed = false;
     }
   if(own == 0)
      g_managed = false;
   else
     {
      g_managed = true;
      g_ticket = snap.ticket;
      g_side = held_long ? 1 : -1;
      g_open = snap.opened;
      g_sl = snap.sl;
     }

   bool can_long = own == 0 && pending == 0 && !g_uncertain && !Trade_IsBlocked();
   bool can_short = can_long;
   double long_sl = OnGrid(tick.ask - sl_pips * pip);
   double long_tp = OnGrid(tick.ask + tp_pips * pip);
   double short_sl = OnGrid(tick.bid + sl_pips * pip);
   double short_tp = OnGrid(tick.bid - tp_pips * pip);
   double long_dist = (tick.ask - long_sl) / _Point;
   double short_dist = (short_sl - tick.bid) / _Point;
   double lot = 0.0;
   if(long_setup && long_sl > 0.0 && long_dist > 0.0)
      lot = Risk_LotForCashRisk(g_ctx, InpRiskPerTrade, long_dist);
   else if(short_setup && short_tp > 0.0 && short_dist > 0.0)
      lot = Risk_LotForCashRisk(g_ctx, InpRiskPerTrade, short_dist);
   bool risk_ok = MathIsValidNumber(lot) && lot > 0.0;
   string signal = long_setup && can_long && risk_ok ? "long" : (short_setup && can_short && risk_ok ? "short" : "none");

   Signal_Log(g_ctx, "SIGNAL_EVAL", StringFormat("bar_time=%s;shift=1;signal=%s;exit=%d;own_count=%d;max_positions=%d;lot=%.8f;held=%d;above_cloud=%d;below_cloud=%d;above_lines=%d;below_lines=%d;cci_up=%d;cci_dn=%d;sto_up=%d;sto_dn=%d;long_setup=%d;short_setup=%d;can_long=%d;can_short=%d;risk_ok=%d;exit_cond=%d;reverse=%d", TimeToString(bars[0].time, TIME_DATE | TIME_SECONDS), signal, exited ? 1 : 0, own, InpMaxPositions, signal == "none" ? 0.0 : lot, held, above_cloud ? 1 : 0, below_cloud ? 1 : 0, above_lines ? 1 : 0, below_lines ? 1 : 0, cci_up ? 1 : 0, cci_dn ? 1 : 0, sto_up ? 1 : 0, sto_dn ? 1 : 0, long_setup ? 1 : 0, short_setup ? 1 : 0, can_long ? 1 : 0, can_short ? 1 : 0, risk_ok ? 1 : 0, exit_cond ? 1 : 0, reverse ? 1 : 0));

   if(signal == "long")
     {
      const ENUM_TRADE_MARKET_RESULT result = Trade_OpenLongChecked(g_ctx, lot, long_sl, long_tp);
      if(result == TRADE_MARKET_UNCERTAIN || result == TRADE_MARKET_REFUSED_BLOCKED)
         g_uncertain = true;
      if(result == TRADE_MARKET_FILLED)
        {
         STradeStopSnapshot opened;
         if(Trade_ReadOwnStopAt(g_ctx, 0, opened))
           { g_managed = true; g_ticket = opened.ticket; g_side = 1; g_open = opened.opened; g_sl = opened.sl; g_refused = 0.0; }
        }
      return;
     }
   if(signal == "short")
     {
      const ENUM_TRADE_MARKET_RESULT sresult = Trade_OpenShortChecked(g_ctx, lot, short_sl, short_tp);
      if(sresult == TRADE_MARKET_UNCERTAIN || sresult == TRADE_MARKET_REFUSED_BLOCKED)
         g_uncertain = true;
      if(sresult == TRADE_MARKET_FILLED)
        {
         STradeStopSnapshot sopened;
         if(Trade_ReadOwnStopAt(g_ctx, 0, sopened))
           { g_managed = true; g_ticket = sopened.ticket; g_side = -1; g_open = sopened.opened; g_sl = sopened.sl; g_refused = 0.0; }
        }
      return;
     }
  }
