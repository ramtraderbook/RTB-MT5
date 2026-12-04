#property strict
#include "../Include/RTB/StrategyContext.mqh"
#include "../Include/RTB/PositionOwnership.mqh"
#include "../Include/RTB/RiskSizing.mqh"
#include "../Include/RTB/TradeManagement.mqh"
#include "../Include/RTB/SignalLogger.mqh"

// RTB_DEPENDENCY dema PERIOD_CURRENT g_dema 0 1 4
input long InpMagicNumber = 2026120231;
input int InpMaxPositions = 1;
input double InpRiskPerTrade = 50.0;
input double InpFixedLot = 0.0;
input bool InpDiagnosticMode = false;
input int DemaPeriod = 25;
input double OpenLevel = 0.07;
input double CloseLevel = 0.07;
input int CloseLossPips = 80;
input int CloseProfitPips = 80;
input int CloseTimeBars = 30;
input double RiskUsd = 50;

SStrategyContext g_ctx;
int g_dema = INVALID_HANDLE;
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

int OnInit()
  {
   if(DemaPeriod<2 || OpenLevel<=0 || CloseLevel<=0 || CloseLossPips<=0 || CloseProfitPips<=0 || CloseTimeBars<=0 || RiskUsd<=0 || InpMaxPositions!=1 || InpFixedLot!=0 || RiskUsd!=InpRiskPerTrade) return INIT_PARAMETERS_INCORRECT;
   if(AccountInfoString(ACCOUNT_CURRENCY)!="USD") return INIT_PARAMETERS_INCORRECT;
   if(!Context_Init(g_ctx,InpMagicNumber,_Symbol,_Period,InpMaxPositions,InpDiagnosticMode)) return INIT_FAILED;
   g_dema=iDEMA(_Symbol,PERIOD_CURRENT,DemaPeriod,0,PRICE_TYPICAL);
   return g_dema==INVALID_HANDLE ? INIT_FAILED : INIT_SUCCEEDED;
  }
void OnDeinit(const int reason)
  {
   if(g_dema!=INVALID_HANDLE) IndicatorRelease(g_dema);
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
   double dema[]; ArraySetAsSeries(dema,true);
   bool valid=CopyBuffer(g_dema,0,1,4,dema)==4;
   if(valid) for(int i=0;i<4;i++) if(!MathIsValidNumber(dema[i]) || dema[i]==EMPTY_VALUE || dema[i]<=0) valid=false;
   if(!valid)
     {
      if(own==1 && held>=CloseTimeBars && Trade_CloseAllOwn(g_ctx)==1) {g_entry_bar=0; g_entry_identifier=0;}
      return;
     }
   // Remove floating-point noise at the strict threshold boundary.
   const double change=NormalizeDouble((dema[0]-dema[3])/dema[3]*100.0,10);
   const bool buy=dema[0]>dema[1] && change>OpenLevel;
   const bool sell=dema[0]<dema[1] && change< -OpenLevel;
   const bool close_buy=dema[0]<dema[1] && change< -CloseLevel;
   const bool close_sell=dema[0]>dema[1] && change>CloseLevel;
   const bool logged_early=own==1 || pending!=0 || Trade_IsBlocked() || (!buy && !sell);
   if(logged_early) LogEvaluation(previous,own,0,0,buy,sell);
   if(own==1)
     {
      const bool opposite=identity.side==POSITION_TYPE_BUY ? sell : buy;
      const bool close_signal=identity.side==POSITION_TYPE_BUY ? close_buy : close_sell;
      if(close_signal || held>=CloseTimeBars)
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
   if(!SymbolInfoTick(_Symbol,tick) || tick.bid<=0 || tick.ask<tick.bid || _Point<=0) {if(!logged_early) LogEvaluation(previous,own,0,0,buy,sell); return;}
   const double pip=(_Digits==3 || _Digits==5) ? 10*_Point : _Point;
   const double ticksize=SymbolInfoDouble(_Symbol,SYMBOL_TRADE_TICK_SIZE);
   if(ticksize<=0) {if(!logged_early) LogEvaluation(previous,own,0,0,buy,sell); return;}
   const double entry=side==1 ? tick.ask : tick.bid;
   const double sl=NormalizeDouble(MathRound((entry-side*CloseLossPips*pip)/ticksize)*ticksize,_Digits);
   const double tp=NormalizeDouble(MathRound((entry+side*CloseProfitPips*pip)/ticksize)*ticksize,_Digits);
   const double distance=side*(entry-sl);
   if(distance<=0 || side*(tp-entry)<=0) {if(!logged_early) LogEvaluation(previous,own,0,0,buy,sell); return;}
   const double tickvalue=SymbolInfoDouble(_Symbol,SYMBOL_TRADE_TICK_VALUE);
   const double lossvalue=SymbolInfoDouble(_Symbol,SYMBOL_TRADE_TICK_VALUE_LOSS);
   if(!MathIsValidNumber(tickvalue) || !MathIsValidNumber(lossvalue) || tickvalue<=0 || lossvalue<=0) {if(!logged_early) LogEvaluation(previous,own,0,0,buy,sell); return;}
   const double lot=Risk_LotForCashRisk(g_ctx,RiskUsd*tickvalue/lossvalue,distance/_Point);
   if(lot<=0 || !MathIsValidNumber(lot)) {if(!logged_early) LogEvaluation(previous,own,0,0,buy,sell); return;}
   LogEvaluation(previous,own,side,lot,buy,sell);
   if(side==1){const ENUM_TRADE_MARKET_RESULT result=Trade_OpenLongChecked(g_ctx,lot,sl,tp); if(result==TRADE_MARKET_FILLED){g_entry_bar=iTime(_Symbol,_Period,0); if(g_entry_bar!=g_bar || !Trade_ReadOwnIdentityAt(g_ctx,0,identity)) g_entry_bar=0; else g_entry_identifier=identity.identifier;} if(result==TRADE_MARKET_UNCERTAIN || result==TRADE_MARKET_REFUSED_BLOCKED) g_fault=true;}
   if(side==-1){const ENUM_TRADE_MARKET_RESULT result=Trade_OpenShortChecked(g_ctx,lot,sl,tp); if(result==TRADE_MARKET_FILLED){g_entry_bar=iTime(_Symbol,_Period,0); if(g_entry_bar!=g_bar || !Trade_ReadOwnIdentityAt(g_ctx,0,identity)) g_entry_bar=0; else g_entry_identifier=identity.identifier;} if(result==TRADE_MARKET_UNCERTAIN || result==TRADE_MARKET_REFUSED_BLOCKED) g_fault=true;}
  }
