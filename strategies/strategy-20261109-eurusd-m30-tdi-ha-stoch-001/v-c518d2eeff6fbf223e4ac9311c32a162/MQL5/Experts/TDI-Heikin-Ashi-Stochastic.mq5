#property strict
#include "../Include/RTB/StrategyContext.mqh"
#include "../Include/RTB/PositionOwnership.mqh"
#include "../Include/RTB/RiskSizing.mqh"
#include "../Include/RTB/TradeManagement.mqh"
#include "../Include/RTB/SignalLogger.mqh"

// TDI + Heikin-Ashi + Stochastic, revision 1.
// TDI: RSI(close); green = SMA(RSI, green), red = SMA(RSI, red),
// yellow = SMA(RSI, yellow). Stochastic %K read in trend direction
// (above the level favours longs). BUY at bar close: green crosses red
// upward, %K above the level, Heikin-Ashi bar bullish and green above
// yellow; SELL mirror. New entries only inside the server-hour session.
// Stop beyond the local extreme, no take profit, bar-close trailing to
// the recent extreme, opposite signal closes and reverses.
// Symbol, timeframe and evaluation window agnostic.

// RTB_DEPENDENCY iRSI PERIOD_CURRENT g_rsi_handle 0 1 120
// RTB_DEPENDENCY iStochastic PERIOD_CURRENT g_stoch_handle 0 1 60

input long InpMagicNumber = 2026110902;
input int InpMaxPositions = 1;
input double InpRiskPerTrade = 50.0;
input double InpFixedLot = 0.0;
input bool InpDiagnosticMode = false;
input int InpRsiPeriod = 14;
input int InpGreenPeriod = 2;
input int InpRedPeriod = 7;
input int InpYellowPeriod = 34;
input int InpStochK = 14;
input int InpStochD = 3;
input int InpStochSlowing = 3;
input double InpStochLevel = 50.0;
input int InpSessionStartHour = 9;
input int InpSessionEndHour = 22;
input int InpSwingBars = 5;
input int InpTrailBars = 5;
input int InpSlBufferPoints = 5;

const int HA_WARMUP = 300;

SStrategyContext g_ctx;
int g_rsi_handle = INVALID_HANDLE;
int g_stoch_handle = INVALID_HANDLE;
bool g_uncertain = false;

int OnInit()
  {
   if(InpMaxPositions != 1 || InpFixedLot != 0.0 || !MathIsValidNumber(InpRiskPerTrade) || InpRiskPerTrade <= 0.0 || InpRiskPerTrade > 50.0
      || InpRsiPeriod < 2 || InpGreenPeriod < 1 || InpRedPeriod < 1 || InpYellowPeriod < 1
      || InpGreenPeriod > 100 || InpRedPeriod > 100 || InpYellowPeriod > 100
      || InpStochK < 1 || InpStochD < 1 || InpStochSlowing < 1
      || !MathIsValidNumber(InpStochLevel) || InpStochLevel <= 0.0 || InpStochLevel >= 100.0
      || InpSessionStartHour < 0 || InpSessionStartHour > 23 || InpSessionEndHour < 1 || InpSessionEndHour > 24
      || InpSessionStartHour >= InpSessionEndHour
      || InpSwingBars < 1 || InpSwingBars > 100 || InpTrailBars < 1 || InpTrailBars > 100
      || InpSlBufferPoints < 0 || InpSlBufferPoints > 1000)
      return INIT_PARAMETERS_INCORRECT;
   if(!Context_Init(g_ctx, InpMagicNumber, _Symbol, _Period, InpMaxPositions, InpDiagnosticMode))
      return INIT_FAILED;
   g_rsi_handle = iRSI(_Symbol, _Period, InpRsiPeriod, PRICE_CLOSE);
   if(g_rsi_handle == INVALID_HANDLE)
      return INIT_FAILED;
   g_stoch_handle = iStochastic(_Symbol, _Period, InpStochK, InpStochD, InpStochSlowing, MODE_SMA, STO_CLOSECLOSE);
   if(g_stoch_handle == INVALID_HANDLE)
      return INIT_FAILED;
   return INIT_SUCCEEDED;
  }

