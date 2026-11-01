// RTB_DEPENDENCY iIchimoku PERIOD_CURRENT g_cloud 2 1 65
// RTB_DEPENDENCY iAO PERIOD_CURRENT g_ao 0 1 37
#include "../Include/RTB/StrategyContext.mqh"
#include "../Include/RTB/PositionOwnership.mqh"
#include "../Include/RTB/RiskSizing.mqh"
#include "../Include/RTB/TradeManagement.mqh"
#include "../Include/RTB/SignalLogger.mqh"

input long InpMagicNumber = 20261029;
input int InpMaxPositions = 1;
input double InpRiskPerTrade = 50.0;
input double InpFixedLot = 0.0;
input bool InpDiagnosticMode = false;
input int TenkanPeriod = 8;
input int KijunPeriod = 29;
input int SenkouPeriod = 34;

SStrategyContext g_ctx;
int g_cloud = INVALID_HANDLE;
int g_ao = INVALID_HANDLE;

int OnInit()
  {
   if(!Context_Init(g_ctx, InpMagicNumber, _Symbol, _Period, InpMaxPositions, InpDiagnosticMode))
      return INIT_FAILED;
   g_cloud = iIchimoku(_Symbol, _Period, TenkanPeriod, KijunPeriod, SenkouPeriod);
   g_ao = iAO(_Symbol, _Period);
   if(g_cloud == INVALID_HANDLE || g_ao == INVALID_HANDLE)
      return INIT_FAILED;
   if(InpMaxPositions != 1 || !MathIsValidNumber(InpRiskPerTrade) || InpRiskPerTrade <= 0.0 || InpRiskPerTrade > 50.0 || InpFixedLot != 0.0 || TenkanPeriod < 7 || TenkanPeriod > 9 || KijunPeriod < 28 || KijunPeriod > 30 || SenkouPeriod < 33 || SenkouPeriod > 35)
      return INIT_FAILED;
   return INIT_SUCCEEDED;
  }

void OnDeinit(const int reason)
  {
   if(g_cloud != INVALID_HANDLE) IndicatorRelease(g_cloud);
   if(g_ao != INVALID_HANDLE) IndicatorRelease(g_ao);
  }

