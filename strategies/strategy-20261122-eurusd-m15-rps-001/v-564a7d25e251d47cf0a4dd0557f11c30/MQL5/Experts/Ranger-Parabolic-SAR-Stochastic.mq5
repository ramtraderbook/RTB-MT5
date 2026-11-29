#property strict
#include "../Include/RTB/StrategyContext.mqh"
#include "../Include/RTB/PositionOwnership.mqh"
#include "../Include/RTB/RiskSizing.mqh"
#include "../Include/RTB/TradeManagement.mqh"
#include "../Include/RTB/SignalLogger.mqh"

// Ranger: Stochastic(5,5,5) zone crossing confirmed by Parabolic SAR side.
// RTB_DEPENDENCY iSAR PERIOD_CURRENT g_sar 0 1 50
// RTB_DEPENDENCY iSAR_prev PERIOD_CURRENT g_sar 0 2 50
// RTB_DEPENDENCY iStochastic PERIOD_CURRENT g_stoch 0 1 30
// RTB_DEPENDENCY iStochastic_prev PERIOD_CURRENT g_stoch 0 2 30
// RTB_DEPENDENCY iStochastic_sig PERIOD_CURRENT g_stoch 1 1 30
// RTB_DEPENDENCY iStochastic_sig_prev PERIOD_CURRENT g_stoch 1 2 30

input long InpMagicNumber = 2026112201;
input int InpMaxPositions = 1;
input double InpRiskPerTrade = 50.0;
input double InpFixedLot = 0.0;
input bool InpDiagnosticMode = false;
input double tp_mult = 2.5;
input int swing_bars = 10;
input int sl_cap_pips = 20;
input int trail_pips = 20;

SStrategyContext g_ctx;
int g_sar = INVALID_HANDLE;
int g_stoch = INVALID_HANDLE;
bool g_uncertain = false;

int OnInit()
  {
   if(InpMaxPositions != 1 || InpFixedLot != 0.0 || !MathIsValidNumber(InpRiskPerTrade) || InpRiskPerTrade <= 0.0 || InpRiskPerTrade > 50.0 || !MathIsValidNumber(tp_mult) || tp_mult <= 0.0 || swing_bars < 1 || swing_bars > 500 || sl_cap_pips < 1 || trail_pips < 1)
      return INIT_PARAMETERS_INCORRECT;
   if(!Context_Init(g_ctx, InpMagicNumber, _Symbol, _Period, InpMaxPositions, InpDiagnosticMode)) return INIT_FAILED;
   g_sar = iSAR(_Symbol, _Period, 0.04, 0.1);
   if(g_sar == INVALID_HANDLE) return INIT_FAILED;
   g_stoch = iStochastic(_Symbol, _Period, 5, 5, 5, MODE_SMA, STO_LOWHIGH);
   if(g_stoch == INVALID_HANDLE) return INIT_FAILED;
   return INIT_SUCCEEDED;
  }

void OnDeinit(const int reason)
  {
   if(g_sar != INVALID_HANDLE) IndicatorRelease(g_sar);
   if(g_stoch != INVALID_HANDLE) IndicatorRelease(g_stoch);
  }

double OnGrid(const double price)
  {
   double tick_size = SymbolInfoDouble(_Symbol, SYMBOL_TRADE_TICK_SIZE);
   if(!MathIsValidNumber(tick_size) || tick_size <= 0.0) tick_size = _Point;
   return NormalizeDouble(MathRound(price / tick_size) * tick_size, _Digits);
  }

bool Valid(const double &values[])
  {
   for(int i = 0; i < 2; i++)
      if(!MathIsValidNumber(values[i]) || values[i] == EMPTY_VALUE) return false;
   return true;
  }

