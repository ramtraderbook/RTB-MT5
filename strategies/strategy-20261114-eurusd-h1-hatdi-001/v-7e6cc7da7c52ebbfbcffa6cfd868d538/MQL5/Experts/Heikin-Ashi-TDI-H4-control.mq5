#property strict
#include "../Include/RTB/StrategyContext.mqh"
#include "../Include/RTB/PositionOwnership.mqh"
#include "../Include/RTB/RiskSizing.mqh"
#include "../Include/RTB/TradeManagement.mqh"
#include "../Include/RTB/SignalLogger.mqh"

// Heikin-Ashi + TDI with H4 control (ha-tdi-h4ctl), revision 1.
// TDI on the chart timeframe: RSI(rsi_period, close); green = SMA2(RSI), red = SMA7(RSI),
// yellow = SMA34(RSI). Control TDI on fixed H4 (last closed H4 bar). Heikin-Ashi is
// rebuilt from chart bars. Evaluation at each closed chart bar.
// BUY: HA[1] bullish with a same-colour streak <= 2; green crossed red upward on bar [1]
// or [2]; yellow[1] > yellow[2]; green[1] > red[1]; H4 green > H4 yellow. SELL mirror.
// SL = D1 ATR(atr_period) from the entry price; no TP. Max one position.
// Exits: green crosses yellow against the position; price within 0.25 D1-ATR of the
// highest high (long) / lowest low (short) of the last key_lookback closed D1 bars; more
// than 10 HA bars of the position colour; an opposite signal closes and reverses.
// InpRiskPerTrade is the projected price-stop risk. Symbol, timeframe and window agnostic.

// RTB_DEPENDENCY TDIRSI PERIOD_CURRENT g_rsi_handle 0 1 40
// RTB_DEPENDENCY TDIRSIH4 PERIOD_H4 g_rsi_h4_handle 0 1 40
// RTB_DEPENDENCY D1ATR PERIOD_D1 g_atr_d1_handle 0 1 20
// RTB_DEPENDENCY D1HIGH PERIOD_D1 g_d1_high_handle 0 1 30
// RTB_DEPENDENCY D1LOW PERIOD_D1 g_d1_low_handle 0 1 30

input long InpMagicNumber = 2026111402;
input int InpMaxPositions = 1;
input double InpRiskPerTrade = 50.0;
input double InpFixedLot = 0.0;
input bool InpDiagnosticMode = false;
input int rsi_period = 13;
input int atr_period = 14;
input int key_lookback = 20;

const int GREEN_LEN = 2;
const int RED_LEN = 7;
const int YELLOW_LEN = 34;
const int RSI_COUNT = 40;
const int HA_BARS = 80;
const int MAX_ENTRY_STREAK = 2;
const int MAX_HOLD_STREAK = 10;
const double KEY_ATR_FRACTION = 0.25;

SStrategyContext g_ctx;
int g_rsi_handle = INVALID_HANDLE;
int g_rsi_h4_handle = INVALID_HANDLE;
int g_atr_d1_handle = INVALID_HANDLE;
int g_d1_high_handle = INVALID_HANDLE;
int g_d1_low_handle = INVALID_HANDLE;
bool g_uncertain = false;

int OnInit()
  {
   if(InpMaxPositions != 1 || InpFixedLot != 0.0 || !MathIsValidNumber(InpRiskPerTrade)
      || InpRiskPerTrade <= 0.0 || InpRiskPerTrade > 50.0
      || rsi_period < 2 || rsi_period > 100 || atr_period < 2 || atr_period > 100
      || key_lookback < 2 || key_lookback > 60)
      return INIT_PARAMETERS_INCORRECT;
   if(!Context_Init(g_ctx, InpMagicNumber, _Symbol, _Period, InpMaxPositions, InpDiagnosticMode))
      return INIT_FAILED;
   g_rsi_handle = iRSI(_Symbol, _Period, rsi_period, PRICE_CLOSE);
   if(g_rsi_handle == INVALID_HANDLE)
      return INIT_FAILED;
   g_rsi_h4_handle = iRSI(_Symbol, PERIOD_H4, rsi_period, PRICE_CLOSE);
   if(g_rsi_h4_handle == INVALID_HANDLE)
      return INIT_FAILED;
   g_atr_d1_handle = iATR(_Symbol, PERIOD_D1, atr_period);
   if(g_atr_d1_handle == INVALID_HANDLE)
      return INIT_FAILED;
   g_d1_high_handle = iMA(_Symbol, PERIOD_D1, 1, 0, MODE_SMA, PRICE_HIGH);
   if(g_d1_high_handle == INVALID_HANDLE)
      return INIT_FAILED;
   g_d1_low_handle = iMA(_Symbol, PERIOD_D1, 1, 0, MODE_SMA, PRICE_LOW);
   if(g_d1_low_handle == INVALID_HANDLE)
      return INIT_FAILED;
   return INIT_SUCCEEDED;
  }

