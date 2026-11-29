#property strict
#include "../Include/RTB/StrategyContext.mqh"
#include "../Include/RTB/PositionOwnership.mqh"
#include "../Include/RTB/RiskSizing.mqh"
#include "../Include/RTB/TradeManagement.mqh"
#include "../Include/RTB/SignalLogger.mqh"

// SMA Tunnel (sma-tunnel), revision 1.
// Upper boundary SMA(sma_period, PRICE_HIGH), lower boundary SMA(sma_period, PRICE_LOW).
// Levels in pips from each boundary (pip = 10 points on 3/5-digit quotes, else 1 point):
// entry level entry_pips, TP levels 89/144/233/362, stop level back_pips on the far side.
// BUY at bar close: close[2] <= upper[2] + entry and close[1] > upper[1] + entry.
// SELL mirror below the lower boundary. A signal opens up to 4 equal orders with fixed
// TPs at the 89/144/233/362 levels of the signal bar (an order whose TP is not beyond
// the entry is omitted); all share one stop at lower - back_pips (BUY) / upper +
// back_pips (SELL). InpRiskPerTrade is the price-stop risk of the whole signal, split
// equally per order. Stop progression is PRICE-triggered: once the closed-bar favourable
// extreme since entry reaches the TP89 level, every remaining own position's stop moves
// to the entry; at TP144 to level 89; at TP233 to level 144. Tighten only; a refused
// tighten retries next bar. No position is inferred to have closed by TP; the own book
// is the authority (cooperative observation). Exit only by SL/TP; signals are ignored
// while any own position is open. Symbol, timeframe and evaluation window agnostic.

// RTB_DEPENDENCY SMAHIGH PERIOD_CURRENT g_high_handle 0 1 2
// RTB_DEPENDENCY SMALOW PERIOD_CURRENT g_low_handle 0 1 2

input long InpMagicNumber = 2026111401;
input int InpMaxPositions = 4;
input double InpRiskPerTrade = 50.0;
input double InpFixedLot = 0.0;
input bool InpDiagnosticMode = false;
input int sma_period = 233;
input int entry_pips = 15;
input int back_pips = 15;

const int ORDERS = 4;

SStrategyContext g_ctx;
int g_high_handle = INVALID_HANDLE;
int g_low_handle = INVALID_HANDLE;
bool g_uncertain = false;

// Batch state of the open signal (lost on reinitialization; then not managed).
int g_batch_dir = 0;
double g_batch_entry = 0.0;
double g_batch_extreme = 0.0;
double g_lvl89 = 0.0;
double g_lvl144 = 0.0;
double g_lvl233 = 0.0;
int g_stage = 0;
datetime g_batch_bar = 0;

int OnInit()
  {
   if(InpMaxPositions != ORDERS || InpFixedLot != 0.0 || !MathIsValidNumber(InpRiskPerTrade)
      || InpRiskPerTrade <= 0.0 || InpRiskPerTrade > 50.0
      || sma_period < 2 || sma_period > 1000 || entry_pips < 1 || entry_pips > 88
      || back_pips < 0 || back_pips > 88)
      return INIT_PARAMETERS_INCORRECT;
   if(!Context_Init(g_ctx, InpMagicNumber, _Symbol, _Period, InpMaxPositions, InpDiagnosticMode))
      return INIT_FAILED;
   g_high_handle = iMA(_Symbol, _Period, sma_period, 0, MODE_SMA, PRICE_HIGH);
   if(g_high_handle == INVALID_HANDLE)
      return INIT_FAILED;
   g_low_handle = iMA(_Symbol, _Period, sma_period, 0, MODE_SMA, PRICE_LOW);
   if(g_low_handle == INVALID_HANDLE)
      return INIT_FAILED;
   return INIT_SUCCEEDED;
  }

