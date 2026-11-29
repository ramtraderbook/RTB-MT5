#property strict
#include "../Include/RTB/StrategyContext.mqh"
#include "../Include/RTB/PositionOwnership.mqh"
#include "../Include/RTB/RiskSizing.mqh"
#include "../Include/RTB/TradeManagement.mqh"
#include "../Include/RTB/SignalLogger.mqh"

// Double MACD + SMA60 revision 3 (double-macd-sma60): chart-relative, closed-bar fresh signals, next-bar execution.
// Rev3: rev2 without the SMA exit margin, plus an SMA slope filter over slope_bars bars; SL = sl_atr x ATR.
// RTB_DEPENDENCY MACD_senior_main PERIOD_CURRENT g_senior 0 1 60
// RTB_DEPENDENCY MACD_senior_main_prev PERIOD_CURRENT g_senior 0 2 60
// RTB_DEPENDENCY MACD_senior_signal PERIOD_CURRENT g_senior 1 1 90
// RTB_DEPENDENCY MACD_senior_signal_prev PERIOD_CURRENT g_senior 1 2 90
// RTB_DEPENDENCY MACD_junior_main PERIOD_CURRENT g_junior 0 1 12
// RTB_DEPENDENCY MACD_junior_main_prev PERIOD_CURRENT g_junior 0 2 12
// RTB_DEPENDENCY MACD_junior_main_prev2 PERIOD_CURRENT g_junior 0 3 12
// RTB_DEPENDENCY SMA_trend PERIOD_CURRENT g_sma 0 1 60
// RTB_DEPENDENCY SMA_trend_prev PERIOD_CURRENT g_sma 0 2 60
// RTB_DEPENDENCY SMA_trend_ref PERIOD_CURRENT g_sma 0 6 60
// RTB_DEPENDENCY SMA_trend_ref_prev PERIOD_CURRENT g_sma 0 7 60
// RTB_DEPENDENCY ATR_band PERIOD_CURRENT g_atr 0 1 14
// RTB_DEPENDENCY ATR_band_prev PERIOD_CURRENT g_atr 0 2 14
input long InpMagicNumber = 2026111904;
input int InpMaxPositions = 1;
input double InpRiskPerTrade = 50.0;
input double InpFixedLot = 0.0;
input bool InpDiagnosticMode = false;
input double sl_atr = 2.0;
input int slope_bars = 5;
input double near_band_atr = 0.10;
input int senior_fast = 30;
input int senior_slow = 60;
input int senior_signal = 30;
input int junior_fast = 6;
input int junior_slow = 12;
input int junior_signal = 5;
input int sma_period = 60;
input int atr_period = 14;
SStrategyContext g_ctx;
int g_senior = INVALID_HANDLE;
int g_junior = INVALID_HANDLE;
int g_sma = INVALID_HANDLE;
int g_atr = INVALID_HANDLE;
bool g_uncertain = false;

int OnInit()
  {
   if(InpMaxPositions != 1 || InpFixedLot != 0.0 || !MathIsValidNumber(InpRiskPerTrade) || InpRiskPerTrade <= 0 || InpRiskPerTrade > 50 || !MathIsValidNumber(sl_atr) || sl_atr <= 0 || slope_bars < 1 || slope_bars > 200 || !MathIsValidNumber(near_band_atr) || near_band_atr < 0 || senior_fast < 1 || senior_slow <= senior_fast || senior_signal < 1 || junior_fast < 1 || junior_slow <= junior_fast || junior_signal < 1 || sma_period < 1 || atr_period < 1)
      return INIT_PARAMETERS_INCORRECT;
   if(!Context_Init(g_ctx, InpMagicNumber, _Symbol, _Period, InpMaxPositions, InpDiagnosticMode)) return INIT_FAILED;
   g_senior = iMACD(_Symbol, _Period, senior_fast, senior_slow, senior_signal, PRICE_CLOSE);
   if(g_senior == INVALID_HANDLE) return INIT_FAILED;
   g_junior = iMACD(_Symbol, _Period, junior_fast, junior_slow, junior_signal, PRICE_CLOSE);
   if(g_junior == INVALID_HANDLE) return INIT_FAILED;
   g_sma = iMA(_Symbol, _Period, sma_period, 0, MODE_SMA, PRICE_CLOSE);
   if(g_sma == INVALID_HANDLE) return INIT_FAILED;
   g_atr = iATR(_Symbol, _Period, atr_period);
   if(g_atr == INVALID_HANDLE) return INIT_FAILED;
   return INIT_SUCCEEDED;
  }
