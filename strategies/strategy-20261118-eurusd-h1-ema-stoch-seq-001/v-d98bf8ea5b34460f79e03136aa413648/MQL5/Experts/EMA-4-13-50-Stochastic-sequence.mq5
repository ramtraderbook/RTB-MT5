#property strict
#include "../Include/RTB/StrategyContext.mqh"
#include "../Include/RTB/PositionOwnership.mqh"
#include "../Include/RTB/RiskSizing.mqh"
#include "../Include/RTB/TradeManagement.mqh"
#include "../Include/RTB/SignalLogger.mqh"

// EMA 4/13/50 + Stochastic sequence revision 1: chart-relative, closed-bar setups, next-bar execution.
// RTB_DEPENDENCY EMA_fast PERIOD_CURRENT g_ema_fast 0 1 4
// RTB_DEPENDENCY EMA_fast_prev PERIOD_CURRENT g_ema_fast 0 2 4
// RTB_DEPENDENCY EMA_mid PERIOD_CURRENT g_ema_mid 0 1 13
// RTB_DEPENDENCY EMA_mid_prev PERIOD_CURRENT g_ema_mid 0 2 13
// RTB_DEPENDENCY EMA_slow PERIOD_CURRENT g_ema_slow 0 1 50
// RTB_DEPENDENCY EMA_slow_prev PERIOD_CURRENT g_ema_slow 0 2 50
// RTB_DEPENDENCY Stochastic_main PERIOD_CURRENT g_stoch 0 1 26
// RTB_DEPENDENCY Stochastic_main_prev PERIOD_CURRENT g_stoch 0 2 26
// RTB_DEPENDENCY Stochastic_signal PERIOD_CURRENT g_stoch 1 1 26
// RTB_DEPENDENCY Stochastic_signal_prev PERIOD_CURRENT g_stoch 1 2 26
input long InpMagicNumber = 2026111801;
input int InpMaxPositions = 1;
input double InpRiskPerTrade = 50.0;
input double InpFixedLot = 0.0;
input bool InpDiagnosticMode = false;
input double sl_min_pips = 40.0;
input double exit_level = 70.0;
input double be_pips = 50.0;
input int ema_fast = 4;
input int ema_mid = 13;
input int ema_slow = 50;
input int stoch_k = 12;
input int stoch_d = 9;
input int stoch_slowing = 5;
input int seq_window = 10;
input int stoch_lookback = 5;
input double oversold = 20.0;
input double overbought = 80.0;
SStrategyContext g_ctx;
int g_ema_fast = INVALID_HANDLE;
int g_ema_mid = INVALID_HANDLE;
int g_ema_slow = INVALID_HANDLE;
int g_stoch = INVALID_HANDLE;
bool g_uncertain = false;
int g_long_age = -1;
int g_short_age = -1;
bool g_long_trig = false;
bool g_short_trig = false;
int g_os_age = -1;
int g_ob_age = -1;

int OnInit()
  {
   if(InpMaxPositions != 1 || InpFixedLot != 0.0 || !MathIsValidNumber(InpRiskPerTrade) || InpRiskPerTrade <= 0 || InpRiskPerTrade > 50 || !MathIsValidNumber(sl_min_pips) || sl_min_pips <= 0 || !MathIsValidNumber(be_pips) || be_pips <= 0 || !MathIsValidNumber(exit_level) || exit_level <= 50 || exit_level >= 100 || ema_fast < 1 || ema_mid < 1 || ema_slow < 1 || stoch_k < 1 || stoch_d < 1 || stoch_slowing < 1 || seq_window < 0 || stoch_lookback < 2 || !MathIsValidNumber(oversold) || !MathIsValidNumber(overbought) || oversold < 0 || overbought > 100 || oversold >= overbought)
      return INIT_PARAMETERS_INCORRECT;
   if(!Context_Init(g_ctx, InpMagicNumber, _Symbol, _Period, InpMaxPositions, InpDiagnosticMode)) return INIT_FAILED;
   g_ema_fast = iMA(_Symbol, _Period, ema_fast, 0, MODE_EMA, PRICE_CLOSE);
   if(g_ema_fast == INVALID_HANDLE) return INIT_FAILED;
   g_ema_mid = iMA(_Symbol, _Period, ema_mid, 0, MODE_EMA, PRICE_CLOSE);
   if(g_ema_mid == INVALID_HANDLE) return INIT_FAILED;
   g_ema_slow = iMA(_Symbol, _Period, ema_slow, 0, MODE_EMA, PRICE_CLOSE);
   if(g_ema_slow == INVALID_HANDLE) return INIT_FAILED;
   g_stoch = iStochastic(_Symbol, _Period, stoch_k, stoch_d, stoch_slowing, MODE_SMA, STO_CLOSECLOSE);
   if(g_stoch == INVALID_HANDLE) return INIT_FAILED;
   return INIT_SUCCEEDED;
  }
