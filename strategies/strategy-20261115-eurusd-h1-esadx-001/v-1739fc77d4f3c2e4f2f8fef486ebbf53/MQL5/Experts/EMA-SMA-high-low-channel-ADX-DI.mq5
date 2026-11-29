#property strict
#include "../Include/RTB/StrategyContext.mqh"
#include "../Include/RTB/PositionOwnership.mqh"
#include "../Include/RTB/RiskSizing.mqh"
#include "../Include/RTB/TradeManagement.mqh"
#include "../Include/RTB/SignalLogger.mqh"

// RTB_DEPENDENCY EMA PERIOD_CURRENT g_ema 0 1 2
// RTB_DEPENDENCY SMAH PERIOD_CURRENT g_high 0 1 2
// RTB_DEPENDENCY SMAL PERIOD_CURRENT g_low 0 1 2
// RTB_DEPENDENCY ADX PERIOD_CURRENT g_adx 0 1 2
// RTB_DEPENDENCY PLUSDI PERIOD_CURRENT g_adx 1 1 4
// RTB_DEPENDENCY MINUSDI PERIOD_CURRENT g_adx 2 1 4

input long InpMagicNumber = 2026111501;
input int InpMaxPositions = 1;
input double InpRiskPerTrade = 50.0;
input double InpFixedLot = 0.0;
input bool InpDiagnosticMode = false;
input int ema_period = 8;
input int buy_sl_offset_pips = 10;
input int sell_sl_offset_pips = 15;
input int adx_level = 15;
input int di_cross_window = 3;

SStrategyContext g_ctx;
int g_ema = INVALID_HANDLE;
int g_high = INVALID_HANDLE;
int g_low = INVALID_HANDLE;
int g_adx = INVALID_HANDLE;
bool g_uncertain = false;

int OnInit()
  {
   if(InpMaxPositions != 1 || InpFixedLot != 0.0 || !(InpRiskPerTrade > 0.0) || ema_period < 1 || buy_sl_offset_pips < 1 || sell_sl_offset_pips < 1 || adx_level < 1 || di_cross_window < 1 || di_cross_window > 3)
      return INIT_PARAMETERS_INCORRECT;
   if(!Context_Init(g_ctx, InpMagicNumber, _Symbol, _Period, InpMaxPositions, InpDiagnosticMode))
      return INIT_FAILED;
   g_ema = iMA(_Symbol, _Period, ema_period, 0, MODE_EMA, PRICE_CLOSE);
   if(g_ema == INVALID_HANDLE) return INIT_FAILED;
   g_high = iMA(_Symbol, _Period, 21, 0, MODE_SMA, PRICE_HIGH);
   if(g_high == INVALID_HANDLE) return INIT_FAILED;
   g_low = iMA(_Symbol, _Period, 21, 0, MODE_SMA, PRICE_LOW);
   if(g_low == INVALID_HANDLE) return INIT_FAILED;
   g_adx = iADX(_Symbol, _Period, 14);
   if(g_adx == INVALID_HANDLE) return INIT_FAILED;
   return INIT_SUCCEEDED;
  }

