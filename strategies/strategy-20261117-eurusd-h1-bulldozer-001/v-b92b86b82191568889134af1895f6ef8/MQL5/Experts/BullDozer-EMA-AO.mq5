#property strict
#include "../Include/RTB/StrategyContext.mqh"
#include "../Include/RTB/PositionOwnership.mqh"
#include "../Include/RTB/RiskSizing.mqh"
#include "../Include/RTB/TradeManagement.mqh"
#include "../Include/RTB/SignalLogger.mqh"

// RTB_DEPENDENCY EMA_FAST PERIOD_CURRENT g_fast 0 1 2
// RTB_DEPENDENCY EMA_SLOW PERIOD_CURRENT g_slow 0 1 2
// RTB_DEPENDENCY AO PERIOD_CURRENT g_ao 0 1 2

input long InpMagicNumber = 2026111701;
input int InpMaxPositions = 1;
input double InpRiskPerTrade = 50.0;
input double InpFixedLot = 0.0;
input bool InpDiagnosticMode = false;
input int ema_fast = 21;
input int ema_slow = 70;
input int sl_pips = 40;

SStrategyContext g_ctx;
int g_fast = INVALID_HANDLE;
int g_slow = INVALID_HANDLE;
int g_ao = INVALID_HANDLE;
bool g_uncertain = false;

int OnInit()
  {
   if(InpMaxPositions != 1 || InpFixedLot != 0.0 || !(InpRiskPerTrade > 0.0) || ema_fast != 21 || ema_slow < 1 || sl_pips < 1) return INIT_PARAMETERS_INCORRECT;
   if(!Context_Init(g_ctx, InpMagicNumber, _Symbol, _Period, InpMaxPositions, InpDiagnosticMode)) return INIT_FAILED;
   g_fast = iMA(_Symbol, _Period, ema_fast, 0, MODE_EMA, PRICE_CLOSE);
   if(g_fast == INVALID_HANDLE) return INIT_FAILED;
   g_slow = iMA(_Symbol, _Period, ema_slow, 0, MODE_EMA, PRICE_CLOSE);
   if(g_slow == INVALID_HANDLE) return INIT_FAILED;
   g_ao = iAO(_Symbol, _Period);
   if(g_ao == INVALID_HANDLE) return INIT_FAILED;
   return INIT_SUCCEEDED;
  }

void OnDeinit(const int reason)
  {
   if(g_fast != INVALID_HANDLE) IndicatorRelease(g_fast);
   if(g_slow != INVALID_HANDLE) IndicatorRelease(g_slow);
   if(g_ao != INVALID_HANDLE) IndicatorRelease(g_ao);
  }

