#property strict
#include "../Include/RTB/StrategyContext.mqh"
#include "../Include/RTB/PositionOwnership.mqh"
#include "../Include/RTB/RiskSizing.mqh"
#include "../Include/RTB/TradeManagement.mqh"
#include "../Include/RTB/SignalLogger.mqh"

// CSBB revision 1: chart-relative, closed-bar setups and next-bar execution.
// RTB_DEPENDENCY CCI PERIOD_CURRENT g_cci 0 1 120
// RTB_DEPENDENCY Stochastic PERIOD_CURRENT g_stoch 0 1 20
// RTB_DEPENDENCY Bears PERIOD_CURRENT g_bears 0 1 13
// RTB_DEPENDENCY Bulls PERIOD_CURRENT g_bulls 0 1 13
// RTB_DEPENDENCY CCI_prev PERIOD_CURRENT g_cci 0 2 120
// RTB_DEPENDENCY Stochastic_main_prev PERIOD_CURRENT g_stoch 0 2 20
// RTB_DEPENDENCY Stochastic_main_prev2 PERIOD_CURRENT g_stoch 0 3 20
// RTB_DEPENDENCY Stochastic_signal PERIOD_CURRENT g_stoch 1 1 20
// RTB_DEPENDENCY Stochastic_signal_prev PERIOD_CURRENT g_stoch 1 2 20
// RTB_DEPENDENCY Bears_prev PERIOD_CURRENT g_bears 0 2 13
// RTB_DEPENDENCY Bulls_prev PERIOD_CURRENT g_bulls 0 2 13
input long InpMagicNumber = 2026111702;
input int InpMaxPositions = 1;
input double InpRiskPerTrade = 50.0;
input double InpFixedLot = 0.0;
input bool InpDiagnosticMode = false;
input double tp_pips = 80.0;
input double be_trigger_pips = 30.0;
input double sl_pips = 20.0;
input int cci_period = 120;
input int stoch_k = 10;
input int stoch_d = 3;
input int stoch_slowing = 6;
input int bears_period = 13;
input int bulls_period = 13;
input double cci_level = 100.0;
input double stoch_upper = 80.0;
input double stoch_lower = 20.0;
SStrategyContext g_ctx;
int g_cci = INVALID_HANDLE;
int g_stoch = INVALID_HANDLE;
int g_bears = INVALID_HANDLE;
int g_bulls = INVALID_HANDLE;
bool g_uncertain = false;

int OnInit()
  {
   if(InpMaxPositions != 1 || InpFixedLot != 0.0 || !MathIsValidNumber(InpRiskPerTrade) || InpRiskPerTrade <= 0 || InpRiskPerTrade > 50 || !MathIsValidNumber(tp_pips) || !MathIsValidNumber(sl_pips) || sl_pips <= 0 || !MathIsValidNumber(be_trigger_pips) || be_trigger_pips <= 0 || cci_period < 1 || stoch_k < 1 || stoch_d < 1 || stoch_slowing < 1 || bears_period < 1 || bulls_period < 1 || !MathIsValidNumber(cci_level) || cci_level <= 0 || !MathIsValidNumber(stoch_lower) || !MathIsValidNumber(stoch_upper) || stoch_lower < 0 || stoch_upper > 100 || stoch_lower >= stoch_upper)
      return INIT_PARAMETERS_INCORRECT;
   if(!Context_Init(g_ctx, InpMagicNumber, _Symbol, _Period, InpMaxPositions, InpDiagnosticMode)) return INIT_FAILED;
   g_cci = iCCI(_Symbol, _Period, cci_period, PRICE_TYPICAL);
   if(g_cci == INVALID_HANDLE) return INIT_FAILED;
   g_stoch = iStochastic(_Symbol, _Period, stoch_k, stoch_d, stoch_slowing, MODE_SMA, STO_LOWHIGH);
   if(g_stoch == INVALID_HANDLE) return INIT_FAILED;
   g_bears = iBearsPower(_Symbol, _Period, bears_period);
   if(g_bears == INVALID_HANDLE) return INIT_FAILED;
   g_bulls = iBullsPower(_Symbol, _Period, bulls_period);
   if(g_bulls == INVALID_HANDLE) return INIT_FAILED;
   return INIT_SUCCEEDED;
  }