void OnDeinit(const int reason)
  {
   if(g_high_handle != INVALID_HANDLE)
      IndicatorRelease(g_high_handle);
   if(g_low_handle != INVALID_HANDLE)
      IndicatorRelease(g_low_handle);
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

void OnTick()
  {
   if(!Context_IsNewBar(g_ctx)) return;
   MqlTick tick;
   if(!SymbolInfoTick(_Symbol, tick) || tick.time <= 0 || !MathIsValidNumber(tick.bid) || !MathIsValidNumber(tick.ask) || tick.bid <= 0.0 || tick.ask < tick.bid)
      return;
   if(_Point <= 0.0) return;

   double up[];
   ArraySetAsSeries(up, true);
   if(CopyBuffer(g_high_handle, 0, 1, 2, up) != 2 || !MathIsValidNumber(up[0]) || !MathIsValidNumber(up[1]) || up[0] <= 0.0 || up[1] <= 0.0) return;
   double dn[];
   ArraySetAsSeries(dn, true);
   if(CopyBuffer(g_low_handle, 0, 1, 2, dn) != 2 || !MathIsValidNumber(dn[0]) || !MathIsValidNumber(dn[1]) || dn[0] <= 0.0 || dn[1] <= 0.0) return;
   MqlRates bars[];
   ArraySetAsSeries(bars, true);
   if(CopyRates(_Symbol, _Period, 1, 2, bars) != 2 || !MathIsValidNumber(bars[0].close) || !MathIsValidNumber(bars[1].close)
      || bars[0].close <= 0.0 || bars[1].close <= 0.0 || !MathIsValidNumber(bars[0].high) || !MathIsValidNumber(bars[0].low)) return;

   double pip = PipPoints() * _Point;
   double entry_off = entry_pips * pip;
   double up_entry = up[0] + entry_off;
   double dn_entry = dn[0] - entry_off;
   bool above_upper = bars[0].close > up_entry;
   bool below_lower = bars[0].close < dn_entry;
   bool cross_up = bars[1].close <= up[1] + entry_off && above_upper;
   bool cross_down = bars[1].close >= dn[1] - entry_off && below_lower;

   int own = 0, pending = 0;
   if(!Trade_ReadOwnBook(g_ctx, own, pending) || own > ORDERS) { g_uncertain = true; return; }
   bool held = own > 0;
   if(!held)
     {
      g_batch_dir = 0;
      g_stage = 0;
     }

   // Long batch geometry from the signal bar.
   double long_sl = OnGrid(dn[0] - back_pips * pip);
   double short_sl = OnGrid(up[0] + back_pips * pip);
   double long_tp[4];
   double short_tp[4];
   long_tp[0] = OnGrid(up[0] + 89 * pip);
   long_tp[1] = OnGrid(up[0] + 144 * pip);
   long_tp[2] = OnGrid(up[0] + 233 * pip);
   long_tp[3] = OnGrid(up[0] + 362 * pip);
   short_tp[0] = OnGrid(dn[0] - 89 * pip);
   short_tp[1] = OnGrid(dn[0] - 144 * pip);
   short_tp[2] = OnGrid(dn[0] - 233 * pip);
   short_tp[3] = OnGrid(dn[0] - 362 * pip);
   int long_orders = 0, short_orders = 0;
   for(int i = 0; i < ORDERS; i++)
     {
      if(long_tp[i] > tick.ask) long_orders++;
      if(short_tp[i] < tick.bid) short_orders++;
     }
   double long_dist = (tick.ask - long_sl) / _Point;
   double short_dist = (short_sl - tick.bid) / _Point;
   double per_order = InpRiskPerTrade / ORDERS;
   bool can_trade = !held && pending == 0 && !g_uncertain && !Trade_IsBlocked();
   bool long_setup = cross_up && long_orders > 0 && long_sl > 0.0 && long_sl < tick.bid && long_dist > 0.0;
   bool short_setup = cross_down && short_orders > 0 && short_sl > tick.ask && short_dist > 0.0;
   double lot = 0.0;
   if(can_trade && long_setup) lot = Risk_LotForCashRisk(g_ctx, per_order, long_dist);
   else if(can_trade && short_setup) lot = Risk_LotForCashRisk(g_ctx, per_order, short_dist);
   bool risk_ok = MathIsValidNumber(lot) && lot > 0.0;
   string signal = can_trade && long_setup && risk_ok ? "long" : (can_trade && short_setup && risk_ok ? "short" : "none");
   int orders = signal == "long" ? long_orders : (signal == "short" ? short_orders : 0);

   Signal_Log(g_ctx, "SIGNAL_EVAL", StringFormat("bar_time=%s;shift=1;signal=%s;own_count=%d;max_positions=%d;lot=%.8f;held=%d;above_upper=%d;below_lower=%d;cross_up=%d;cross_down=%d;long_setup=%d;short_setup=%d;can_long=%d;can_short=%d;risk_ok=%d;orders=%d;stage=%d", TimeToString(bars[0].time, TIME_DATE | TIME_SECONDS), signal, own, InpMaxPositions, signal == "none" ? 0.0 : lot, held ? 1 : 0, above_upper ? 1 : 0, below_lower ? 1 : 0, cross_up ? 1 : 0, cross_down ? 1 : 0, long_setup ? 1 : 0, short_setup ? 1 : 0, can_trade ? 1 : 0, can_trade ? 1 : 0, risk_ok ? 1 : 0, orders, g_stage));

   if(signal == "long")
     {
      g_batch_dir = 1;
      g_batch_entry = tick.ask;
      g_batch_extreme = tick.ask;
      g_lvl89 = long_tp[0];
      g_lvl144 = long_tp[1];
      g_lvl233 = long_tp[2];
      g_stage = 0;
      g_batch_bar = bars[0].time;
      for(int i = 0; i < ORDERS; i++)
        {
         if(long_tp[i] <= tick.ask) continue;
         if(!Trade_OpenLong(g_ctx, lot, long_sl, long_tp[i]))
            Signal_Log(g_ctx, "order_refused", StringFormat("side=long;index=%d;tp=%.10f", i, long_tp[i]));
        }
      return;
     }
   if(signal == "short")
     {
      g_batch_dir = -1;
      g_batch_entry = tick.bid;
      g_batch_extreme = tick.bid;
      g_lvl89 = short_tp[0];
      g_lvl144 = short_tp[1];
      g_lvl233 = short_tp[2];
      g_stage = 0;
      g_batch_bar = bars[0].time;
      for(int i = 0; i < ORDERS; i++)
        {
         if(short_tp[i] >= tick.bid) continue;
         if(!Trade_OpenShort(g_ctx, lot, short_sl, short_tp[i]))
            Signal_Log(g_ctx, "order_refused", StringFormat("side=short;index=%d;tp=%.10f", i, short_tp[i]));
        }
      return;
     }

   // Price-triggered stop progression for the open batch (closed bars after entry).
   if(!held || g_batch_dir == 0 || bars[0].time <= g_batch_bar) return;
   if(g_batch_dir > 0) g_batch_extreme = MathMax(g_batch_extreme, bars[0].high);
   else g_batch_extreme = MathMin(g_batch_extreme, bars[0].low);
   int target = 0;
   if(g_batch_dir > 0)
     {
      if(g_batch_extreme >= g_lvl233) target = 3;
      else if(g_batch_extreme >= g_lvl144) target = 2;
      else if(g_batch_extreme >= g_lvl89) target = 1;
     }
   else
     {
      if(g_batch_extreme <= g_lvl233) target = 3;
      else if(g_batch_extreme <= g_lvl144) target = 2;
      else if(g_batch_extreme <= g_lvl89) target = 1;
     }
   if(target == 0) return;
   double stop = target == 1 ? OnGrid(g_batch_entry) : (target == 2 ? g_lvl89 : g_lvl144);
   ulong tickets[4];
   int count = 0;
   STradeStopSnapshot snap;
   for(int i = 0; i < own && count < ORDERS; i++)
     {
      if(!Trade_ReadOwnStopAt(g_ctx, i, snap)) { g_uncertain = true; return; }
      bool tighter = g_batch_dir > 0 ? (stop > snap.sl && stop < tick.bid) : (stop < snap.sl && stop > tick.ask);
      if(tighter) tickets[count++] = snap.ticket;
     }
   bool all_done = true;
   for(int i = 0; i < count; i++)
     {
      if(!Trade_TightenOwnStopByTicket(g_ctx, tickets[i], stop))
        {
         all_done = false;
         Signal_Log(g_ctx, "stop_refused", StringFormat("ticket=%I64u;sl=%.10f;stage=%d", tickets[i], stop, target));
        }
     }
   if(all_done) g_stage = target;
  }
