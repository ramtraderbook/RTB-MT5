#property strict
#include "../Include/RTB/StrategyContext.mqh"
#include "../Include/RTB/PositionOwnership.mqh"
#include "../Include/RTB/RiskSizing.mqh"
#include "../Include/RTB/TradeManagement.mqh"
#include "../Include/RTB/SignalLogger.mqh"

// RTB_DEPENDENCY rsi PERIOD_CURRENT g_rsi 0 1 26
// RTB_DEPENDENCY cci PERIOD_CURRENT g_cci 0 1 18
input long InpMagicNumber = 2026120531;
input int InpMaxPositions = 1;
input double InpRiskPerTrade = 50.0;
input double InpFixedLot = 0.0;
input bool InpDiagnosticMode = false;
input int RsiPeriod = 20;
input int CciPeriod = 18;
input double OpenLevel = 1.6;
input double CloseLevel = 2.4;
input int PatternShift = 1;
input int CloseLossPips = 80;
input int CloseProfitPips = 80;
input int CloseTimeBars = 30;
input double MaxSpreadPips = 4.0;
input double RiskUsd = 50.0;

SStrategyContext g_ctx;
int g_rsi = INVALID_HANDLE;
int g_cci = INVALID_HANDLE;
datetime g_bar = 0;
// Volatile entry age is intentionally not reconstructed after restart. An own
// position with unknown age is closed at the first new bar, conservatively.
datetime g_entry_bar = 0;
long g_entry_identifier = 0;
bool g_fault = false;

void LogEvaluation(const datetime bar,const int own,const int side,const double lot,const bool buy,const bool sell)
  {
   if(InpDiagnosticMode) Signal_Log(g_ctx,"SIGNAL_EVAL",StringFormat("bar_time=%s;shift=1;signal=%s;own_count=%d;max_positions=%d;lot=%.8f;raw_buy=%d;raw_sell=%d;flat=%d;entry_ready=%d",TimeToString(bar,TIME_DATE|TIME_SECONDS),side==1 ? "long" : (side==-1 ? "short" : "none"),own,InpMaxPositions,lot,(int)buy,(int)sell,(int)(own==0),(int)(side!=0 && lot>0)));
  }

bool IsSpinningTop(const MqlRates &candle)
  {
   const double range=candle.high-candle.low;
   if(range<=0.0) return false;
   const double body_pct=100.0/range*MathAbs(candle.close-candle.open);
   const double wick_lw_pct=100.0/range*(MathMin(candle.open,candle.close)-candle.low);
   const double wick_up_pct=100.0/range*(candle.high-MathMax(candle.open,candle.close));
   return body_pct<30.0 && wick_lw_pct>20.0 && wick_up_pct>20.0;
  }

int OnInit()
  {
   if(RsiPeriod<2 || CciPeriod<2 || OpenLevel<=0.0 || CloseLevel<=0.0 || RsiPeriod*OpenLevel>=50.0 || PatternShift<0 || CloseLossPips<=0 || CloseProfitPips<=0 || CloseTimeBars<=0 || MaxSpreadPips<0.0 || RiskUsd<=0.0 || InpMaxPositions!=1 || InpFixedLot!=0.0 || RiskUsd!=InpRiskPerTrade) return INIT_PARAMETERS_INCORRECT;
   if(AccountInfoString(ACCOUNT_CURRENCY)!="USD") return INIT_PARAMETERS_INCORRECT;
   if(!Context_Init(g_ctx,InpMagicNumber,_Symbol,_Period,InpMaxPositions,InpDiagnosticMode)) return INIT_FAILED;
   g_rsi=iRSI(_Symbol,PERIOD_CURRENT,RsiPeriod,PRICE_CLOSE);
   g_cci=iCCI(_Symbol,PERIOD_CURRENT,CciPeriod,PRICE_TYPICAL);
   return (g_rsi==INVALID_HANDLE || g_cci==INVALID_HANDLE) ? INIT_FAILED : INIT_SUCCEEDED;
  }

void OnDeinit(const int reason)
  {
   if(g_rsi!=INVALID_HANDLE) IndicatorRelease(g_rsi);
   if(g_cci!=INVALID_HANDLE) IndicatorRelease(g_cci);
  }