void OnDeinit(const int reason)
  {
   if(g_rsi_handle != INVALID_HANDLE)
      IndicatorRelease(g_rsi_handle);
   if(g_rsi_h4_handle != INVALID_HANDLE)
      IndicatorRelease(g_rsi_h4_handle);
   if(g_atr_d1_handle != INVALID_HANDLE)
      IndicatorRelease(g_atr_d1_handle);
   if(g_d1_high_handle != INVALID_HANDLE)
      IndicatorRelease(g_d1_high_handle);
   if(g_d1_low_handle != INVALID_HANDLE)
      IndicatorRelease(g_d1_low_handle);
  }

double OnGrid(const double price)
  {
   double tick_size = SymbolInfoDouble(_Symbol, SYMBOL_TRADE_TICK_SIZE);
   if(!MathIsValidNumber(tick_size) || tick_size <= 0.0)
      tick_size = _Point;
   return NormalizeDouble(MathRound(price / tick_size) * tick_size, _Digits);
  }

// Average of values[start .. start+len-1] (series order: index 0 = bar [1]).
double Avg(const double &values[], const int start, const int len)
  {
   double sum = 0.0;
   for(int i = start; i < start + len; i++)
      sum += values[i];
   return sum / len;
  }

bool AllValid(const double &values[], const int count)
  {
   for(int i = 0; i < count; i++)
      if(!MathIsValidNumber(values[i]))
         return false;
   return true;
  }

