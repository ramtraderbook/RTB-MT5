#property strict
#include "../Include/RTB/StrategyContext.mqh"
#include "../Include/RTB/PositionOwnership.mqh"
#include "../Include/RTB/RiskSizing.mqh"
#include "../Include/RTB/TradeManagement.mqh"
#include "../Include/RTB/SignalLogger.mqh"

// RTB_DEPENDENCY iATR PERIOD_CURRENT g_atr_handle 0 1 100
// RTB_DEPENDENCY iMA PERIOD_CURRENT g_ema_handle 0 1 1
input long InpMagicNumber = 2026111101;
input int InpMaxPositions = 1;
input double InpRiskPerTrade = 50.0;
input double InpFixedLot = 0.0;
input bool InpDiagnosticMode = false;
input int InpEntryLookback = 50;
input int InpExitEmaPeriod = 50;

SStrategyContext g_ctx;
int g_atr_handle = INVALID_HANDLE;
int g_ema_handle = INVALID_HANDLE;
bool g_uncertain = false;

int OnInit()
  {
   if(InpMaxPositions != 1 || InpFixedLot != 0.0 || !MathIsValidNumber(InpRiskPerTrade) || InpRiskPerTrade <= 0.0 || InpRiskPerTrade > 50.0 || InpEntryLookback < 10 || InpEntryLookback > 300 || InpExitEmaPeriod < 10 || InpExitEmaPeriod > 300)
      return INIT_PARAMETERS_INCORRECT;
   if(!Context_Init(g_ctx, InpMagicNumber, _Symbol, _Period, InpMaxPositions, InpDiagnosticMode)) return INIT_FAILED;
   g_atr_handle = iATR(_Symbol, _Period, 14);
   g_ema_handle = iMA(_Symbol, _Period, InpExitEmaPeriod, 0, MODE_EMA, PRICE_CLOSE);
   if(g_atr_handle == INVALID_HANDLE || g_ema_handle == INVALID_HANDLE) return INIT_FAILED;
   return INIT_SUCCEEDED;
  }

void OnDeinit(const int reason)
  {
   if(g_atr_handle != INVALID_HANDLE) IndicatorRelease(g_atr_handle);
   if(g_ema_handle != INVALID_HANDLE) IndicatorRelease(g_ema_handle);
  }