void OnTick()
  {
   MqlTick tick;
   if(!SymbolInfoTick(_Symbol, tick) || tick.time <= 0 || !MathIsValidNumber(tick.bid) || !MathIsValidNumber(tick.ask) || tick.bid <= 0.0 || tick.ask < tick.bid || _Point <= 0.0) return;
   double pip = (_Digits == 3 || _Digits == 5) ? 10.0 * _Point : _Point;
   int own = 0, pending = 0;
   if(!Trade_ReadOwnBook(g_ctx, own, pending) || own > 1 || pending != 0) { g_uncertain = true; return; }
   bool held_long = false, held_short = false;
   if(own == 1)
     {
      STradeStopSnapshot snap;
      if(!Trade_ReadOwnStopAt(g_ctx, 0, snap)) { g_uncertain = true; return; }
      held_long = snap.side == POSITION_TYPE_BUY;
      held_short = snap.side == POSITION_TYPE_SELL;
      if(!held_long && !held_short) { g_uncertain = true; return; }
      if(held_long)
        {
         double trail_sl = OnGrid(tick.bid - trail_pips * pip);
         if(trail_sl >= snap.sl + pip && trail_sl < tick.bid)
           {
            if(!Trade_TightenOwnStopByTicket(g_ctx, snap.ticket, trail_sl)) Signal_Log(g_ctx, "trail_refused", "side=long");
           }
        }
      else
        {
         double trail_sl = OnGrid(tick.ask + trail_pips * pip);
         if(trail_sl <= snap.sl - pip && trail_sl > tick.ask)
           {
            if(!Trade_TightenOwnStopByTicket(g_ctx, snap.ticket, trail_sl)) Signal_Log(g_ctx, "trail_refused", "side=short");
           }
        }
     }
   if(!Context_IsNewBar(g_ctx)) return;
   double sar[], stoch_main[], stoch_sig[];
   ArraySetAsSeries(sar, true); ArraySetAsSeries(stoch_main, true); ArraySetAsSeries(stoch_sig, true);
   if(CopyBuffer(g_sar, 0, 1, 2, sar) != 2 || CopyBuffer(g_stoch, 0, 1, 2, stoch_main) != 2 || CopyBuffer(g_stoch, 1, 1, 2, stoch_sig) != 2) return;
   if(!Valid(sar) || !Valid(stoch_main) || !Valid(stoch_sig)) return;
   int lookback = swing_bars < 2 ? 2 : swing_bars;
   MqlRates bars[];
   ArraySetAsSeries(bars, true);
   if(CopyRates(_Symbol, _Period, 1, lookback, bars) != lookback) return;
   bool sar_below_1 = sar[0] < bars[0].low;
   bool sar_above_1 = sar[0] > bars[0].high;
   bool sar_below_2 = sar[1] < bars[1].low;
   bool sar_above_2 = sar[1] > bars[1].high;
   bool sar_gap = (sar_below_1 && sar_above_2) || (sar_above_1 && sar_below_2);
   bool cross_up = stoch_main[1] <= stoch_sig[1] && stoch_main[0] > stoch_sig[0];
   bool cross_down = stoch_main[1] >= stoch_sig[1] && stoch_main[0] < stoch_sig[0];
   bool long_setup = cross_up && stoch_main[1] < 25.0 && stoch_sig[1] < 25.0 && stoch_main[0] > stoch_main[1] && sar_below_1 && sar_below_2 && !sar_gap;
   bool short_setup = cross_down && stoch_main[1] > 75.0 && stoch_sig[1] > 75.0 && stoch_main[0] < stoch_main[1] && sar_above_1 && sar_above_2 && !sar_gap;
   bool exit_requested = (held_long && (stoch_main[0] >= 75.0 || sar_above_1)) || (held_short && (stoch_main[0] <= 25.0 || sar_below_1));
   bool exited = false;
   if(exit_requested)
     {
      if(Trade_CloseAllOwn(g_ctx) < 1) Signal_Log(g_ctx, "close_refused", "reason=opposite_condition");
      int after = 0, after_pending = 0;
      if(!Trade_ReadOwnBook(g_ctx, after, after_pending) || after != 0 || after_pending != 0) { g_uncertain = true; return; }
      own = 0; held_long = false; held_short = false; exited = true;
     }
   double swing_low = bars[0].low;
   double swing_high = bars[0].high;
   for(int i = 1; i < swing_bars && i < lookback; i++)
     {
      if(bars[i].low < swing_low) swing_low = bars[i].low;
      if(bars[i].high > swing_high) swing_high = bars[i].high;
     }
   double cap = sl_cap_pips * pip;
   double long_raw = tick.ask - swing_low;
   double short_raw = swing_high - tick.bid;
   double long_sl = OnGrid((long_raw <= 0.0 || long_raw > cap) ? tick.ask - cap : swing_low);
   double short_sl = OnGrid((short_raw <= 0.0 || short_raw > cap) ? tick.bid + cap : swing_high);
   double long_dist = tick.ask - long_sl;
   double short_dist = short_sl - tick.bid;
   bool can_trade = !g_uncertain && !Trade_IsBlocked();
   bool want_long = long_setup && can_trade && own == 0 && long_sl > 0.0 && long_sl < tick.bid && long_dist > 0.0;
   bool want_short = short_setup && can_trade && own == 0 && short_sl > tick.ask && short_dist > 0.0;
   double lot = want_long ? Risk_LotForCashRisk(g_ctx, InpRiskPerTrade, long_dist / _Point) : (want_short ? Risk_LotForCashRisk(g_ctx, InpRiskPerTrade, short_dist / _Point) : 0.0);
   bool risk_ok = MathIsValidNumber(lot) && lot > 0.0;
   string signal = want_long && risk_ok ? "long" : (want_short && risk_ok ? "short" : "none");
   bool long_ready = signal == "long";
   bool short_ready = signal == "short";
   bool setup_blocked = !long_setup && !short_setup;
   Signal_Log(g_ctx, "SIGNAL_EVAL", StringFormat("bar_time=%s;shift=1;signal=%s;own_count=%d;max_positions=%d;lot=%.8f;long_ready=%d;short_ready=%d;can_trade=%d;risk_ok=%d;setup_blocked=%d;sar_gap=%d;exit=%d;exit_requested=%d", TimeToString(bars[0].time, TIME_DATE | TIME_SECONDS), signal, own, InpMaxPositions, signal == "none" ? 0.0 : lot, long_ready ? 1 : 0, short_ready ? 1 : 0, can_trade ? 1 : 0, risk_ok ? 1 : 0, setup_blocked ? 1 : 0, sar_gap ? 1 : 0, exited ? 1 : 0, exit_requested ? 1 : 0));
   if(signal == "long")
     {
      double tp = OnGrid(tick.ask + tp_mult * long_dist);
      if(!Trade_OpenLong(g_ctx, lot, long_sl, tp)) Signal_Log(g_ctx, "entry_refused", "side=long");
      return;
     }
   if(signal == "short")
     {
      double tp = OnGrid(tick.bid - tp_mult * short_dist);
      if(!Trade_OpenShort(g_ctx, lot, short_sl, tp)) Signal_Log(g_ctx, "entry_refused", "side=short");
      return;
     }
  }