void OnTick()
  {
   if(!Context_IsNewBar(g_ctx)) return;
   MqlTick tick;
   if(!SymbolInfoTick(_Symbol, tick) || !MathIsValidNumber(tick.bid) || !MathIsValidNumber(tick.ask) || tick.bid <= 0 || tick.ask < tick.bid || _Point <= 0) return;
   int own = 0, pending = 0;
   if(!Trade_ReadOwnBook(g_ctx, own, pending) || own > 1 || pending != 0) { g_uncertain = true; return; }
   int side = 0;
   STradeStopSnapshot snap;
   if(own == 1)
     {
      if(!Trade_ReadOwnStopAt(g_ctx, 0, snap)) { g_uncertain = true; return; }
      side = snap.side == POSITION_TYPE_BUY ? 1 : (snap.side == POSITION_TYPE_SELL ? -1 : 0);
      if(side == 0) { g_uncertain = true; return; }
     }
   double fast[], slow[], ao[];
   ArraySetAsSeries(fast, true); ArraySetAsSeries(slow, true); ArraySetAsSeries(ao, true);
   if(CopyBuffer(g_fast, 0, 1, 2, fast) != 2 || CopyBuffer(g_slow, 0, 1, 2, slow) != 2 || CopyBuffer(g_ao, 0, 1, 2, ao) != 2) return;
   for(int i = 0; i < 2; i++)
      if(!MathIsValidNumber(fast[i]) || !MathIsValidNumber(slow[i]) || !MathIsValidNumber(ao[i]) || fast[i] <= 0 || slow[i] <= 0) return;
   MqlRates bars[];
   ArraySetAsSeries(bars, true);
   if(CopyRates(_Symbol, _Period, 1, 1, bars) != 1 || !MathIsValidNumber(bars[0].close) || bars[0].close <= 0) return;
   bool long_setup = bars[0].close > slow[0] && fast[0] < slow[0] && ao[0] > ao[1];
   bool short_setup = bars[0].close < slow[0] && fast[0] > slow[0] && ao[0] < ao[1];
   bool ao_red = ao[0] < ao[1];
   bool exit_requested = (side == 1 && ao[1] >= 0 && ao[0] < 0) || (side == -1 && ao[1] <= 0 && ao[0] > 0);
   double pip = (_Digits == 3 || _Digits == 5) ? 10 * _Point : _Point;
   double distance = sl_pips * pip;
   bool exited = false;
   if(own == 1 && !exit_requested)
     {
      double trail = NormalizeDouble(side == 1 ? bars[0].close - distance : bars[0].close + distance, _Digits);
      if((side == 1 && trail > snap.sl) || (side == -1 && trail < snap.sl))
         if(!Trade_TightenOwnStop(g_ctx, trail)) Signal_Log(g_ctx, "trail_refused", "reason=trail");
     }
   if(exit_requested)
     {
      if(Trade_CloseAllOwn(g_ctx) < 1) Signal_Log(g_ctx, "close_refused", "reason=close");
      int after = 0, after_pending = 0;
      if(!Trade_ReadOwnBook(g_ctx, after, after_pending)) { g_uncertain = true; return; }
      if(after != 0 || after_pending != 0) return;
      own = 0; exited = true;
     }
   double long_sl = NormalizeDouble(tick.ask - distance, _Digits);
   double short_sl = NormalizeDouble(tick.bid + distance, _Digits);
   long stops = 0;
   if(!SymbolInfoInteger(_Symbol, SYMBOL_TRADE_STOPS_LEVEL, stops) || stops < 0) return;
   bool can_long = !g_uncertain && !Trade_IsBlocked() && own == 0 && (!exited || side == -1) && long_sl > 0 && long_sl < tick.bid && tick.bid - long_sl >= stops * _Point;
   bool can_short = !g_uncertain && !Trade_IsBlocked() && own == 0 && (!exited || side == 1) && short_sl > tick.ask && short_sl - tick.ask >= stops * _Point;
   double lot = 0;
   if(long_setup && can_long) lot = Risk_LotForCashRisk(g_ctx, InpRiskPerTrade, (tick.ask - long_sl) / _Point);
   else if(short_setup && can_short) lot = Risk_LotForCashRisk(g_ctx, InpRiskPerTrade, (short_sl - tick.bid) / _Point);
   bool risk_ok = MathIsValidNumber(lot) && lot > 0;
   string signal = long_setup && can_long && risk_ok ? "long" : (short_setup && can_short && risk_ok ? "short" : "none");
   Signal_Log(g_ctx, "SIGNAL_EVAL", StringFormat("bar_time=%s;shift=1;signal=%s;own_count=%d;max_positions=%d;lot=%.8f;long_setup=%d;short_setup=%d;ao_red=%d;price_above=%d;fast_below=%d;can_long=%d;can_short=%d;risk_ok=%d;exit=%d;exit_requested=%d", TimeToString(bars[0].time, TIME_DATE | TIME_SECONDS), signal, own, InpMaxPositions, signal == "none" ? 0.0 : lot, long_setup ? 1 : 0, short_setup ? 1 : 0, ao_red ? 1 : 0, bars[0].close > slow[0] ? 1 : 0, fast[0] < slow[0] ? 1 : 0, can_long ? 1 : 0, can_short ? 1 : 0, risk_ok ? 1 : 0, exited ? 1 : 0, exit_requested ? 1 : 0));
   if(signal == "long")
     {
      if(!Trade_OpenLong(g_ctx, lot, long_sl, 0.0)) Signal_Log(g_ctx, "order_refused", "side=long");
     }
   else if(signal == "short")
     {
      if(!Trade_OpenShort(g_ctx, lot, short_sl, 0.0)) Signal_Log(g_ctx, "order_refused", "side=short");
     }
  }