void OnTick()
  {
   if(!Context_IsNewBar(g_ctx)) return;
   MqlTick tick;
   if(!SymbolInfoTick(_Symbol, tick) || tick.time <= 0 || !MathIsValidNumber(tick.bid) || !MathIsValidNumber(tick.ask) || tick.bid <= 0.0 || tick.ask < tick.bid)
      return;
   if(_Point <= 0.0) return;

   double rsi[];
   ArraySetAsSeries(rsi, true);
   if(CopyBuffer(g_rsi_handle, 0, 1, RSI_COUNT, rsi) != RSI_COUNT || !AllValid(rsi, RSI_COUNT)) return;
   double rsi4[];
   ArraySetAsSeries(rsi4, true);
   if(CopyBuffer(g_rsi_h4_handle, 0, 1, RSI_COUNT, rsi4) != RSI_COUNT || !AllValid(rsi4, RSI_COUNT)) return;
   double atr[];
   ArraySetAsSeries(atr, true);
   if(CopyBuffer(g_atr_d1_handle, 0, 1, 1, atr) != 1 || !MathIsValidNumber(atr[0]) || atr[0] <= 0.0) return;
   double dhigh[];
   ArraySetAsSeries(dhigh, true);
   if(CopyBuffer(g_d1_high_handle, 0, 1, key_lookback, dhigh) != key_lookback || !AllValid(dhigh, key_lookback)) return;
   double dlow[];
   ArraySetAsSeries(dlow, true);
   if(CopyBuffer(g_d1_low_handle, 0, 1, key_lookback, dlow) != key_lookback || !AllValid(dlow, key_lookback)) return;
   MqlRates bars[];
   ArraySetAsSeries(bars, true);
   if(CopyRates(_Symbol, _Period, 1, HA_BARS, bars) != HA_BARS) return;

   // Heikin-Ashi rebuilt from the oldest copied bar forward.
   double ha_open[];
   double ha_close[];
   int colour[];
   ArrayResize(ha_open, HA_BARS);
   ArrayResize(ha_close, HA_BARS);
   ArrayResize(colour, HA_BARS);
   for(int i = HA_BARS - 1; i >= 0; i--)
     {
      if(!MathIsValidNumber(bars[i].open) || !MathIsValidNumber(bars[i].high) || !MathIsValidNumber(bars[i].low) || !MathIsValidNumber(bars[i].close) || bars[i].close <= 0.0)
         return;
      ha_close[i] = (bars[i].open + bars[i].high + bars[i].low + bars[i].close) / 4.0;
      ha_open[i] = i == HA_BARS - 1 ? (bars[i].open + bars[i].close) / 2.0 : (ha_open[i + 1] + ha_close[i + 1]) / 2.0;
      colour[i] = ha_close[i] > ha_open[i] ? 1 : (ha_close[i] < ha_open[i] ? -1 : 0);
     }
   int streak = 0;
   if(colour[0] != 0)
      for(int i = 0; i < HA_BARS && colour[i] == colour[0]; i++)
         streak++;
   bool ha_bull = colour[0] == 1;
   bool ha_bear = colour[0] == -1;
   bool streak_ok = streak >= 1 && streak <= MAX_ENTRY_STREAK;

   // TDI lines on the chart timeframe (index 0 = bar [1]).
   double g0 = Avg(rsi, 0, GREEN_LEN), g1 = Avg(rsi, 1, GREEN_LEN), g2 = Avg(rsi, 2, GREEN_LEN);
   double r0 = Avg(rsi, 0, RED_LEN), r1 = Avg(rsi, 1, RED_LEN), r2 = Avg(rsi, 2, RED_LEN);
   double y0 = Avg(rsi, 0, YELLOW_LEN), y1 = Avg(rsi, 1, YELLOW_LEN);
   bool cross_up = (g1 <= r1 && g0 > r0) || (g2 <= r2 && g1 > r1);
   bool cross_down = (g1 >= r1 && g0 < r0) || (g2 >= r2 && g1 < r1);
   bool g_above_r = g0 > r0;
   bool g_below_r = g0 < r0;
   bool yellow_up = y0 > y1;
   bool yellow_down = y0 < y1;
   double h4_green = Avg(rsi4, 0, GREEN_LEN);
   double h4_yellow = Avg(rsi4, 0, YELLOW_LEN);
   bool ctl_long = h4_green > h4_yellow;
   bool ctl_short = h4_green < h4_yellow;

   bool long_raw = ha_bull && streak_ok && cross_up && g_above_r && yellow_up;
   bool short_raw = ha_bear && streak_ok && cross_down && g_below_r && yellow_down;
   bool long_setup = long_raw && ctl_long;
   bool short_setup = short_raw && ctl_short;

   int own = 0, pending = 0;
   if(!Trade_ReadOwnBook(g_ctx, own, pending) || own > 1) { g_uncertain = true; return; }
   int held_side = 0;
   if(own == 1)
     {
      STradeStopSnapshot snap;
      if(!Trade_ReadOwnStopAt(g_ctx, 0, snap)) { g_uncertain = true; return; }
      held_side = snap.side == POSITION_TYPE_BUY ? 1 : (snap.side == POSITION_TYPE_SELL ? -1 : 0);
      if(held_side == 0) { g_uncertain = true; return; }
     }
   bool held_long = held_side == 1;
   bool held_short = held_side == -1;

   // Exit conditions for the held position.
   double key_high = dhigh[ArrayMaximum(dhigh, 0, key_lookback)];
   double key_low = dlow[ArrayMinimum(dlow, 0, key_lookback)];
   double key_gap = KEY_ATR_FRACTION * atr[0];
   bool yellow_break_long = g1 >= y1 && g0 < y0;
   bool yellow_break_short = g1 <= y1 && g0 > y0;
   bool key_near_long = tick.bid >= key_high - key_gap;
   bool key_near_short = tick.ask <= key_low + key_gap;
   bool streak_exit_long = ha_bull && streak > MAX_HOLD_STREAK;
   bool streak_exit_short = ha_bear && streak > MAX_HOLD_STREAK;
   bool exit_long = held_long && (yellow_break_long || key_near_long || streak_exit_long || short_setup);
   bool exit_short = held_short && (yellow_break_short || key_near_short || streak_exit_short || long_setup);

   // Entry sizing: SL one D1 ATR from the entry price, no TP.
   double long_sl = OnGrid(tick.ask - atr[0]);
   double short_sl = OnGrid(tick.bid + atr[0]);
   double long_dist = (tick.ask - long_sl) / _Point;
   double short_dist = (short_sl - tick.bid) / _Point;
   bool can_trade = pending == 0 && !g_uncertain && !Trade_IsBlocked();
   bool can_long = can_trade && !held_long && long_sl > 0.0 && long_sl < tick.bid && long_dist > 0.0;
   bool can_short = can_trade && !held_short && short_sl > tick.ask && short_dist > 0.0;
   double lot = 0.0;
   if(long_setup && can_long) lot = Risk_LotForCashRisk(g_ctx, InpRiskPerTrade, long_dist);
   else if(short_setup && can_short) lot = Risk_LotForCashRisk(g_ctx, InpRiskPerTrade, short_dist);
   bool risk_ok = MathIsValidNumber(lot) && lot > 0.0;
   string signal = long_setup && can_long && risk_ok ? "long" : (short_setup && can_short && risk_ok ? "short" : "none");

   Signal_Log(g_ctx, "SIGNAL_EVAL", StringFormat("bar_time=%s;shift=1;signal=%s;own_count=%d;max_positions=%d;lot=%.8f;ha_bull=%d;ha_bear=%d;streak=%d;streak_ok=%d;cross_up=%d;cross_down=%d;g_above_r=%d;g_below_r=%d;yellow_up=%d;yellow_down=%d;ctl_long=%d;ctl_short=%d;long_raw=%d;short_raw=%d;long_setup=%d;short_setup=%d;held_long=%d;held_short=%d;exit_long=%d;exit_short=%d;can_long=%d;can_short=%d;risk_ok=%d", TimeToString(bars[0].time, TIME_DATE | TIME_SECONDS), signal, own, InpMaxPositions, signal == "none" ? 0.0 : lot, ha_bull ? 1 : 0, ha_bear ? 1 : 0, streak, streak_ok ? 1 : 0, cross_up ? 1 : 0, cross_down ? 1 : 0, g_above_r ? 1 : 0, g_below_r ? 1 : 0, yellow_up ? 1 : 0, yellow_down ? 1 : 0, ctl_long ? 1 : 0, ctl_short ? 1 : 0, long_raw ? 1 : 0, short_raw ? 1 : 0, long_setup ? 1 : 0, short_setup ? 1 : 0, held_long ? 1 : 0, held_short ? 1 : 0, exit_long ? 1 : 0, exit_short ? 1 : 0, can_long ? 1 : 0, can_short ? 1 : 0, risk_ok ? 1 : 0));

   if(exit_long || exit_short)
     {
      if(Trade_CloseAllOwn(g_ctx) < 1)
         Signal_Log(g_ctx, "close_refused", StringFormat("side=%d", held_side));
      int after = 0, after_pending = 0;
      if(!Trade_ReadOwnBook(g_ctx, after, after_pending)) { g_uncertain = true; return; }
      if(after != 0) return;
     }
   else if(own != 0)
      return;

   if(signal == "long")
     {
      if(!Trade_OpenLong(g_ctx, lot, long_sl, 0.0))
         Signal_Log(g_ctx, "order_refused", StringFormat("side=long;sl=%.10f", long_sl));
      return;
     }
   if(signal == "short")
     {
      if(!Trade_OpenShort(g_ctx, lot, short_sl, 0.0))
         Signal_Log(g_ctx, "order_refused", StringFormat("side=short;sl=%.10f", short_sl));
      return;
     }
  }