void OnDeinit(const int reason)
  {
   if(g_senior != INVALID_HANDLE) IndicatorRelease(g_senior);
   if(g_junior != INVALID_HANDLE) IndicatorRelease(g_junior);
   if(g_sma != INVALID_HANDLE) IndicatorRelease(g_sma);
   if(g_atr != INVALID_HANDLE) IndicatorRelease(g_atr);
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
   if(!Context_IsNewBar(g_ctx)) return;
   int own=0, pending=0, side=0;
   if(!Trade_ReadOwnBook(g_ctx,own,pending) || own > 1 || pending != 0) { g_uncertain=true; return; }
   if(own == 1)
     {
      STradeStopSnapshot snap;
      if(!Trade_ReadOwnStopAt(g_ctx,0,snap)) { g_uncertain=true; return; }
      side = snap.side == POSITION_TYPE_BUY ? 1 : (snap.side == POSITION_TYPE_SELL ? -1 : 0);
      if(side == 0) { g_uncertain=true; return; }
     }
   double sen[], sen_sig[], jun[], sma[], sma_ref[], atr[];
   ArraySetAsSeries(sen,true); ArraySetAsSeries(sen_sig,true); ArraySetAsSeries(jun,true); ArraySetAsSeries(sma,true); ArraySetAsSeries(sma_ref,true); ArraySetAsSeries(atr,true);
   if(CopyBuffer(g_senior,0,1,2,sen)!=2 || CopyBuffer(g_senior,1,1,2,sen_sig)!=2 || CopyBuffer(g_junior,0,1,3,jun)!=3 || CopyBuffer(g_sma,0,1,2,sma)!=2 || CopyBuffer(g_sma,0,1+slope_bars,2,sma_ref)!=2 || CopyBuffer(g_atr,0,1,2,atr)!=2) return;
   if(!Valid(sen,2) || !Valid(sen_sig,2) || !Valid(jun,3) || !Valid(sma,2) || !Valid(sma_ref,2) || !Valid(atr,2)) return;
   MqlRates bars[]; ArraySetAsSeries(bars,true);
   if(CopyRates(_Symbol,_Period,1,2,bars)!=2) return;
   // Junior qualification: on the trade side of zero, or moving toward zero within near_band_atr x ATR.
   bool jun_up0 = jun[0] > 0 || (jun[0] > jun[1] && jun[0] >= -near_band_atr*atr[0]);
   bool jun_up1 = jun[1] > 0 || (jun[1] > jun[2] && jun[1] >= -near_band_atr*atr[1]);
   bool jun_dn0 = jun[0] < 0 || (jun[0] < jun[1] && jun[0] <= near_band_atr*atr[0]);
   bool jun_dn1 = jun[1] < 0 || (jun[1] < jun[2] && jun[1] <= near_band_atr*atr[1]);
   // SMA slope over slope_bars bars, on bar 1 and bar 2.
   bool slope_up0 = sma[0] > sma_ref[0];
   bool slope_up1 = sma[1] > sma_ref[1];
   bool slope_dn0 = sma[0] < sma_ref[0];
   bool slope_dn1 = sma[1] < sma_ref[1];
   bool long_core0 = bars[0].close > sma[0] && sen[0] > 0 && sen[0] > sen_sig[0] && jun_up0;
   bool long0 = long_core0 && slope_up0;
   bool long1 = bars[1].close > sma[1] && sen[1] > 0 && sen[1] > sen_sig[1] && jun_up1 && slope_up1;
   bool short0 = bars[0].close < sma[0] && sen[0] < 0 && sen[0] < sen_sig[0] && jun_dn0 && slope_dn0;
   bool short1 = bars[1].close < sma[1] && sen[1] < 0 && sen[1] < sen_sig[1] && jun_dn1 && slope_dn1;
   bool long_ready = long0 && !long1;
   bool short_ready = short0 && !short1;
   bool long_stale = long0 && long1;
   bool long_slope_block = long_core0 && !slope_up0;
   bool long_senior_block = bars[0].close > sma[0] && jun_up0 && (sen[0] <= 0 || sen[0] <= sen_sig[0]);
   // Exits: close across the SMA, or senior main/signal reversal confirmed by the junior sign.
   bool long_exit = bars[0].close < sma[0] || (sen[0] < sen_sig[0] && jun[0] < 0);
   bool short_exit = bars[0].close > sma[0] || (sen[0] > sen_sig[0] && jun[0] > 0);
   bool exit_requested = (side == 1 && long_exit) || (side == -1 && short_exit);
   bool exited = false;
   if(exit_requested)
     {
      if(Trade_CloseAllOwn(g_ctx) < 1) Signal_Log(g_ctx,"close_refused","reason=sma_or_macd_exit");
      int after=0, after_pending=0;
      if(!Trade_ReadOwnBook(g_ctx,after,after_pending)) { g_uncertain=true; return; }
      if(after != 0 || after_pending != 0) return;
      own=0; exited=true;
     }
   // After an exit only a full fresh opposite signal may open (reversal); never the same side again.
   bool long_allowed = !(exited && side == 1);
   bool short_allowed = !(exited && side == -1);
   double sl_dist = sl_atr*atr[0];
   double long_sl = OnGrid(tick.ask-sl_dist);
   double short_sl = OnGrid(tick.bid+sl_dist);
   bool can_trade = !g_uncertain && !Trade_IsBlocked() && own == 0;
   double lot=0;
   if(can_trade && long_ready && long_allowed && long_sl > 0 && long_sl < tick.ask)
      lot=Risk_LotForCashRisk(g_ctx,InpRiskPerTrade,(tick.ask-long_sl)/_Point);
   else if(can_trade && short_ready && short_allowed && short_sl > tick.bid)
      lot=Risk_LotForCashRisk(g_ctx,InpRiskPerTrade,(short_sl-tick.bid)/_Point);
   bool risk_ok = MathIsValidNumber(lot) && lot > 0;
   string signal = long_ready && long_allowed && can_trade && risk_ok ? "long" : (short_ready && short_allowed && can_trade && risk_ok ? "short" : "none");
   Signal_Log(g_ctx,"SIGNAL_EVAL",StringFormat("bar_time=%s;shift=1;signal=%s;own_count=%d;max_positions=%d;lot=%.8f;long_ready=%d;short_ready=%d;can_trade=%d;risk_ok=%d;long_senior_block=%d;long_stale=%d;long_slope_block=%d;exit=%d;exit_requested=%d",TimeToString(bars[0].time,TIME_DATE | TIME_SECONDS),signal,own,InpMaxPositions,signal == "none" ? 0.0 : lot,long_ready ? 1 : 0,short_ready ? 1 : 0,can_trade ? 1 : 0,risk_ok ? 1 : 0,long_senior_block ? 1 : 0,long_stale ? 1 : 0,long_slope_block ? 1 : 0,exited ? 1 : 0,exit_requested ? 1 : 0));
   if(signal == "long")
     {
      if(!Trade_OpenLong(g_ctx,lot,long_sl,0)) Signal_Log(g_ctx,"order_refused","side=long");
     }
   else if(signal == "short")
     {
      if(!Trade_OpenShort(g_ctx,lot,short_sl,0)) Signal_Log(g_ctx,"order_refused","side=short");
     }
  }