void OnDeinit(const int reason)
  {
   if(g_cci != INVALID_HANDLE) IndicatorRelease(g_cci);
   if(g_stoch != INVALID_HANDLE) IndicatorRelease(g_stoch);
   if(g_bears != INVALID_HANDLE) IndicatorRelease(g_bears);
   if(g_bulls != INVALID_HANDLE) IndicatorRelease(g_bulls);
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
      bool reached = side == 1 ? tick.bid-snap.opened >= be_trigger_pips*pip : snap.opened-tick.ask >= be_trigger_pips*pip;
      bool tighter = side == 1 ? be > snap.sl : be < snap.sl;
      if(reached && snap.sl > 0 && tighter)
         if(!Trade_TightenOwnStop(g_ctx,be)) Signal_Log(g_ctx,"be_refused","");
     }
   if(!new_bar) return;
   double cci[], main[], signal_line[], bears[], bulls[];
   ArraySetAsSeries(cci,true); ArraySetAsSeries(main,true); ArraySetAsSeries(signal_line,true); ArraySetAsSeries(bears,true); ArraySetAsSeries(bulls,true);
   if(CopyBuffer(g_cci,0,1,2,cci)!=2 || CopyBuffer(g_stoch,0,1,3,main)!=3 || CopyBuffer(g_stoch,1,1,2,signal_line)!=2 || CopyBuffer(g_bears,0,1,2,bears)!=2 || CopyBuffer(g_bulls,0,1,2,bulls)!=2) return;
   if(!Valid(cci,2) || !Valid(main,3) || !Valid(signal_line,2) || !Valid(bears,2) || !Valid(bulls,2)) return;
   MqlRates bars[]; ArraySetAsSeries(bars,true);
   if(CopyRates(_Symbol,_Period,1,1,bars)!=1) return;
   bool long_now = cci[0] > cci_level && main[0] > main[1] && main[0] < stoch_upper && main[0] > signal_line[0] && bulls[0] > 0;
   bool long_prev = cci[1] > cci_level && main[1] > main[2] && main[1] < stoch_upper && main[1] > signal_line[1] && bulls[1] > 0;
   bool short_now = cci[0] < -cci_level && main[0] < main[1] && main[0] > stoch_lower && main[0] < signal_line[0] && bears[0] < 0;
   bool short_prev = cci[1] < -cci_level && main[1] < main[2] && main[1] > stoch_lower && main[1] < signal_line[1] && bears[1] < 0;
   bool long_setup = long_now && !long_prev;
   bool short_setup = short_now && !short_prev;
   bool exit_requested = (side == 1 && short_setup) || (side == -1 && long_setup);
   bool exited = false;
   if(exit_requested)
     {
      if(Trade_CloseAllOwn(g_ctx) < 1) Signal_Log(g_ctx,"close_refused","");
      int after=0, after_pending=0;
      if(!Trade_ReadOwnBook(g_ctx,after,after_pending)) { g_uncertain=true; return; }
      if(after != 0 || after_pending != 0) return;
      own=0; exited=true;
     }
   double spread = tick.ask-tick.bid;
   double long_sl = OnGrid(tick.ask-sl_pips*pip-spread);
   double short_sl = OnGrid(tick.bid+sl_pips*pip+spread);
   double long_tp = tp_pips <= 0 ? 0 : OnGrid(tick.ask+tp_pips*pip);
   double short_tp = tp_pips <= 0 ? 0 : OnGrid(tick.bid-tp_pips*pip);
   bool can_trade = !g_uncertain && !Trade_IsBlocked() && own == 0;
   double lot=0;
   if(can_trade && long_setup && long_sl > 0 && long_sl < tick.ask && (tp_pips <= 0 || long_tp > tick.ask))
      lot=Risk_LotForCashRisk(g_ctx,InpRiskPerTrade,(tick.ask-long_sl)/_Point);
   else if(can_trade && short_setup && short_sl > tick.bid && (tp_pips <= 0 || (short_tp > 0 && short_tp < tick.bid)))
      lot=Risk_LotForCashRisk(g_ctx,InpRiskPerTrade,(short_sl-tick.bid)/_Point);
   bool risk_ok = MathIsValidNumber(lot) && lot > 0;
   string signal = long_setup && can_trade && risk_ok ? "long" : (short_setup && can_trade && risk_ok ? "short" : "none");
   Signal_Log(g_ctx,"SIGNAL_EVAL",StringFormat("bar_time=%s;shift=1;signal=%s;own_count=%d;max_positions=%d;lot=%.8f;long_setup=%d;short_setup=%d;can_trade=%d;risk_ok=%d;stoch_overbought=%d;cci_below=%d;bears_block=%d;exit=%d;exit_requested=%d",TimeToString(bars[0].time,TIME_DATE | TIME_SECONDS),signal,own,InpMaxPositions,signal == "none" ? 0.0 : lot,long_setup ? 1 : 0,short_setup ? 1 : 0,can_trade ? 1 : 0,risk_ok ? 1 : 0,main[0]>=stoch_upper ? 1 : 0,cci[0]<=cci_level ? 1 : 0,bears[0]>=0 ? 1 : 0,exited ? 1 : 0,exit_requested ? 1 : 0));
   if(signal == "long") { if(!Trade_OpenLong(g_ctx,lot,long_sl,long_tp)) Signal_Log(g_ctx,"order_refused","side=long"); }
   else if(signal == "short") { if(!Trade_OpenShort(g_ctx,lot,short_sl,short_tp)) Signal_Log(g_ctx,"order_refused","side=short"); }
  }