void OnTick()
  {
   MqlRates bars[];
   if(CopyRates(_Symbol,_Period,0,1,bars)!=1 || bars[0].time<=g_bar) return;
   const datetime previous=g_bar;
   g_bar=bars[0].time;
   if(previous==0 || !Context_IsNewBar(g_ctx)) return;
   int own=0,pending=0;
   if(!Trade_ReadOwnBook(g_ctx,own,pending) || own>1) return;
   STradePositionIdentity identity;
   if(own==1)
     {
      if(!Trade_ReadOwnIdentityAt(g_ctx,0,identity)) return;
      if(g_entry_bar==0 || identity.identifier!=g_entry_identifier)
        {
         if(Trade_CloseAllOwn(g_ctx)!=1) return;
         g_entry_bar=0; g_entry_identifier=0;
         return;
        }
     }
   else {g_entry_bar=0; g_entry_identifier=0;}
   if(g_fault) return;
   int held=0;
   if(own==1)
     {
      held=iBarShift(_Symbol,_Period,g_entry_bar,true);
      if(held<0) return;
     }
   double rsi[],cci[];
   ArraySetAsSeries(rsi,true);
   ArraySetAsSeries(cci,true);
   MqlRates pat[];
   bool valid=CopyBuffer(g_rsi,0,1,1,rsi)==1 && CopyBuffer(g_cci,0,1,1,cci)==1 && CopyRates(_Symbol,_Period,1+PatternShift,1,pat)==1;
   if(valid)
     {
      if(!MathIsValidNumber(rsi[0]) || rsi[0]==EMPTY_VALUE || rsi[0]<0.0 || rsi[0]>100.0) valid=false;
      if(!MathIsValidNumber(cci[0]) || cci[0]==EMPTY_VALUE) valid=false;
      if(!MathIsValidNumber(pat[0].open) || !MathIsValidNumber(pat[0].high) || !MathIsValidNumber(pat[0].low) || !MathIsValidNumber(pat[0].close) || pat[0].high<pat[0].low || MathMin(pat[0].open,pat[0].close)<=0.0) valid=false;
     }
   if(!valid)
     {
      if(own==1 && held>=CloseTimeBars && Trade_CloseAllOwn(g_ctx)==1) {g_entry_bar=0; g_entry_identifier=0;}
      return;
     }
   const bool spinning_top=IsSpinningTop(pat[0]);
   const double rsi_open_thr=RsiPeriod*OpenLevel;
   const double cci_open_thr=CciPeriod*OpenLevel;
   const double rsi_close_thr=RsiPeriod*CloseLevel;
   const double cci_close_thr=CciPeriod*CloseLevel;
   const bool buy=spinning_top && rsi[0]<rsi_open_thr && cci[0]<cci_open_thr;
   const bool sell=spinning_top && rsi[0]>(100.0-rsi_open_thr) && cci[0]>cci_open_thr;
   const bool close_buy=spinning_top && rsi[0]>(100.0-rsi_close_thr) && cci[0]>cci_close_thr;
   const bool close_sell=spinning_top && rsi[0]<rsi_close_thr && cci[0]<cci_close_thr;
   const bool logged_early=own==1 || pending!=0 || Trade_IsBlocked() || (!buy && !sell);
   if(logged_early) LogEvaluation(previous,own,0,0,buy,sell);
   if(own==1)
     {
      const bool opposite=identity.side==POSITION_TYPE_BUY ? sell : buy;
      const bool close_signal=identity.side==POSITION_TYPE_BUY ? close_buy : close_sell;
      if(close_signal || opposite || held>=CloseTimeBars)
        {
         if(Trade_CloseAllOwn(g_ctx)!=1 || !Trade_ReadOwnBook(g_ctx,own,pending) || own!=0 || pending!=0) return;
         g_entry_bar=0; g_entry_identifier=0;
         if(!opposite) return;
        }
      else return;
     }
   if(pending!=0 || Trade_IsBlocked()) return;
   int side=buy ? 1 : (sell ? -1 : 0);
   if(side==0) return;
   MqlTick tick;
   if(!SymbolInfoTick(_Symbol,tick) || tick.bid<=0.0 || tick.ask<tick.bid || _Point<=0.0) {if(!logged_early) LogEvaluation(previous,own,0,0,buy,sell); return;}
   const double pip=(_Digits==3 || _Digits==5) ? 10.0*_Point : _Point;
   if(tick.ask-tick.bid>MaxSpreadPips*pip) {if(!logged_early) LogEvaluation(previous,own,0,0,buy,sell); return;}
   const double ticksize=SymbolInfoDouble(_Symbol,SYMBOL_TRADE_TICK_SIZE);
   if(ticksize<=0.0) {if(!logged_early) LogEvaluation(previous,own,0,0,buy,sell); return;}
   const double entry=side==1 ? tick.ask : tick.bid;
   const double sl=NormalizeDouble(MathRound((entry-side*CloseLossPips*pip)/ticksize)*ticksize,_Digits);
   const double tp=NormalizeDouble(MathRound((entry+side*CloseProfitPips*pip)/ticksize)*ticksize,_Digits);
   const double distance=side*(entry-sl);
   if(distance<=0.0 || side*(tp-entry)<=0.0) {if(!logged_early) LogEvaluation(previous,own,0,0,buy,sell); return;}
   const double tickvalue=SymbolInfoDouble(_Symbol,SYMBOL_TRADE_TICK_VALUE);
   const double lossvalue=SymbolInfoDouble(_Symbol,SYMBOL_TRADE_TICK_VALUE_LOSS);
   if(!MathIsValidNumber(tickvalue) || !MathIsValidNumber(lossvalue) || tickvalue<=0.0 || lossvalue<=0.0) {if(!logged_early) LogEvaluation(previous,own,0,0,buy,sell); return;}
   const double lot=Risk_LotForCashRisk(g_ctx,RiskUsd*tickvalue/lossvalue,distance/_Point);
   if(lot<=0.0 || !MathIsValidNumber(lot)) {if(!logged_early) LogEvaluation(previous,own,0,0,buy,sell); return;}
   LogEvaluation(previous,own,side,lot,buy,sell);
   if(side==1){const ENUM_TRADE_MARKET_RESULT result=Trade_OpenLongChecked(g_ctx,lot,sl,tp); if(result==TRADE_MARKET_FILLED){g_entry_bar=iTime(_Symbol,_Period,0); if(g_entry_bar!=g_bar || !Trade_ReadOwnIdentityAt(g_ctx,0,identity)) g_entry_bar=0; else g_entry_identifier=identity.identifier;} if(result==TRADE_MARKET_UNCERTAIN || result==TRADE_MARKET_REFUSED_BLOCKED) g_fault=true;}
   if(side==-1){const ENUM_TRADE_MARKET_RESULT result=Trade_OpenShortChecked(g_ctx,lot,sl,tp); if(result==TRADE_MARKET_FILLED){g_entry_bar=iTime(_Symbol,_Period,0); if(g_entry_bar!=g_bar || !Trade_ReadOwnIdentityAt(g_ctx,0,identity)) g_entry_bar=0; else g_entry_identifier=identity.identifier;} if(result==TRADE_MARKET_UNCERTAIN || result==TRADE_MARKET_REFUSED_BLOCKED) g_fault=true;}
  }
