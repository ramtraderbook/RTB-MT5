//+------------------------------------------------------------------+
//| ict_silver_bullet_m5.mq5                                         |
//| Frozen professional proof authority supplied before OOS access.  |
//+------------------------------------------------------------------+
// RTB_DEPENDENCY ATR PERIOD_M5 g_atr_handle 0 1 18

#include "../Include/RTB/StrategyContext.mqh"
#include "../Include/RTB/PositionOwnership.mqh"
#include "../Include/RTB/RiskSizing.mqh"
#include "../Include/RTB/TradeManagement.mqh"
#include "../Include/RTB/SignalLogger.mqh"

input long   InpMagicNumber    = 20260821;
input int    InpMaxPositions   = 1;
input double InpRiskPerTrade   = 50.0;
input double InpFixedLot       = 0.10;
input bool   InpDiagnosticMode = false;

// Frozen grid: middle-candle body is 1.25, 1.50, or 1.75 ATR14.
input int DisplacementAtrPct = 150;
// Immutable execution-profile authority. The live proof pins server time UTC.
input int ServerUtcOffsetMinutes = 0;

SStrategyContext g_ctx;
int g_atr_handle = INVALID_HANDLE;
int g_armed_direction = 0;
int g_armed_bars = 0;
double g_gap_low = 0.0;
double g_gap_high = 0.0;
double g_sweep_extreme = 0.0;

datetime NthSundayUtc(const int year, const int month, const int ordinal,
                      const int hour)
  {
   MqlDateTime parts={};
   parts.year=year; parts.mon=month; parts.day=1; parts.hour=hour;
   datetime first=StructToTime(parts);
   if(first<=0 || !TimeToStruct(first,parts))
      return 0;
   parts.day=1+((7-parts.day_of_week)%7)+7*(ordinal-1);
   return StructToTime(parts);
  }

bool IsNewYorkDst(const datetime utc)
  {
   MqlDateTime parts;
   if(!TimeToStruct(utc,parts))
      return false;
   const datetime start=NthSundayUtc(parts.year,3,2,7);
   const datetime finish=NthSundayUtc(parts.year,11,1,6);
   return start>0 && finish>0 && utc>=start && utc<finish;
  }

bool IsSilverBulletWindow(const datetime server_time)
  {
   const datetime utc=server_time-ServerUtcOffsetMinutes*60;
   const datetime ny=utc+(IsNewYorkDst(utc) ? -4*3600 : -5*3600);
   MqlDateTime parts;
   if(!TimeToStruct(ny,parts))
      return false;
   return (parts.hour>=2 && parts.hour<5)
       || (parts.hour>=10 && parts.hour<11)
       || (parts.hour>=14 && parts.hour<15);
  }

bool IsSwingHigh(const int shift)
  {
   const double value=iHigh(_Symbol,PERIOD_H1,shift);
   return value>iHigh(_Symbol,PERIOD_H1,shift-1)
       && value>iHigh(_Symbol,PERIOD_H1,shift-2)
       && value>iHigh(_Symbol,PERIOD_H1,shift+1)
       && value>iHigh(_Symbol,PERIOD_H1,shift+2);
  }

bool IsSwingLow(const int shift)
  {
   const double value=iLow(_Symbol,PERIOD_H1,shift);
   return value<iLow(_Symbol,PERIOD_H1,shift-1)
       && value<iLow(_Symbol,PERIOD_H1,shift-2)
       && value<iLow(_Symbol,PERIOD_H1,shift+1)
       && value<iLow(_Symbol,PERIOD_H1,shift+2);
  }

int ConfirmedH1Bias()
  {
   double highs[2],lows[2];
   int high_count=0,low_count=0;
   for(int shift=3;shift<120 && (high_count<2 || low_count<2);shift++)
     {
      if(high_count<2 && IsSwingHigh(shift))
         highs[high_count++]=iHigh(_Symbol,PERIOD_H1,shift);
      if(low_count<2 && IsSwingLow(shift))
         lows[low_count++]=iLow(_Symbol,PERIOD_H1,shift);
     }
   if(high_count<2 || low_count<2)
      return 0;
   const double closed_h1=iClose(_Symbol,PERIOD_H1,1);
   if(highs[0]>highs[1] && lows[0]>lows[1] && closed_h1>highs[1])
      return 1;
   if(highs[0]<highs[1] && lows[0]<lows[1] && closed_h1<lows[1])
      return -1;
   return 0;
  }

void ResetSetup()
  {
   g_armed_direction=0;
   g_armed_bars=0;
   g_gap_low=0.0;
   g_gap_high=0.0;
   g_sweep_extreme=0.0;
  }

int OnInit()
  {
   if(DisplacementAtrPct<125 || DisplacementAtrPct>175
      || ((DisplacementAtrPct-125)%25)!=0 || ServerUtcOffsetMinutes!=0)
      return INIT_PARAMETERS_INCORRECT;
   if(!Context_Init(g_ctx,InpMagicNumber,_Symbol,PERIOD_M5,
                    InpMaxPositions,InpDiagnosticMode))
      return INIT_FAILED;
   g_atr_handle=iATR(_Symbol,PERIOD_M5,14);
   return g_atr_handle==INVALID_HANDLE ? INIT_FAILED : INIT_SUCCEEDED;
  }

