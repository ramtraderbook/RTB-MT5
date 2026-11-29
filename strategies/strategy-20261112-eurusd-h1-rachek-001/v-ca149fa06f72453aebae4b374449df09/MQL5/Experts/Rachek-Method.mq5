// Rachek Method revision 2: checked entry outcomes and retained owned-exit intent.
#property strict
#include "../Include/RTB/StrategyContext.mqh"
#include "../Include/RTB/PositionOwnership.mqh"
#include "../Include/RTB/RiskSizing.mqh"
#include "../Include/RTB/TradeManagement.mqh"
#include "../Include/RTB/SignalLogger.mqh"

// RTB_DEPENDENCY SMA10 PERIOD_CURRENT g_fast 0 1 22
// RTB_DEPENDENCY SMA20 PERIOD_CURRENT g_slow 0 1 22
input int fast_period = 10;
input int slow_period = 20;
input long InpMagicNumber = 2026111201;
input int InpMaxPositions = 1;
input double InpRiskPerTrade = 50.0;
input double InpFixedLot = 0.0;
input bool InpDiagnosticMode = false;
SStrategyContext g_ctx;
int g_fast = INVALID_HANDLE;
int g_slow = INVALID_HANDLE;
int g_arm = 0;
bool g_entries_blocked = false;
bool g_exit_pending = false;
ulong g_exit_ticket = 0;
long g_exit_identifier = 0;
long g_exit_side = -1;
datetime g_entry_observed = 0;
datetime g_high_seen = 0;
datetime g_low_seen = 0;

int OnInit()
  {
   if(fast_period < 9 || fast_period > 11 || slow_period < 18 || slow_period > 22 || fast_period >= slow_period) return INIT_PARAMETERS_INCORRECT;
   if(InpMaxPositions != 1 || InpFixedLot != 0.0 || !MathIsValidNumber(InpRiskPerTrade) || InpRiskPerTrade <= 0.0 || InpRiskPerTrade > 50.0) return INIT_PARAMETERS_INCORRECT;
   if(!Context_Init(g_ctx, InpMagicNumber, _Symbol, _Period, InpMaxPositions, InpDiagnosticMode)) return INIT_FAILED;
   g_fast = iMA(_Symbol, _Period, fast_period, 0, MODE_SMA, PRICE_CLOSE);
   g_slow = iMA(_Symbol, _Period, slow_period, 0, MODE_SMA, PRICE_CLOSE);
   if(g_fast == INVALID_HANDLE || g_slow == INVALID_HANDLE) return INIT_FAILED;
   return INIT_SUCCEEDED;
  }
void OnDeinit(const int reason)
  {
   if(g_fast != INVALID_HANDLE) IndicatorRelease(g_fast);
   if(g_slow != INVALID_HANDLE) IndicatorRelease(g_slow);
  }

