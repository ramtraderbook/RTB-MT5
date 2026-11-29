#property strict
#include "../Include/RTB/StrategyContext.mqh"
#include "../Include/RTB/PositionOwnership.mqh"
#include "../Include/RTB/RiskSizing.mqh"
#include "../Include/RTB/TradeManagement.mqh"
#include "../Include/RTB/SignalLogger.mqh"

// RTB_DEPENDENCY RSI_FAST PERIOD_CURRENT g_fast 0 1 2
// RTB_DEPENDENCY RSI_MID PERIOD_CURRENT g_mid 0 1 2
// RTB_DEPENDENCY RSI_SLOW PERIOD_CURRENT g_slow 0 1 2
// RTB_DEPENDENCY SMA PERIOD_CURRENT g_sma 0 1 2

input long InpMagicNumber = 2026111601;
input int InpMaxPositions = 1;
input double InpRiskPerTrade = 50.0;
input double InpFixedLot = 0.0;
input bool InpDiagnosticMode = false;
input int sma_period = 9;
input int sl_offset_pips = 15;
input int rsi_fast = 8;
input int rsi_mid = 14;
input int rsi_slow = 19;
input int hold_level = 50;

SStrategyContext g_ctx;
int g_fast = INVALID_HANDLE;
int g_mid = INVALID_HANDLE;
int g_slow = INVALID_HANDLE;
int g_sma = INVALID_HANDLE;
bool g_uncertain = false;

int OnInit()
  {
   if(InpMaxPositions != 1 || InpFixedLot != 0.0 || !(InpRiskPerTrade > 0.0) || sma_period < 1 || sl_offset_pips < 1 || rsi_fast < 1 || rsi_mid < 1 || rsi_slow < 1 || hold_level < 0 || hold_level > 100)
      return INIT_PARAMETERS_INCORRECT;
   if(!Context_Init(g_ctx, InpMagicNumber, _Symbol, _Period, InpMaxPositions, InpDiagnosticMode)) return INIT_FAILED;
   g_fast = iRSI(_Symbol, _Period, rsi_fast, PRICE_CLOSE);
   if(g_fast == INVALID_HANDLE) return INIT_FAILED;
   g_mid = iRSI(_Symbol, _Period, rsi_mid, PRICE_CLOSE);
   if(g_mid == INVALID_HANDLE) return INIT_FAILED;
   g_slow = iRSI(_Symbol, _Period, rsi_slow, PRICE_CLOSE);
   if(g_slow == INVALID_HANDLE) return INIT_FAILED;
   g_sma = iMA(_Symbol, _Period, sma_period, 0, MODE_SMA, PRICE_CLOSE);
   if(g_sma == INVALID_HANDLE) return INIT_FAILED;
   return INIT_SUCCEEDED;
  }

