#include "../Include/RTB/StrategyContext.mqh"
#include "../Include/RTB/PositionOwnership.mqh"
#include "../Include/RTB/RiskSizing.mqh"
#include "../Include/RTB/TradeManagement.mqh"
#include "../Include/RTB/SignalLogger.mqh"

// RTB_DEPENDENCY EMA PERIOD_CURRENT g_fast 0 1 6
// RTB_DEPENDENCY LWMA75 PERIOD_CURRENT g_slow75 0 1 76
// RTB_DEPENDENCY LWMA85 PERIOD_CURRENT g_slow85 0 1 86
// RTB_DEPENDENCY MACD_MAIN PERIOD_CURRENT g_macd 0 1 27
// RTB_DEPENDENCY ATR PERIOD_CURRENT g_atr 0 1 15
input long InpMagicNumber = 20261029;
input int InpMaxPositions = 1;
input double InpRiskPerTrade = 50.0;
input double InpFixedLot = 0.0;
input bool InpDiagnosticMode = false;
input double InpStopATRMultiple = 2.0;
SStrategyContext g_ctx;
int g_fast = INVALID_HANDLE;
int g_slow75 = INVALID_HANDLE;
int g_slow85 = INVALID_HANDLE;
int g_macd = INVALID_HANDLE;
int g_atr = INVALID_HANDLE;

int OnInit()
  {
   if(!Context_Init(g_ctx, InpMagicNumber, _Symbol, _Period, InpMaxPositions, InpDiagnosticMode)) return INIT_FAILED;
   if(InpMaxPositions != 1 || !MathIsValidNumber(InpRiskPerTrade) || InpRiskPerTrade <= 0 || InpFixedLot != 0.0 || !MathIsValidNumber(InpStopATRMultiple) || InpStopATRMultiple <= 0) return INIT_FAILED;
   g_fast = iMA(_Symbol, _Period, 5, 0, MODE_EMA, PRICE_CLOSE);
   g_slow75 = iMA(_Symbol, _Period, 75, 0, MODE_LWMA, PRICE_LOW);
   g_slow85 = iMA(_Symbol, _Period, 85, 0, MODE_LWMA, PRICE_LOW);
   g_macd = iMACD(_Symbol, _Period, 15, 26, 1, PRICE_CLOSE);
   g_atr = iATR(_Symbol, _Period, 14);
   if(g_fast == INVALID_HANDLE || g_slow75 == INVALID_HANDLE || g_slow85 == INVALID_HANDLE || g_macd == INVALID_HANDLE || g_atr == INVALID_HANDLE) return INIT_FAILED;
   return INIT_SUCCEEDED;
  }
void OnDeinit(const int reason)
  {
   if(g_fast != INVALID_HANDLE) IndicatorRelease(g_fast);
   if(g_slow75 != INVALID_HANDLE) IndicatorRelease(g_slow75);
   if(g_slow85 != INVALID_HANDLE) IndicatorRelease(g_slow85);
   if(g_macd != INVALID_HANDLE) IndicatorRelease(g_macd);
   if(g_atr != INVALID_HANDLE) IndicatorRelease(g_atr);
  }