void OnDeinit(const int reason)
  {
   if(g_rsi_handle != INVALID_HANDLE)
      IndicatorRelease(g_rsi_handle);
   if(g_stoch_handle != INVALID_HANDLE)
      IndicatorRelease(g_stoch_handle);
  }

double MeanOf(const double &values[], const int start, const int count)
  {
   double sum = 0.0;
   for(int i = start; i < start + count; i++)
      sum += values[i];
   return sum / count;
  }

double OnGrid(const double price)
  {
   double tick_size = SymbolInfoDouble(_Symbol, SYMBOL_TRADE_TICK_SIZE);
   if(!MathIsValidNumber(tick_size) || tick_size <= 0.0)
      tick_size = _Point;
   return NormalizeDouble(MathRound(price / tick_size) * tick_size, _Digits);
  }

void OnTick()
  {
   if(!Context_IsNewBar(g_ctx)) return;
   MqlTick tick;
   if(!SymbolInfoTick(_Symbol, tick) || tick.time <= 0 || !MathIsValidNumber(tick.bid) || !MathIsValidNumber(tick.ask) || tick.bid <= 0.0 || tick.ask < tick.bid)
      return;
   if(_Point <= 0.0) return;

   int need = MathMax(InpYellowPeriod, MathMax(InpGreenPeriod, InpRedPeriod) + 1);
   double rsi[];
   ArraySetAsSeries(rsi, true);
   if(CopyBuffer(g_rsi_handle, 0, 1, need, rsi) != need) return;
   for(int i = 0; i < need; i++)
      if(!MathIsValidNumber(rsi[i]) || rsi[i] < 0.0 || rsi[i] > 100.0) return;
   double stoch[];
   ArraySetAsSeries(stoch, true);
   if(CopyBuffer(g_stoch_handle, 0, 1, 1, stoch) != 1 || !MathIsValidNumber(stoch[0])) return;

   int count = MathMax(HA_WARMUP, MathMax(InpSwingBars, InpTrailBars));
   MqlRates bars[];
   ArraySetAsSeries(bars, true);
   if(CopyRates(_Symbol, _Period, 1, count, bars) != count) return;

   // Heikin-Ashi seeded on the oldest copied bar, rolled forward to bar [1].
   double ha_open = (bars[count - 1].open + bars[count - 1].close) / 2.0;
   double ha_close = (bars[count - 1].open + bars[count - 1].high + bars[count - 1].low + bars[count - 1].close) / 4.0;
   for(int i = count - 2; i >= 0; i--)
     {
      ha_open = (ha_open + ha_close) / 2.0;
      ha_close = (bars[i].open + bars[i].high + bars[i].low + bars[i].close) / 4.0;
     }
   bool ha_bull = ha_close > ha_open;
   bool ha_bear = ha_close < ha_open;

   double green1 = MeanOf(rsi, 0, InpGreenPeriod);
   double green2 = MeanOf(rsi, 1, InpGreenPeriod);
   double red1 = MeanOf(rsi, 0, InpRedPeriod);
   double red2 = MeanOf(rsi, 1, InpRedPeriod);
   double yellow1 = MeanOf(rsi, 0, InpYellowPeriod);

   bool cross_up = green2 <= red2 && green1 > red1;
   bool cross_down = green2 >= red2 && green1 < red1;
   bool stoch_bull = stoch[0] > InpStochLevel;
   bool stoch_bear = stoch[0] < InpStochLevel;
   bool above_yellow = green1 > yellow1;
   bool below_yellow = green1 < yellow1;
   bool long_setup = cross_up && stoch_bull && ha_bull && above_yellow;
   bool short_setup = cross_down && stoch_bear && ha_bear && below_yellow;

   MqlDateTime now;
   if(!TimeToStruct(tick.time, now)) return;
   bool in_session = now.hour >= InpSessionStartHour && now.hour < InpSessionEndHour;

   double swing_low = bars[0].low;
   double swing_high = bars[0].high;
   for(int i = 1; i < InpSwingBars; i++)
     { swing_low = MathMin(swing_low, bars[i].low); swing_high = MathMax(swing_high, bars[i].high); }
   double trail_low = bars[0].low;
   double trail_high = bars[0].high;
   for(int i = 1; i < InpTrailBars; i++)
     { trail_low = MathMin(trail_low, bars[i].low); trail_high = MathMax(trail_high, bars[i].high); }

   int own = 0, pending = 0;
   if(!Trade_ReadOwnBook(g_ctx, own, pending)) { g_uncertain = true; return; }
   bool held_long = false, held_short = false;
   STradeStopSnapshot snap;
   if(own > 0)
     {
      if(!Trade_ReadOwnStopAt(g_ctx, 0, snap)) { g_uncertain = true; return; }
      held_long = snap.side == POSITION_TYPE_BUY;
      held_short = snap.side == POSITION_TYPE_SELL;
     }

   bool can_long = !held_long && pending == 0 && !g_uncertain;
   bool can_short = !held_short && pending == 0 && !g_uncertain;
   double long_sl = OnGrid(swing_low - InpSlBufferPoints * _Point);
   double short_sl = OnGrid(swing_high + InpSlBufferPoints * _Point);
   double long_dist = (tick.ask - long_sl) / _Point;
   double short_dist = (short_sl - tick.bid) / _Point;
   bool want_long = long_setup && in_session && can_long && long_sl < tick.bid && long_dist > 0.0;
   bool want_short = short_setup && in_session && can_short && short_sl > tick.ask && short_dist > 0.0;
   if(want_long && want_short) { want_long = false; want_short = false; }
   double lot = want_long ? Risk_LotForCashRisk(g_ctx, InpRiskPerTrade, long_dist) : (want_short ? Risk_LotForCashRisk(g_ctx, InpRiskPerTrade, short_dist) : 0.0);
   bool risk_ok = MathIsValidNumber(lot) && lot > 0.0;
   string signal = want_long && risk_ok ? "long" : (want_short && risk_ok ? "short" : "none");
   bool reverse = (signal == "long" && held_short) || (signal == "short" && held_long);

   Signal_Log(g_ctx, "SIGNAL_EVAL", StringFormat("bar_time=%s;shift=1;signal=%s;own_count=%d;max_positions=%d;lot=%.8f;cross_up=%d;cross_down=%d;stoch_bull=%d;stoch_bear=%d;ha_bull=%d;ha_bear=%d;above_yellow=%d;below_yellow=%d;long_setup=%d;short_setup=%d;in_session=%d;can_long=%d;can_short=%d;risk_ok=%d;reverse=%d", TimeToString(bars[0].time, TIME_DATE | TIME_SECONDS), signal, own, InpMaxPositions, signal == "none" ? 0.0 : lot, cross_up ? 1 : 0, cross_down ? 1 : 0, stoch_bull ? 1 : 0, stoch_bear ? 1 : 0, ha_bull ? 1 : 0, ha_bear ? 1 : 0, above_yellow ? 1 : 0, below_yellow ? 1 : 0, long_setup ? 1 : 0, short_setup ? 1 : 0, in_session ? 1 : 0, can_long ? 1 : 0, can_short ? 1 : 0, risk_ok ? 1 : 0, reverse ? 1 : 0));

   if(reverse)
     {
      int closed = Trade_CloseAllOwn(g_ctx);
      if(closed < own) { g_uncertain = true; return; }
      own = 0;
     }
   if(signal == "long")
     { if(!Trade_OpenLong(g_ctx, lot, long_sl, 0.0)) Signal_Log(g_ctx, "entry_refused", "side=long"); return; }
   if(signal == "short")
     { if(!Trade_OpenShort(g_ctx, lot, short_sl, 0.0)) Signal_Log(g_ctx, "entry_refused", "side=short"); return; }

   if(own > 0 && held_long)
     {
      double new_sl = OnGrid(trail_low);
      if(new_sl > snap.sl && new_sl < tick.bid)
        { if(!Trade_TightenOwnStopByTicket(g_ctx, snap.ticket, new_sl)) Signal_Log(g_ctx, "trail_refused", StringFormat("ticket=%I64u;sl=%.10f", snap.ticket, new_sl)); }
     }
   else if(own > 0 && held_short)
     {
      double new_sl = OnGrid(trail_high);
      if(new_sl < snap.sl && new_sl > tick.ask)
        { if(!Trade_TightenOwnStopByTicket(g_ctx, snap.ticket, new_sl)) Signal_Log(g_ctx, "trail_refused", StringFormat("ticket=%I64u;sl=%.10f", snap.ticket, new_sl)); }
     }
  }