void OnDeinit(const int reason)
  {
   if(g_ema_fast != INVALID_HANDLE) IndicatorRelease(g_ema_fast);
   if(g_ema_mid != INVALID_HANDLE) IndicatorRelease(g_ema_mid);
   if(g_ema_slow != INVALID_HANDLE) IndicatorRelease(g_ema_slow);
   if(g_stoch != INVALID_HANDLE) IndicatorRelease(g_stoch);
  }
double OnGrid(const double price)
  {
   double step = SymbolInfoDouble(_Symbol, SYMBOL_TRADE_TICK_SIZE);
   if(!MathIsValidNumber(step) || step <= 0) step = _Point;
   return NormalizeDouble(MathRound(price / step) * step, _Digits);
  }
bool Valid(const double &values[], const int count)
  {
   for(int i=0; i<count; i++)
      if(!MathIsValidNumber(values[i]) || values[i] == EMPTY_VALUE) return false;
   return true;
  }
void OnTick()
  {
   MqlTick tick;
   if(!SymbolInfoTick(_Symbol,tick) || tick.time <= 0 || !MathIsValidNumber(tick.bid) || !MathIsValidNumber(tick.ask) || tick.bid <= 0 || tick.ask < tick.bid || _Point <= 0) return;
   double pip = (_Digits == 3 || _Digits == 5) ? 10.0 * _Point : _Point;
   bool new_bar = Context_IsNewBar(g_ctx);
   int own=0, pending=0, side=0;
   if(!Trade_ReadOwnBook(g_ctx,own,pending) || own > 1 || pending != 0) { g_uncertain=true; return; }
   if(own == 1)
     {
      STradeStopSnapshot snap;
      if(!Trade_ReadOwnStopAt(g_ctx,0,snap)) { g_uncertain=true; return; }
      side = snap.side == POSITION_TYPE_BUY ? 1 : (snap.side == POSITION_TYPE_SELL ? -1 : 0);
      if(side == 0) { g_uncertain=true; return; }
      double be = OnGrid(snap.opened);
      bool reached = side == 1 ? tick.bid-snap.opened >= be_pips*pip : snap.opened-tick.ask >= be_pips*pip;
      bool tighter = side == 1 ? be > snap.sl : be < snap.sl;
      if(reached && snap.sl > 0 && tighter)
         if(!Trade_TightenOwnStop(g_ctx,be)) Signal_Log(g_ctx,"be_refused","reason=breakeven");
     }
   if(!new_bar) return;
   double fast[], mid[], slow[], main[], signal_line[];
   ArraySetAsSeries(fast,true); ArraySetAsSeries(mid,true); ArraySetAsSeries(slow,true); ArraySetAsSeries(main,true); ArraySetAsSeries(signal_line,true);
   if(CopyBuffer(g_ema_fast,0,1,2,fast)!=2 || CopyBuffer(g_ema_mid,0,1,2,mid)!=2 || CopyBuffer(g_ema_slow,0,1,2,slow)!=2 || CopyBuffer(g_stoch,0,1,2,main)!=2 || CopyBuffer(g_stoch,1,1,2,signal_line)!=2) return;
   if(!Valid(fast,2) || !Valid(mid,2) || !Valid(slow,2) || !Valid(main,2) || !Valid(signal_line,2)) return;
   MqlRates bars[]; ArraySetAsSeries(bars,true);
   if(CopyRates(_Symbol,_Period,1,1,bars)!=1) return;
   // Sequence state: arm on the fast EMA cross, trigger on the mid EMA cross within seq_window bars.
   bool fast_up = fast[1] <= slow[1] && fast[0] > slow[0];
   bool fast_dn = fast[1] >= slow[1] && fast[0] < slow[0];
   bool mid_up = mid[1] <= slow[1] && mid[0] > slow[0];
   bool mid_dn = mid[1] >= slow[1] && mid[0] < slow[0];
   if(fast_up) { g_long_age = 0; g_long_trig = false; }
   else if(g_long_age >= 0) g_long_age++;
   if(fast_dn) { g_long_age = -1; g_long_trig = false; }
   if(g_long_age > seq_window) { g_long_age = -1; g_long_trig = false; }
   if(g_long_age >= 0 && mid_up) g_long_trig = true;
   if(g_long_trig && mid_dn) { g_long_age = -1; g_long_trig = false; }
   if(fast_dn) { g_short_age = 0; g_short_trig = false; }
   else if(g_short_age >= 0) g_short_age++;
   if(fast_up) { g_short_age = -1; g_short_trig = false; }
   if(g_short_age > seq_window) { g_short_age = -1; g_short_trig = false; }
   if(g_short_age >= 0 && mid_dn) g_short_trig = true;
   if(g_short_trig && mid_up) { g_short_age = -1; g_short_trig = false; }
   // Oscillator zone memory: bars since %K last closed inside the oversold / overbought zone.
   if(main[0] < oversold) g_os_age = 0; else if(g_os_age >= 0) g_os_age++;
   if(main[0] > overbought) g_ob_age = 0; else if(g_ob_age >= 0) g_ob_age++;
   bool from_oversold = g_os_age >= 1 && g_os_age <= stoch_lookback-1 && main[0] > oversold && main[0] > main[1];
   bool from_overbought = g_ob_age >= 1 && g_ob_age <= stoch_lookback-1 && main[0] < overbought && main[0] < main[1];
   bool long_seq = g_long_age >= 0 && g_long_trig;
   bool short_seq = g_short_age >= 0 && g_short_trig;
   bool long_ready = long_seq && from_oversold && main[0] > signal_line[0];
   bool short_ready = short_seq && from_overbought && main[0] < signal_line[0];
   bool long_kd_block = long_seq && from_oversold && main[0] <= signal_line[0];
   bool long_untriggered = g_long_age >= 0 && !g_long_trig;
   // Trailing along the slow EMA once the stop is at or beyond breakeven (tighten only).
   if(side != 0)
     {
      STradeStopSnapshot trail;
      if(!Trade_ReadOwnStopAt(g_ctx,0,trail)) { g_uncertain=true; return; }
      double line = OnGrid(slow[0]);
      bool at_be = side == 1 ? trail.sl >= OnGrid(trail.opened) : (trail.sl > 0 && trail.sl <= OnGrid(trail.opened));
      bool better = side == 1 ? (line > trail.sl && line < tick.bid) : (line < trail.sl && line > tick.ask);
      if(at_be && better)
         if(!Trade_TightenOwnStop(g_ctx,line)) Signal_Log(g_ctx,"trail_refused","reason=ema_slow");
     }
   bool long_exit = main[1] >= signal_line[1] && main[0] < signal_line[0] && main[0] > exit_level;
   bool short_exit = main[1] <= signal_line[1] && main[0] > signal_line[0] && main[0] < 100.0-exit_level;
   bool exit_requested = (side == 1 && long_exit) || (side == -1 && short_exit);
   bool exited = false;
   if(exit_requested)
     {
      if(Trade_CloseAllOwn(g_ctx) < 1) Signal_Log(g_ctx,"close_refused","reason=stochastic_exit");
      int after=0, after_pending=0;
      if(!Trade_ReadOwnBook(g_ctx,after,after_pending)) { g_uncertain=true; return; }
      if(after != 0 || after_pending != 0) return;
      own=0; exited=true;
     }
   double long_sl = OnGrid(tick.ask-sl_min_pips*pip);
   if(slow[0] < long_sl) long_sl = OnGrid(slow[0]);
   double short_sl = OnGrid(tick.bid+sl_min_pips*pip);
   if(slow[0] > short_sl) short_sl = OnGrid(slow[0]);
   bool can_trade = !g_uncertain && !Trade_IsBlocked() && own == 0;
   double lot=0;
   if(can_trade && long_ready && long_sl > 0 && long_sl < tick.ask)
      lot=Risk_LotForCashRisk(g_ctx,InpRiskPerTrade,(tick.ask-long_sl)/_Point);
   else if(can_trade && short_ready && short_sl > tick.bid)
      lot=Risk_LotForCashRisk(g_ctx,InpRiskPerTrade,(short_sl-tick.bid)/_Point);
   bool risk_ok = MathIsValidNumber(lot) && lot > 0;
   string signal = long_ready && can_trade && risk_ok ? "long" : (short_ready && can_trade && risk_ok ? "short" : "none");
   Signal_Log(g_ctx,"SIGNAL_EVAL",StringFormat("bar_time=%s;shift=1;signal=%s;own_count=%d;max_positions=%d;lot=%.8f;long_ready=%d;short_ready=%d;can_trade=%d;risk_ok=%d;long_kd_block=%d;long_untriggered=%d;exit=%d;exit_requested=%d",TimeToString(bars[0].time,TIME_DATE | TIME_SECONDS),signal,own,InpMaxPositions,signal == "none" ? 0.0 : lot,long_ready ? 1 : 0,short_ready ? 1 : 0,can_trade ? 1 : 0,risk_ok ? 1 : 0,long_kd_block ? 1 : 0,long_untriggered ? 1 : 0,exited ? 1 : 0,exit_requested ? 1 : 0));
   if(signal == "long")
     {
      if(!Trade_OpenLong(g_ctx,lot,long_sl,0)) Signal_Log(g_ctx,"order_refused","side=long");
      else { g_long_age = -1; g_long_trig = false; }
     }
   else if(signal == "short")
     {
      if(!Trade_OpenShort(g_ctx,lot,short_sl,0)) Signal_Log(g_ctx,"order_refused","side=short");
      else { g_short_age = -1; g_short_trig = false; }
     }
  }
