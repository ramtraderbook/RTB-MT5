#property strict
#include "../Include/RTB/StrategyContext.mqh"
#include "../Include/RTB/PositionOwnership.mqh"
#include "../Include/RTB/RiskSizing.mqh"
#include "../Include/RTB/TradeManagement.mqh"
#include "../Include/RTB/SignalLogger.mqh"

// Broker clock is expressed as a fixed offset from New York civil time;
// Darwinex's NY+7 convention keeps that relationship across DST transitions.
// RTB_DEPENDENCY atr PERIOD_CURRENT g_atr 0 1 100
input long InpMagicNumber = 2026120112;
input int InpMaxPositions = 1;
input double InpRiskPerTrade = 50.0;
input double InpFixedLot = 0.0;
input bool InpDiagnosticMode = false;
const int BrokerNYOffsetHours = 7;
input double RewardRisk = 1.5;
input double MaxDisplacementATR = 1.0;
input double MinRangeATR = 3.0;
input double MaxRangeATR = 16.0;

SStrategyContext g_ctx;
int g_atr = INVALID_HANDLE;

datetime g_bar=0, g_day=0;
bool g_buy=false, g_sell=false, g_fault=false;
int OnInit()
  {
   if(PeriodSeconds(_Period)<=0 || 18000%PeriodSeconds(_Period)!=0) return INIT_PARAMETERS_INCORRECT;
   if(InpMaxPositions!=1 || InpFixedLot!=0 || InpRiskPerTrade<=0 || RewardRisk<=0 || MaxDisplacementATR<=0 || MinRangeATR<=0 || MaxRangeATR<MinRangeATR || MathAbs(BrokerNYOffsetHours)>24) return INIT_PARAMETERS_INCORRECT;
   if(!Context_Init(g_ctx,InpMagicNumber,_Symbol,_Period,InpMaxPositions,InpDiagnosticMode)) return INIT_FAILED;
   g_atr=iATR(_Symbol, _Period, 14);
   if(g_atr==INVALID_HANDLE) return INIT_FAILED;
   return INIT_SUCCEEDED;
  }
void OnDeinit(const int reason)
  {
   if(g_atr!=INVALID_HANDLE) IndicatorRelease(g_atr);
  }