void OnTick()
  {
   if(!Context_IsNewBar(g_ctx)) return;
   double span_a[], span_b[], ao[], close[];
   ArraySetAsSeries(span_a, true);
   ArraySetAsSeries(span_b, true);
   ArraySetAsSeries(ao, true);
   ArraySetAsSeries(close, true);
   // CopyBuffer shift 1 addresses the plotted cloud at the latest closed chart bar;
   // the indicator's positive plot displacement is already reflected in that address.
   // Series index 0 is newest even though CopyBuffer writes oldest physically first.
   if(CopyBuffer(g_cloud, 2, 1, 2, span_a) != 2) return;
   if(CopyBuffer(g_cloud, 3, 1, 2, span_b) != 2) return;
   if(CopyBuffer(g_ao, 0, 1, 3, ao) != 3) return;
   if(CopyClose(_Symbol, _Period, 1, 2, close) != 2) return;
   for(int i=0; i<2; i++)
      if(!MathIsValidNumber(span_a[i]) || !MathIsValidNumber(span_b[i]) || span_a[i] == EMPTY_VALUE || span_b[i] == EMPTY_VALUE || !MathIsValidNumber(close[i]) || close[i] <= 0.0) return;
   for(int i=0; i<3; i++)
      if(!MathIsValidNumber(ao[i]) || ao[i] == EMPTY_VALUE) return;
   const double top1 = MathMax(span_a[0], span_b[0]);
   const double top2 = MathMax(span_a[1], span_b[1]);
   const double bottom1 = MathMin(span_a[0], span_b[0]);
   const double bottom2 = MathMin(span_a[1], span_b[1]);
   const bool cross_up = close[1] <= top2 && close[0] > top1;
   const bool cross_down = close[1] >= bottom2 && close[0] < bottom1;
   const bool turn_up = ao[2] > ao[1] && ao[0] > ao[1];
   const bool turn_down = ao[2] < ao[1] && ao[0] < ao[1];
   int positions=0, pending=0;
   if(!Trade_ReadOwnBook(g_ctx, positions, pending)) return;
   bool exit_done=false;
   if(positions == 1)
     {
      STradeStopSnapshot snapshot;
      if(!Trade_ReadOwnStopAt(g_ctx, 0, snapshot)) return;
      const bool exit_signal = (snapshot.side == POSITION_TYPE_BUY && ao[1] > 0.0 && ao[0] < 0.0) || (snapshot.side == POSITION_TYPE_SELL && ao[1] < 0.0 && ao[0] > 0.0);
      if(exit_signal)
        {
         bool exit_blocked=true;
         if(Trade_CloseOwn(g_ctx, snapshot.ticket))
           {
            int remaining=0, remaining_pending=0;
            if(Trade_ReadOwnBook(g_ctx, remaining, remaining_pending) && remaining == 0) exit_blocked=false;
           }
         if(!exit_blocked) exit_done=true;
         Signal_Log(g_ctx, "SIGNAL_EVAL", StringFormat("bar_time=%s;shift=1;signal=none;own_count=%d;max_positions=1;lot=0;exit=%d;position_long=%d;ao_prev_positive=%d;ao_now_negative=%d;position_short=%d;ao_prev_negative=%d;ao_now_positive=%d;exit_blocked=%d", TimeToString(iTime(_Symbol,_Period,1),TIME_DATE|TIME_SECONDS),positions,exit_done ? 1 : 0,snapshot.side == POSITION_TYPE_BUY ? 1 : 0,ao[1] > 0.0 ? 1 : 0,ao[0] < 0.0 ? 1 : 0,snapshot.side == POSITION_TYPE_SELL ? 1 : 0,ao[1] < 0.0 ? 1 : 0,ao[0] > 0.0 ? 1 : 0,exit_blocked ? 1 : 0));
         return;
        }
     }
   if(positions != 0 || pending != 0) return;
   bool closed_this_bar=false;
   const datetime now=TimeCurrent();
   const datetime bar_start=iTime(_Symbol,_Period,0);
   if(!Trade_ReadOwnCloseBetween(g_ctx,bar_start,now,closed_this_bar) || closed_this_bar) return;
   const bool buy=cross_up && turn_up;
   const bool sell=cross_down && turn_down;
   MqlTick tick;
   double lot=0.0, stop=0.0;
   if(buy || sell)
     {
      if(!SymbolInfoTick(_Symbol,tick)) return;
      const double point=SymbolInfoDouble(_Symbol,SYMBOL_POINT);
      const double grid=SymbolInfoDouble(_Symbol,SYMBOL_TRADE_TICK_SIZE);
      stop=buy ? bottom1 : top1;
      const double quote=buy ? tick.ask : tick.bid;
      if(!MathIsValidNumber(point) || !MathIsValidNumber(grid) || !MathIsValidNumber(quote) || !MathIsValidNumber(stop) || point <= 0.0 || grid <= 0.0 || quote <= 0.0 || stop <= 0.0) return;
      if(MathAbs(stop/grid-MathRound(stop/grid)) > 1e-7) return;
      if(!MathIsValidNumber(tick.bid) || !MathIsValidNumber(tick.ask) || tick.bid <= 0.0 || tick.ask < tick.bid) return;
      const long stops=SymbolInfoInteger(_Symbol,SYMBOL_TRADE_STOPS_LEVEL);
      if(stops < 0 || (buy && (stop >= tick.bid || tick.bid-stop < stops*point)) || (sell && (stop <= tick.ask || stop-tick.ask < stops*point))) return;
      lot=Risk_LotForCashRisk(g_ctx,InpRiskPerTrade,MathAbs(quote-stop)/point);
      if(lot <= 0.0) return;
     }
   const string signal=buy ? "long" : sell ? "short" : "none";
   Signal_Log(g_ctx,"SIGNAL_EVAL",StringFormat("bar_time=%s;shift=1;signal=%s;own_count=0;max_positions=1;lot=%.8f;exit=0;cross_up=%d;turn_up=%d;cross_down=%d;turn_down=%d",TimeToString(iTime(_Symbol,_Period,1),TIME_DATE|TIME_SECONDS),signal,lot,cross_up ? 1 : 0,turn_up ? 1 : 0,cross_down ? 1 : 0,turn_down ? 1 : 0));
   if(buy)
     {
      if(!Trade_OpenLong(g_ctx,lot,stop,0.0)) return;
     }
   else if(sell)
     {
      if(!Trade_OpenShort(g_ctx,lot,stop,0.0)) return;
     }
  }