// Batch first-calculation branch of MetaQuotes ZigZag(12,5,3), over a
// bounded chronological closed-bar window. It is not incremental replay.
// Three newest extrema are withheld, not promised immutable in the future.
bool Pivots(const MqlRates &b[], const int n, double &lo1, double &lo2, double &hi1, double &hi2, datetime &lt, datetime &ht)
  {
   double lows[], highs[], zig[];
   int kinds[];
   ArrayResize(lows,n); ArrayResize(highs,n); ArrayResize(zig,n); ArrayResize(kinds,n);
   ArrayInitialize(lows,0); ArrayInitialize(highs,0); ArrayInitialize(zig,0); ArrayInitialize(kinds,0);
   double lastlo=0, lasthi=0;
   for(int s=12; s<n; s++)
     {
      double lv=b[s].low, hv=b[s].high;
      for(int j=s-1; j>s-12 && j>=0; j--) { lv=MathMin(lv,b[j].low); hv=MathMax(hv,b[j].high); }
      if(lv==lastlo) lv=0; else { lastlo=lv; if(b[s].low-lv>5*_Point) lv=0; else for(int k=1;k<=3;k++) if(lows[s-k]!=0 && lows[s-k]>lv) lows[s-k]=0; }
      lows[s]=(b[s].low==lv ? lv : 0);
      if(hv==lasthi) hv=0; else { lasthi=hv; if(hv-b[s].high>5*_Point) hv=0; else for(int k=1;k<=3;k++) if(highs[s-k]!=0 && highs[s-k]<hv) highs[s-k]=0; }
      highs[s]=(b[s].high==hv ? hv : 0);
     }
   int mode=0, lp=0, hp=0; lastlo=0; lasthi=0;
   for(int s=12;s<n;s++)
     {
      if(mode==0 && lastlo==0 && lasthi==0)
        {
         if(highs[s]!=0) { lasthi=b[s].high; hp=s; mode=-1; zig[s]=lasthi; kinds[s]=1; }
         if(lows[s]!=0) { lastlo=b[s].low; lp=s; mode=1; zig[s]=lastlo; kinds[s]=-1; }
        }
      else if(mode==1)
        {
         if(lows[s]!=0 && lows[s]<lastlo && highs[s]==0) { zig[lp]=0; kinds[lp]=0; lp=s; lastlo=lows[s]; zig[s]=lastlo; kinds[s]=-1; }
         if(highs[s]!=0 && lows[s]==0) { hp=s; lasthi=highs[s]; zig[s]=lasthi; kinds[s]=1; mode=-1; }
        }
      else if(mode==-1)
        {
         if(highs[s]!=0 && highs[s]>lasthi && lows[s]==0) { zig[hp]=0; kinds[hp]=0; hp=s; lasthi=highs[s]; zig[s]=lasthi; kinds[s]=1; }
         if(lows[s]!=0 && highs[s]==0) { lp=s; lastlo=lows[s]; zig[s]=lastlo; kinds[s]=-1; mode=1; }
        }
     }
   int skip=3, lc=0, hc=0;
   lo1=0; lo2=0; hi1=0; hi2=0; lt=0; ht=0;
   for(int s=n-1;s>=0;s--)
     {
      if(zig[s]==0) continue;
      if(skip>0) { skip--; continue; }
      if(kinds[s]==-1 && lc<2) { if(lc==0) { lo1=zig[s]; lt=b[s].time; } else lo2=zig[s]; lc++; }
      if(kinds[s]==1 && hc<2) { if(hc==0) { hi1=zig[s]; ht=b[s].time; } else hi2=zig[s]; hc++; }
     }
   return lc==2 && hc==2;
  }