void OnDeinit(const int reason)
  {
   if(g_ema != INVALID_HANDLE) IndicatorRelease(g_ema);
   if(g_high != INVALID_HANDLE) IndicatorRelease(g_high);
   if(g_low != INVALID_HANDLE) IndicatorRelease(g_low);
   if(g_adx != INVALID_HANDLE) IndicatorRelease(g_adx);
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
   double ema[], high[], low[], adx[], plus[], minus[];
   ArraySetAsSeries(ema, true); ArraySetAsSeries(high, true); ArraySetAsSeries(low, true);
   ArraySetAsSeries(adx, true); ArraySetAsSeries(plus, true); ArraySetAsSeries(minus, true);
   if(CopyBuffer(g_ema, 0, 1, 2, ema) != 2 || CopyBuffer(g_high, 0, 1, 2, high) != 2 || CopyBuffer(g_low, 0, 1, 2, low) != 2 || CopyBuffer(g_adx, 0, 1, 2, adx) != 2 || CopyBuffer(g_adx, 1, 1, 4, plus) != 4 || CopyBuffer(g_adx, 2, 1, 4, minus) != 4) return;
   for(int i = 0; i < 4; i++)
     {
      if(!MathIsValidNumber(plus[i]) || !MathIsValidNumber(minus[i]) || plus[i] < 0 || minus[i] < 0) return;
      if(i < 2 && (!MathIsValidNumber(ema[i]) || !MathIsValidNumber(high[i]) || !MathIsValidNumber(low[i]) || !MathIsValidNumber(adx[i]) || ema[i] <= 0 || high[i] <= 0 || low[i] <= 0 || adx[i] < 0)) return;
     }
   MqlRates bars[];
   ArraySetAsSeries(bars, true);
   if(CopyRates(_Symbol, _Period, 1, 1, bars) != 1 || !MathIsValidNumber(bars[0].close) || bars[0].close <= 0) return;
   bool up_cross = false, down_cross = false;
   for(int i = 0; i < di_cross_window; i++)
     {
      if(plus[i] > minus[i] && plus[i + 1] <= minus[i + 1]) up_cross = true;
      if(minus[i] > plus[i] && minus[i + 1] <= plus[i + 1]) down_cross = true;
     }
   bool rising = adx[0] > adx_level && adx[0] > adx[1];
   bool ema_up = ema[1] <= high[1] && ema[0] > high[0];
   bool ema_down = ema[1] >= low[1] && ema[0] < low[0];
   bool close_up = bars[0].close > high[0], close_down = bars[0].close < low[0];
   bool di_up = up_cross && plus[0] > minus[0], di_down = down_cross && minus[0] > plus[0];
   bool long_setup = ema_up && close_up && rising && di_up;
   bool short_setup = ema_down && close_down && rising && di_down;
   double pip = (_Digits == 3 || _Digits == 5) ? 10 * _Point : _Point;
   double long_sl = NormalizeDouble(low[0] - buy_sl_offset_pips * pip, _Digits);
   double short_sl = NormalizeDouble(high[0] + sell_sl_offset_pips * pip, _Digits);
   bool reverse = (side == 1 && short_setup) || (side == -1 && long_setup);
   if(own == 1 && !reverse)
     {
      double trail = side == 1 ? long_sl : short_sl;
      if((side == 1 && trail > snap.sl) || (side == -1 && trail < snap.sl))
        {
         if(!Trade_TightenOwnStop(g_ctx, trail)) Signal_Log(g_ctx, "trail_refused", "");
        }
     }
   bool exited = false;
   if(reverse)
     {
      if(Trade_CloseAllOwn(g_ctx) < 1) Signal_Log(g_ctx, "close_refused", "");
      int after = 0, after_pending = 0;
      if(!Trade_ReadOwnBook(g_ctx, after, after_pending)) { g_uncertain = true; return; }
      if(after != 0 || after_pending != 0) return;
      own = 0;
      exited = true;
     }
   bool can_long = !g_uncertain && !Trade_IsBlocked() && own == 0 && long_sl > 0 && long_sl < tick.bid;
   bool can_short = !g_uncertain && !Trade_IsBlocked() && own == 0 && short_sl > tick.ask;
   double lot = 0;
   if(long_setup && can_long) lot = Risk_LotForCashRisk(g_ctx, InpRiskPerTrade, (tick.ask - long_sl) / _Point);
   else if(short_setup && can_short) lot = Risk_LotForCashRisk(g_ctx, InpRiskPerTrade, (short_sl - tick.bid) / _Point);
   bool risk_ok = MathIsValidNumber(lot) && lot > 0;
   string signal = long_setup && can_long && risk_ok ? "long" : (short_setup && can_short && risk_ok ? "short" : "none");
   Signal_Log(g_ctx, "SIGNAL_EVAL", StringFormat("bar_time=%s;shift=1;signal=%s;own_count=%d;max_positions=%d;lot=%.8f;ema_up=%d;ema_down=%d;close_up=%d;close_down=%d;adx_rising=%d;di_up=%d;di_down=%d;long_setup=%d;short_setup=%d;can_long=%d;can_short=%d;risk_ok=%d;exit=%d;exit_requested=%d", TimeToString(bars[0].time, TIME_DATE | TIME_SECONDS), signal, own, InpMaxPositions, signal == "none" ? 0.0 : lot, ema_up ? 1 : 0, ema_down ? 1 : 0, close_up ? 1 : 0, close_down ? 1 : 0, rising ? 1 : 0, di_up ? 1 : 0, di_down ? 1 : 0, long_setup ? 1 : 0, short_setup ? 1 : 0, can_long ? 1 : 0, can_short ? 1 : 0, risk_ok ? 1 : 0, exited ? 1 : 0, reverse ? 1 : 0));
   if(signal == "long")
     {
      if(!Trade_OpenLong(g_ctx, lot, long_sl, 0.0)) Signal_Log(g_ctx, "order_refused", "long");
     }
   else if(signal == "short")
     {
      if(!Trade_OpenShort(g_ctx, lot, short_sl, 0.0)) Signal_Log(g_ctx, "order_refused", "short");
     }
  }