void OnDeinit(const int reason)
  {
   if(g_fast != INVALID_HANDLE) IndicatorRelease(g_fast);
   if(g_mid != INVALID_HANDLE) IndicatorRelease(g_mid);
   if(g_slow != INVALID_HANDLE) IndicatorRelease(g_slow);
   if(g_sma != INVALID_HANDLE) IndicatorRelease(g_sma);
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
   double fast[], mid[], slow[], sma[];
   ArraySetAsSeries(fast, true); ArraySetAsSeries(mid, true);
   ArraySetAsSeries(slow, true); ArraySetAsSeries(sma, true);
   if(CopyBuffer(g_fast, 0, 1, 2, fast) != 2 || CopyBuffer(g_mid, 0, 1, 2, mid) != 2 || CopyBuffer(g_slow, 0, 1, 2, slow) != 2 || CopyBuffer(g_sma, 0, 1, 2, sma) != 2) return;
   for(int i = 0; i < 2; i++)
      if(!MathIsValidNumber(fast[i]) || !MathIsValidNumber(mid[i]) || !MathIsValidNumber(slow[i]) || !MathIsValidNumber(sma[i]) || fast[i] < 0 || fast[i] > 100 || mid[i] < 0 || mid[i] > 100 || slow[i] < 0 || slow[i] > 100 || sma[i] <= 0) return;
   MqlRates bars[];
   ArraySetAsSeries(bars, true);
   if(CopyRates(_Symbol, _Period, 1, 1, bars) != 1 || !MathIsValidNumber(bars[0].close) || bars[0].close <= 0) return;
   bool order_up = slow[0] < mid[0] && mid[0] < fast[0];
   bool order_up_prev = slow[1] < mid[1] && mid[1] < fast[1];
   bool order_down = fast[0] < mid[0] && mid[0] < slow[0];
   bool order_down_prev = fast[1] < mid[1] && mid[1] < slow[1];
   bool close_above_sma = bars[0].close > sma[0], close_below_sma = bars[0].close < sma[0];
   bool sma_rising = sma[0] > sma[1], sma_falling = sma[0] < sma[1];
   bool long_setup = close_above_sma && order_up && !order_up_prev && sma_rising;
   bool short_setup = close_below_sma && order_down && !order_down_prev && sma_falling;
   double pip = (_Digits == 3 || _Digits == 5) ? 10 * _Point : _Point;
   double long_sl = NormalizeDouble(sma[0] - sl_offset_pips * pip, _Digits);
   double short_sl = NormalizeDouble(sma[0] + sl_offset_pips * pip, _Digits);
   bool hold_blocked = (side == 1 && mid[0] > hold_level) || (side == -1 && mid[0] < hold_level);
   bool reverse = !hold_blocked && ((side == 1 && short_setup) || (side == -1 && long_setup));
   if(own == 1 && !reverse)
     {
      double trail = side == 1 ? long_sl : short_sl;
      if((side == 1 && trail > snap.sl) || (side == -1 && trail < snap.sl))
         if(!Trade_TightenOwnStop(g_ctx, trail)) Signal_Log(g_ctx, "trail_refused", "reason=trail");
     }
   bool exited = false;
   if(reverse)
     {
      if(Trade_CloseAllOwn(g_ctx) < 1) Signal_Log(g_ctx, "close_refused", "reason=close");
      int after = 0, after_pending = 0;
      if(!Trade_ReadOwnBook(g_ctx, after, after_pending)) { g_uncertain = true; return; }
      if(after != 0 || after_pending != 0) return;
      own = 0; exited = true;
     }
   bool can_long = !g_uncertain && !Trade_IsBlocked() && own == 0 && long_sl > 0 && long_sl < tick.bid;
   bool can_short = !g_uncertain && !Trade_IsBlocked() && own == 0 && short_sl > tick.ask;
   double lot = 0;
   if(long_setup && can_long) lot = Risk_LotForCashRisk(g_ctx, InpRiskPerTrade, (tick.ask - long_sl) / _Point);
   else if(short_setup && can_short) lot = Risk_LotForCashRisk(g_ctx, InpRiskPerTrade, (short_sl - tick.bid) / _Point);
   bool risk_ok = MathIsValidNumber(lot) && lot > 0;
   string signal = long_setup && can_long && risk_ok ? "long" : (short_setup && can_short && risk_ok ? "short" : "none");
   Signal_Log(g_ctx, "SIGNAL_EVAL", StringFormat("bar_time=%s;shift=1;signal=%s;own_count=%d;max_positions=%d;lot=%.8f;close_above_sma=%d;close_below_sma=%d;order_up=%d;order_up_prev=%d;order_down=%d;order_down_prev=%d;sma_rising=%d;sma_falling=%d;rsi_mid=%.8f;hold_blocked=%d;long_setup=%d;short_setup=%d;can_long=%d;can_short=%d;risk_ok=%d;exit=%d;exit_requested=%d", TimeToString(bars[0].time, TIME_DATE | TIME_SECONDS), signal, own, InpMaxPositions, signal == "none" ? 0.0 : lot, close_above_sma ? 1 : 0, close_below_sma ? 1 : 0, order_up ? 1 : 0, order_up_prev ? 1 : 0, order_down ? 1 : 0, order_down_prev ? 1 : 0, sma_rising ? 1 : 0, sma_falling ? 1 : 0, mid[0], hold_blocked ? 1 : 0, long_setup ? 1 : 0, short_setup ? 1 : 0, can_long ? 1 : 0, can_short ? 1 : 0, risk_ok ? 1 : 0, exited ? 1 : 0, reverse ? 1 : 0));
   if(signal == "long")
     {
      if(!Trade_OpenLong(g_ctx, lot, long_sl, 0.0)) Signal_Log(g_ctx, "order_refused", "side=long");
     }
   else if(signal == "short")
     {
      if(!Trade_OpenShort(g_ctx, lot, short_sl, 0.0)) Signal_Log(g_ctx, "order_refused", "side=short");
     }
  }