void OnDeinit(const int reason)
  {
   if(g_atr_handle!=INVALID_HANDLE)
      IndicatorRelease(g_atr_handle);
  }

void OnTick()
  {
   if(!Context_IsNewBar(g_ctx))
      return;
   if(Ownership_CountOwn(g_ctx)>0)
     {
      ResetSetup();
      return;
     }

   double atr[];
   ArraySetAsSeries(atr,true);
   if(CopyBuffer(g_atr_handle,0,1,18,atr)<18 || atr[0]<=0.0)
      return;
   const datetime decision_time=iTime(_Symbol,PERIOD_M5,1);
   const bool in_window=IsSilverBulletWindow(decision_time);
   bool long_entry=false,short_entry=false;

   if(g_armed_direction!=0)
     {
      g_armed_bars++;
      const double midpoint=(g_gap_low+g_gap_high)/2.0;
      if(g_armed_bars<=12 && in_window)
        {
         long_entry=g_armed_direction>0
                    && iLow(_Symbol,PERIOD_M5,1)<=midpoint
                    && iClose(_Symbol,PERIOD_M5,1)>=g_gap_low;
         short_entry=g_armed_direction<0
                     && iHigh(_Symbol,PERIOD_M5,1)>=midpoint
                     && iClose(_Symbol,PERIOD_M5,1)<=g_gap_high;
        }
      if(g_armed_bars>12)
         ResetSetup();
     }

   Signal_Log(g_ctx,"SIGNAL_EVAL",
              StringFormat("bar_time=%s;shift=1;signal=%s;own_count=%d;"
                           "max_positions=%d;lot=%.2f;silver_bullet_long=%.1f;"
                           "silver_bullet_short=%.1f",
                           TimeToString(decision_time,TIME_DATE|TIME_SECONDS),
                           long_entry ? "long" : (short_entry ? "short" : "none"),
                           Ownership_CountOwn(g_ctx),g_ctx.max_positions,InpFixedLot,
                           long_entry ? 1.0 : 0.0,short_entry ? 1.0 : 0.0));

   if(long_entry || short_entry)
     {
      const double ask=SymbolInfoDouble(_Symbol,SYMBOL_ASK);
      const double bid=SymbolInfoDouble(_Symbol,SYMBOL_BID);
      const int digits=(int)SymbolInfoInteger(_Symbol,SYMBOL_DIGITS);
      if(long_entry)
        {
         const double boundary=MathMin(g_sweep_extreme,g_gap_low);
         const double sl=NormalizeDouble(boundary-0.1*atr[0],digits);
         const double risk=ask-sl;
         if(risk>0.0)
           {
            const bool opened=Trade_OpenLong(
               g_ctx,InpFixedLot,sl,NormalizeDouble(ask+2.0*risk,digits));
            if(!opened)
               return;
           }
        }
      else
        {
         const double boundary=MathMax(g_sweep_extreme,g_gap_high);
         const double sl=NormalizeDouble(boundary+0.1*atr[0],digits);
         const double risk=sl-bid;
         if(risk>0.0)
           {
            const bool opened=Trade_OpenShort(
               g_ctx,InpFixedLot,sl,NormalizeDouble(bid-2.0*risk,digits));
            if(!opened)
               return;
           }
        }
      ResetSetup();
      return;
     }

   if(!in_window || g_armed_direction!=0)
      return;
   double prior_low=iLow(_Symbol,PERIOD_M5,4);
   double prior_high=iHigh(_Symbol,PERIOD_M5,4);
   for(int shift=5;shift<=15;shift++)
     {
      prior_low=MathMin(prior_low,iLow(_Symbol,PERIOD_M5,shift));
      prior_high=MathMax(prior_high,iHigh(_Symbol,PERIOD_M5,shift));
     }
   const double open2=iOpen(_Symbol,PERIOD_M5,2);
   const double close2=iClose(_Symbol,PERIOD_M5,2);
   const double low2=iLow(_Symbol,PERIOD_M5,2);
   const double high2=iHigh(_Symbol,PERIOD_M5,2);
   const bool displaced=MathAbs(close2-open2)*100.0
                        >=DisplacementAtrPct*atr[1];
   if(!displaced)
      return;
   const int bias=ConfirmedH1Bias();
   const bool bullish_fvg=iLow(_Symbol,PERIOD_M5,1)>iHigh(_Symbol,PERIOD_M5,3);
   const bool bearish_fvg=iHigh(_Symbol,PERIOD_M5,1)<iLow(_Symbol,PERIOD_M5,3);
   if(bias>0 && low2<prior_low && close2>prior_low && close2>open2 && bullish_fvg)
     {
      g_armed_direction=1;
      g_gap_low=iHigh(_Symbol,PERIOD_M5,3);
      g_gap_high=iLow(_Symbol,PERIOD_M5,1);
      g_sweep_extreme=low2;
      g_armed_bars=0;
     }
   else if(bias<0 && high2>prior_high && close2<prior_high
           && close2<open2 && bearish_fvg)
     {
      g_armed_direction=-1;
      g_gap_low=iHigh(_Symbol,PERIOD_M5,1);
      g_gap_high=iLow(_Symbol,PERIOD_M5,3);
      g_sweep_extreme=high2;
      g_armed_bars=0;
     }
  }
//+------------------------------------------------------------------+