void OnTick()
  {
   if(!Context_IsNewBar(g_ctx)) return;
   double f[], a[], b[], m[], v[];
   ArraySetAsSeries(f, true); ArraySetAsSeries(a, true); ArraySetAsSeries(b, true); ArraySetAsSeries(m, true); ArraySetAsSeries(v, true);
   if(CopyBuffer(g_fast, 0, 1, 2, f) != 2 || CopyBuffer(g_slow75, 0, 1, 2, a) != 2 || CopyBuffer(g_slow85, 0, 1, 2, b) != 2 || CopyBuffer(g_macd, 0, 1, 2, m) != 2 || CopyBuffer(g_atr, 0, 1, 1, v) != 1) return;
   if(!MathIsValidNumber(f[0]) || !MathIsValidNumber(f[1]) || !MathIsValidNumber(a[0]) || !MathIsValidNumber(a[1]) || !MathIsValidNumber(b[0]) || !MathIsValidNumber(b[1]) || !MathIsValidNumber(m[0]) || !MathIsValidNumber(m[1]) || !MathIsValidNumber(v[0]) || v[0] <= 0) return;
   int own = 0, pending = 0;
   if(!Trade_ReadOwnBook(g_ctx, own, pending) || own > 1 || pending != 0) return;
   bool has_close = false;
   datetime current_bar = iTime(_Symbol, _Period, 0);
   if(current_bar <= 0 || !Trade_ReadOwnCloseBetween(g_ctx, current_bar, TimeCurrent(), has_close)) return;
   bool up = f[1] < a[1] && f[1] < b[1] && f[0] > a[0] && f[0] > b[0];
   bool down = f[1] > a[1] && f[1] > b[1] && f[0] < a[0] && f[0] < b[0];
   bool partial = f[1] > MathMin(a[1], b[1]) && f[1] < MathMax(a[1], b[1]) && f[0] > a[0] && f[0] > b[0];
   bool long_open = false, short_open = false;
   if(own == 1)
     {
      STradeStopSnapshot position;
      if(!Trade_ReadOwnStopAt(g_ctx, 0, position)) return;
      long_open = position.side == POSITION_TYPE_BUY;
      short_open = position.side == POSITION_TYPE_SELL;
     }
   bool sign_down = m[1] > 0 && m[0] < 0;
   bool sign_up = m[1] < 0 && m[0] > 0;
   bool exiting = (long_open && (sign_down || down)) || (short_open && (sign_up || up));
   bool enter_long = own == 0 && !has_close && up && m[0] > 0;
   bool enter_short = own == 0 && !has_close && down && m[0] < 0;
   double lot = 0.0, sl = 0.0;
   if(enter_long || enter_short)
     {
      MqlTick tick;
      double point = SymbolInfoDouble(_Symbol, SYMBOL_POINT);
      double grid = SymbolInfoDouble(_Symbol, SYMBOL_TRADE_TICK_SIZE);
      if(!SymbolInfoTick(_Symbol, tick) || !MathIsValidNumber(point) || point <= 0 || !MathIsValidNumber(grid) || grid <= 0) return;
      double price = enter_long ? tick.ask : tick.bid;
      if(!MathIsValidNumber(price) || price <= 0) return;
      double raw = enter_long ? price - InpStopATRMultiple * v[0] : price + InpStopATRMultiple * v[0];
      sl = (enter_long ? MathCeil(raw / grid) : MathFloor(raw / grid)) * grid;
      double distance = enter_long ? price - sl : sl - price;
      if(!MathIsValidNumber(sl) || sl <= 0 || !MathIsValidNumber(distance) || distance <= 0) return;
      lot = Risk_LotForCashRisk(g_ctx, InpRiskPerTrade, distance / point);
      if(!MathIsValidNumber(lot) || lot <= 0) { enter_long = false; enter_short = false; }
     }
   string signal = enter_long ? "long" : (enter_short ? "short" : "none");
   datetime bar = iTime(_Symbol, _Period, 1);
   if(bar <= 0) return;
   bool confirmed_exit = false;
   if(exiting) { if(Trade_CloseAllOwn(g_ctx) >= own) confirmed_exit = true; }
   Signal_Log(g_ctx, "SIGNAL_EVAL", StringFormat("bar_time=%s;shift=1;signal=%s;own_count=%d;max_positions=%d;lot=%.8f;exit=%d;cross_up=%d;cross_down=%d;macd_positive=%d;macd_negative=%d;flat=%d;partial_cross_up=%d;long_open=%d;short_open=%d;macd_sign_down=%d;sized=%d;close_confirmed=%d", TimeToString(bar, TIME_DATE|TIME_MINUTES), signal, own, InpMaxPositions, lot, confirmed_exit ? 1 : 0, up ? 1 : 0, down ? 1 : 0, m[0] > 0 ? 1 : 0, m[0] < 0 ? 1 : 0, own == 0 ? 1 : 0, partial ? 1 : 0, long_open ? 1 : 0, short_open ? 1 : 0, sign_down ? 1 : 0, lot > 0 ? 1 : 0, confirmed_exit ? 1 : 0));
   if(exiting) return;
   if(enter_long) { if(!Trade_OpenLong(g_ctx, lot, sl, 0.0)) return; }
   if(enter_short) { if(!Trade_OpenShort(g_ctx, lot, sl, 0.0)) return; }
  }