void OnTick()
  {
   if(!Context_IsNewBar(g_ctx)) return;
   MqlRates last[];
   if(CopyRates(_Symbol, _Period, 1, 1, last) != 1 || !MathIsValidNumber(last[0].close) || last[0].close <= 0.0) { Signal_Log(g_ctx, "close_unavailable", "shift=1"); return; }
   double ema[];
   ArraySetAsSeries(ema, true);
   if(CopyBuffer(g_ema_handle, 0, 1, 1, ema) != 1 || !MathIsValidNumber(ema[0]) || ema[0] <= 0.0) { Signal_Log(g_ctx, "ema_unavailable", "shift=1"); return; }
   int own = 0, pending = 0;
   if(!Trade_ReadOwnBook(g_ctx, own, pending)) { g_uncertain = true; return; }
   if(own > 1) { g_uncertain = true; return; }
   STradeStopSnapshot snap;
   bool held_long = false, held_short = false;
   if(own == 1)
     {
      if(!Trade_ReadOwnStopAt(g_ctx, 0, snap)) { g_uncertain = true; return; }
      held_long = snap.side == POSITION_TYPE_BUY;
      held_short = snap.side == POSITION_TYPE_SELL;
      if(!held_long && !held_short) { g_uncertain = true; return; }
     }
   bool long_exit = held_long && last[0].close < ema[0];
   bool short_exit = held_short && last[0].close > ema[0];
   if(long_exit || short_exit)
     {
      if(Trade_CloseAllOwn(g_ctx) < own) { g_uncertain = true; return; }
      Signal_Log(g_ctx, "SIGNAL_EVAL", StringFormat("bar_time=%s;shift=1;signal=none;exit=1;own_count=%d;max_positions=%d;lot=0;long_exit=%d;held=1", TimeToString(last[0].time, TIME_DATE | TIME_SECONDS), own, InpMaxPositions, long_exit ? 1 : 0));
      return;
     }
   MqlTick tick;
   if(!SymbolInfoTick(_Symbol, tick) || tick.time <= 0 || !MathIsValidNumber(tick.ask) || !MathIsValidNumber(tick.bid) || tick.bid <= 0 || tick.ask < tick.bid || _Point <= 0) return;
   MqlRates bars[];
   ArraySetAsSeries(bars, true);
   int count = InpEntryLookback + 1;
   if(CopyRates(_Symbol, _Period, 1, count, bars) != count) return;
   double atr[];
   ArraySetAsSeries(atr, true);
   if(CopyBuffer(g_atr_handle, 0, 1, 100, atr) != 100) return;
   double sum = 0.0;
   for(int i = 0; i < 100; i++) { if(!MathIsValidNumber(atr[i]) || atr[i] <= 0.0) return; sum += atr[i]; }
   double highest = bars[1].high, lowest = bars[1].low;
   for(int i = 1; i < count; i++)
     {
      if(!MathIsValidNumber(bars[i].high) || !MathIsValidNumber(bars[i].low) || bars[i].low <= 0.0 || bars[i].high < bars[i].low) return;
      highest = MathMax(highest, bars[i].high);
      lowest = MathMin(lowest, bars[i].low);
     }
   bool breakout_up = bars[0].close > highest;
   bool breakout_down = bars[0].close < lowest;
   bool atr_ok = atr[0] >= sum / 100.0;
   bool long_setup = breakout_up && atr_ok && bars[0].close > ema[0];
   bool short_setup = breakout_down && atr_ok && bars[0].close < ema[0];
   bool closed_this_bar = false;
   if(own == 0)
     {
      datetime now = TimeCurrent();
      MqlRates current[];
      if(CopyRates(_Symbol, _Period, 0, 1, current) != 1) return;
      if(own == 0 && !Trade_ReadOwnCloseBetween(g_ctx, current[0].time, now, closed_this_bar)) { g_uncertain = true; return; }
     }
   bool free_slot = own == 0 && pending == 0 && !g_uncertain && !closed_this_bar;
   bool exited = false;
   double tick_size = SymbolInfoDouble(_Symbol, SYMBOL_TRADE_TICK_SIZE);
   if(!MathIsValidNumber(tick_size) || tick_size <= 0.0) return;
   double long_sl = NormalizeDouble(MathFloor((tick.ask - 2.0 * atr[0]) / tick_size) * tick_size, _Digits);
   double short_sl = NormalizeDouble(MathCeil((tick.bid + 2.0 * atr[0]) / tick_size) * tick_size, _Digits);
   bool want_long = long_setup && free_slot && long_sl > 0.0 && long_sl < tick.bid;
   bool want_short = short_setup && free_slot && short_sl > tick.ask;
   double dist = want_long ? (tick.ask - long_sl) / _Point : (short_sl - tick.bid) / _Point;
   double lot = (want_long || want_short) ? Risk_LotForCashRisk(g_ctx, InpRiskPerTrade, dist) : 0.0;
   bool risk_ok = MathIsValidNumber(lot) && lot > 0.0;
   string signal = want_long && risk_ok ? "long" : (want_short && risk_ok ? "short" : "none");
   Signal_Log(g_ctx, "SIGNAL_EVAL", StringFormat("bar_time=%s;shift=1;signal=%s;exit=%d;own_count=%d;max_positions=%d;lot=%.8f;long_setup=%d;short_setup=%d;free_slot=%d;risk_ok=%d;atr_ok=%d;breakout_up=%d;long_exit=%d;held=%d", TimeToString(bars[0].time, TIME_DATE | TIME_SECONDS), signal, exited ? 1 : 0, own, InpMaxPositions, signal == "none" ? 0.0 : lot, long_setup ? 1 : 0, short_setup ? 1 : 0, free_slot ? 1 : 0, risk_ok ? 1 : 0, atr_ok ? 1 : 0, breakout_up ? 1 : 0, long_exit ? 1 : 0, own > 0 ? 1 : 0));
   if(signal == "long") { if(!Trade_OpenLong(g_ctx, lot, long_sl, 0.0)) Signal_Log(g_ctx, "entry_refused", "side=long"); return; }
   if(signal == "short") { if(!Trade_OpenShort(g_ctx, lot, short_sl, 0.0)) Signal_Log(g_ctx, "entry_refused", "side=short"); return; }
  }