void OnTick()
  {
   if(!Context_IsNewBar(g_ctx)) return;
   // A previously observed exit remains actionable without fresh indicators.
   // Retain its authenticated identity; never close a replacement position.
   if(g_exit_pending)
     {
      int own = 0, pending = 0;
      if(!Trade_ReadOwnBook(g_ctx, own, pending) || own > 1)
        { g_entries_blocked = true; return; }
      if(own == 1)
        {
         STradePositionIdentity target;
         if(!Trade_ReadOwnIdentityAt(g_ctx, 0, target)
            || target.ticket != g_exit_ticket || target.identifier != g_exit_identifier
            || target.side != g_exit_side)
           { g_entries_blocked = true; return; }
         if(!Trade_CloseOwn(g_ctx, g_exit_ticket))
           { g_entries_blocked = true; return; }
         if(!Trade_ReadOwnBook(g_ctx, own, pending) || own != 0)
           { g_entries_blocked = true; return; }
        }
      const ulong completed_ticket = g_exit_ticket;
      g_exit_pending = false;
      g_exit_ticket = 0; g_exit_identifier = 0; g_exit_side = -1;
      g_entry_observed = 0; g_arm = 0;
      Signal_Log(g_ctx, "exit_intent_completed",
                 StringFormat("ticket=%I64u;owned=0;pending=%d;entries_blocked=%d",
                              completed_ticket, pending, g_entries_blocked));
      return;
     }
   MqlRates bars[];
   if(CopyRates(_Symbol, _Period, 1, 1000, bars)!=1000) { g_arm=0; return; }
   for(int i=0;i<1000;i++) if(!MathIsValidNumber(bars[i].low) || !MathIsValidNumber(bars[i].high) || !MathIsValidNumber(bars[i].close) || bars[i].low<=0 || bars[i].high<bars[i].low) { g_arm=0; return; }
   double f[],s[];
   ArraySetAsSeries(f,true); ArraySetAsSeries(s,true);
   if(CopyBuffer(g_fast,0,1,2,f)!=2 || CopyBuffer(g_slow,0,1,2,s)!=2) { g_arm=0; return; }
   if(!MathIsValidNumber(f[0]) || !MathIsValidNumber(f[1]) || !MathIsValidNumber(s[0]) || !MathIsValidNumber(s[1])) { g_arm=0; return; }
   double l1,l2,h1,h2; datetime lt,ht;
   if(!Pivots(bars,1000,l1,l2,h1,h2,lt,ht)) { g_arm=0; return; }
   datetime observation=bars[999].time;
   bool newhigh=g_high_seen>0 && ht>g_high_seen;
   bool newlow=g_low_seen>0 && lt>g_low_seen;
   if(ht>g_high_seen) g_high_seen=ht;
   if(lt>g_low_seen) g_low_seen=lt;
   bool up=f[0]>f[1] && s[0]>s[1], down=f[0]<f[1] && s[0]<s[1];
   bool crossup=f[1]<=s[1] && f[0]>s[0], crossdown=f[1]>=s[1] && f[0]<s[0];
   bool lowrise=l1>l2, highrise=h1>h2;
   if(crossup) g_arm=(up && lowrise ? 1 : 0);
   else if(crossdown) g_arm=(down && highrise ? -1 : 0);
   else if((g_arm==1 && (!up || f[0]<=s[0] || !lowrise)) || (g_arm==-1 && (!down || f[0]>=s[0] || !highrise))) g_arm=0;
   int own=0,pending=0;
   if(!Trade_ReadOwnBook(g_ctx,own,pending) || own>1) { g_entries_blocked=true; return; }
   STradePositionIdentity snap;
   bool heldlong=false,heldshort=false;
   if(own==1)
     {
      if(!Trade_ReadOwnIdentityAt(g_ctx,0,snap)) { g_entries_blocked=true; return; }
      heldlong=snap.side==POSITION_TYPE_BUY; heldshort=snap.side==POSITION_TYPE_SELL;
      if(!heldlong && !heldshort) { g_entries_blocked=true; return; }
     }
   // This is a first checked observation, NOT a fabricated broker entry time.
   // Keep entries blocked, but permit management at a subsequent fresh pivot.
   if(own==1 && g_entry_observed==0)
     {
      g_entries_blocked=true;
      g_entry_observed=observation;
      Signal_Log(g_ctx,"entry_boundary_unavailable","entries_blocked=1;management=observing");
     }
   bool exit_signal=own==1 && observation>g_entry_observed && ((heldlong && newhigh) || (heldshort && newlow));
   if(exit_signal)
     {
      g_exit_pending=true;
      g_exit_ticket=snap.ticket;
      g_exit_identifier=snap.identifier;
      g_exit_side=snap.side;
      if(Trade_CloseAllOwn(g_ctx)<own) { g_entries_blocked=true; return; }
      int remaining=0, remaining_pending=0;
      if(!Trade_ReadOwnBook(g_ctx,remaining,remaining_pending) || remaining!=0) { g_entries_blocked=true; return; }
      g_arm=0;
      g_entry_observed=0;
      g_exit_pending=false;
      g_exit_ticket=0; g_exit_identifier=0; g_exit_side=-1;
      Signal_Log(g_ctx,"SIGNAL_EVAL",StringFormat("bar_time=%s;shift=1;signal=none;exit=1;own_count=%d;max_positions=1;lot=0;p=2;e=1",TimeToString(observation,TIME_DATE|TIME_SECONDS),remaining));
      return;
     }
   if(own==1)
     {
      Signal_Log(g_ctx,"SIGNAL_EVAL",StringFormat("bar_time=%s;shift=1;signal=none;exit=0;own_count=%d;max_positions=1;lot=0;p=2;e=0",TimeToString(observation,TIME_DATE|TIME_SECONDS),own));
      return;
     }
   bool closed=false;
   if(own==0)
     {
      MqlRates current[];
      if(CopyRates(_Symbol,_Period,0,1,current)!=1 || !Trade_ReadOwnCloseBetween(g_ctx,current[0].time,TimeCurrent(),closed)) { g_entries_blocked=true; return; }
     }
   bool band=bars[999].close>=MathMin(f[0],s[0]) && bars[999].close<=MathMax(f[0],s[0]);
   bool pullup=bars[998].close > f[1] && bars[999].close <= f[0];
   bool pulldown=bars[998].close < f[1] && bars[999].close >= f[0];
   bool pullback=(g_arm==1 && pullup) || (g_arm==-1 && pulldown);
   bool ready=own==0 && pending==0 && !g_entries_blocked && !Trade_IsBlocked() && !closed && !crossup && !crossdown && band && pullback;
   MqlTick tick; double lot=0, sl=0;
   int direction=g_arm;
   bool quote_ok=false;
   bool stop_ok=false;
   bool lot_ok=false;
   if(direction!=0)
     {
      double grid=SymbolInfoDouble(_Symbol,SYMBOL_TRADE_TICK_SIZE);
      if(!SymbolInfoTick(_Symbol,tick) || tick.time<=0 || !MathIsValidNumber(tick.ask) || !MathIsValidNumber(tick.bid) || tick.bid<=0 || tick.ask<tick.bid || !MathIsValidNumber(grid) || grid<=0 || _Point<=0) direction=0;
      else
        {
         quote_ok=true;
         sl=direction==1 ? NormalizeDouble(MathFloor(l1/grid)*grid,_Digits) : NormalizeDouble(MathCeil(h1/grid)*grid,_Digits);
         stop_ok=direction==1 ? (sl>0 && sl<tick.bid) : sl>tick.ask;
         if(stop_ok)
           {
            double dist=direction==1 ? (tick.ask-sl)/_Point : (sl-tick.bid)/_Point;
            lot=Risk_LotForCashRisk(g_ctx,InpRiskPerTrade,dist);
            lot_ok=MathIsValidNumber(lot) && lot>0;
           }
        }
     }
   if(!ready || !quote_ok || !stop_ok || !lot_ok) direction=0;
   string signal=direction==1 ? "long" : (direction==-1 ? "short" : "none");
   Signal_Log(g_ctx,"SIGNAL_EVAL",StringFormat("bar_time=%s;shift=1;signal=%s;exit=0;own_count=%d;max_positions=1;lot=%.8f;a=%d;b=%d;u=%d;d=%d;l=%d;h=%d;x=%d;y=%d;p=1;q=%d;r=%d;t=%d;v=%d;n=%d;z=%d;c=%d",TimeToString(observation,TIME_DATE|TIME_SECONDS),signal,own,lot_ok ? lot : 0.0,g_arm,band,up,down,lowrise,highrise,pullup,pulldown,pending,quote_ok,stop_ok,lot_ok,own,!crossup && !crossdown,closed));
   if(direction==1)
     {
      g_arm=0;
      const ENUM_TRADE_MARKET_RESULT result=Trade_OpenLongChecked(g_ctx,lot,sl,0.0);
      if(result==TRADE_MARKET_FILLED || result==TRADE_MARKET_UNCERTAIN)
         g_entry_observed=observation;
      else g_entry_observed=0;
      if(result==TRADE_MARKET_UNCERTAIN || result==TRADE_MARKET_REFUSED_BLOCKED)
         g_entries_blocked=true;
      // A proven NO_MONEY refusal consumes this signal, not future signals.
      return;
     }
   if(direction==-1)
     {
      g_arm=0;
      const ENUM_TRADE_MARKET_RESULT result=Trade_OpenShortChecked(g_ctx,lot,sl,0.0);
      if(result==TRADE_MARKET_FILLED || result==TRADE_MARKET_UNCERTAIN)
         g_entry_observed=observation;
      else g_entry_observed=0;
      if(result==TRADE_MARKET_UNCERTAIN || result==TRADE_MARKET_REFUSED_BLOCKED)
         g_entries_blocked=true;
      // A proven NO_MONEY refusal consumes this signal, not future signals.
      return;
     }
  }