void OnTick()
  {
   MqlTick tick;
   if(!SymbolInfoTick(_Symbol,tick) || tick.time<=0) return;
   const datetime ny=tick.time-BrokerNYOffsetHours*3600;
   MqlDateTime civil;
   if(!TimeToStruct(ny,civil)) return;
   const int sec=civil.hour*3600+civil.min*60+civil.sec;
   const datetime midnight=ny-sec;
   const datetime day=sec>=17*3600 ? midnight+86400 : midnight;
   int own=0,pending=0;
   if(!Trade_ReadOwnBook(g_ctx,own,pending)) return;
   // Conservatively suppress both sides on a partial startup day when a prior
   // eligible candidate cannot be ruled out. Keep managing any existing book.
   if(g_day==0){g_day=day; if(sec>=7200 && sec<61200){g_buy=true; g_sell=true;}}
   if(own>0 && (day!=g_day || sec>=(civil.day_of_week==5 ? 60600 : 60890)))
     {
      if(Trade_CloseAllOwn(g_ctx)<1) Signal_Log(g_ctx,"close_refused","reason=session_end");
      return;
     }
   if(g_fault) return;
   if(g_day!=day) {g_day=day; g_buy=false; g_sell=false;}
   MqlRates clock[];
   if(CopyRates(_Symbol,_Period,0,1,clock)!=1) return;
   if(clock[0].time<=g_bar) return;
   const datetime previous=g_bar; g_bar=clock[0].time;
   if(!Context_IsNewBar(g_ctx) || previous==0) return;
   const int seconds=PeriodSeconds(_Period);
   if(seconds<=0 || 18000%seconds!=0 || g_bar-previous!=seconds) return;
   const int close_sec=(int)(g_bar-BrokerNYOffsetHours*3600-midnight);
   if(!((close_sec>=7200 && close_sec<18000)||(close_sec>=25200 && close_sec<36000))) return;
   MqlRates signal[];
   if(CopyRates(_Symbol,_Period,1,1,signal)!=1 || signal[0].time!=previous) return;
   const datetime end=midnight+BrokerNYOffsetHours*3600;
   const datetime start=end-18000;
   MqlRates asia[];
   const int n=CopyRates(_Symbol,_Period,start,end-1,asia);
   if(n!=18000/seconds) return;
   double hi=asia[0].high,lo=asia[0].low;
   for(int i=0;i<n;i++)
     {
      if(asia[i].time!=start+i*seconds || asia[i].low<=0 || asia[i].high<asia[i].low) return;
      hi=MathMax(hi,asia[i].high); lo=MathMin(lo,asia[i].low);
     }
   double atr[]; ArraySetAsSeries(atr,true);
   if(CopyBuffer(g_atr,0,1,100,atr)!=100) return;
   double sum=0;
   for(int j=0;j<100;j++){if(!MathIsValidNumber(atr[j]) || atr[j]<=0 || atr[j]==EMPTY_VALUE) return; sum+=atr[j];}
   const bool volatile_bar=atr[0]>1.5*sum/100.0;
   const double width=hi-lo, c=signal[0].close;
   const bool valid=width>=MinRangeATR*atr[0] && width<=MaxRangeATR*atr[0];
   const bool buy=valid && c>hi && c-hi<=MaxDisplacementATR*atr[0];
   const bool sell=valid && c<lo && lo-c<=MaxDisplacementATR*atr[0];
   int side=0; const bool used=g_buy, short_used=g_sell;
   if(!volatile_bar && buy && !g_buy){g_buy=true; side=1;}
   if(!volatile_bar && sell && !g_sell){g_sell=true; side=-1;}
   const bool flat=own==0 && pending==0;
   if(!flat || Trade_IsBlocked()) side=0;
   double lot=0,sl=0,tp=0;
   if(side!=0)
     {
      const double step=SymbolInfoDouble(_Symbol,SYMBOL_TRADE_TICK_SIZE);
      if(step<=0 || tick.ask<tick.bid || tick.bid<=0 || _Point<=0) return;
      sl=NormalizeDouble(MathRound((hi+lo)/(2*step))*step,_Digits);
      const double entry=side==1 ? tick.ask : tick.bid;
      const double distance=side*(entry-sl);
      if(distance<=0 || (side==1 ? sl>=tick.bid : sl<=tick.ask)) return;
      tp=NormalizeDouble(MathRound((entry+side*distance*RewardRisk)/step)*step,_Digits);
      lot=Risk_LotForCashRisk(g_ctx,InpRiskPerTrade,distance/_Point);
      if(!MathIsValidNumber(lot) || lot<=0 || side*(tp-entry)<=0) return;
     }
   if(InpDiagnosticMode) Signal_Log(g_ctx,"SIGNAL_EVAL",StringFormat("bar_time=%s;shift=1;signal=%s;own_count=%d;max_positions=%d;lot=%.8f;raw_buy=%d;raw_sell=%d;volatile_bar=%d;flat=%d;buy_consumed=%d;sell_consumed=%d",TimeToString(previous,TIME_DATE|TIME_SECONDS),side==1 ? "long" : (side==-1 ? "short" : "none"),own,InpMaxPositions,lot,(int)buy,(int)sell,(int)volatile_bar,(int)flat,(int)used,(int)short_used));
   if(side==1){const ENUM_TRADE_MARKET_RESULT result=Trade_OpenLongChecked(g_ctx,lot,sl,tp); if(result==TRADE_MARKET_UNCERTAIN || result==TRADE_MARKET_REFUSED_BLOCKED) g_fault=true;}
   if(side==-1){const ENUM_TRADE_MARKET_RESULT result=Trade_OpenShortChecked(g_ctx,lot,sl,tp); if(result==TRADE_MARKET_UNCERTAIN || result==TRADE_MARKET_REFUSED_BLOCKED) g_fault=true;}
  }
