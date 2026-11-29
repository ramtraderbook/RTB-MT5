#property strict
#include "../Include/RTB/StrategyContext.mqh"
#include "../Include/RTB/PositionOwnership.mqh"
#include "../Include/RTB/RiskSizing.mqh"
#include "../Include/RTB/TradeManagement.mqh"
#include "../Include/RTB/SignalLogger.mqh"

// SSMA + Heikin Ashi + RSI + Stochastic (2x2), revision 1.
// BUY at bar close: close above SMMA(ssma_period, close), Heikin Ashi bar
// bullish, RSI(rsi_period) crossed rsi_low upward and Stochastic main crossed
// its signal upward with the signal below stoch_low, both crosses within the
// last signal_window closed bars. SELL mirror (rsi_high, stoch_high).
// Stop beyond the swing_bars extreme, take profit rr x stop distance.
// Trend cancellation exit: close crosses the SMMA and Heikin Ashi flips.
// A full opposite signal closes and reverses. Symbol, timeframe and
// evaluation window agnostic.

// RTB_DEPENDENCY iSMMA PERIOD_CURRENT g_ssma 0 1 600
// RTB_DEPENDENCY iRSI PERIOD_CURRENT g_rsi 0 1 30
// RTB_DEPENDENCY iRSI_prev PERIOD_CURRENT g_rsi 0 2 30
// RTB_DEPENDENCY iStochastic_main PERIOD_CURRENT g_stoch 0 1 30
// RTB_DEPENDENCY iStochastic_main_prev PERIOD_CURRENT g_stoch 0 2 30
// RTB_DEPENDENCY iStochastic_signal PERIOD_CURRENT g_stoch 1 1 30
// RTB_DEPENDENCY iStochastic_signal_prev PERIOD_CURRENT g_stoch 1 2 30

input long InpMagicNumber = 2026111901;
input int InpMaxPositions = 1;
input double InpRiskPerTrade = 50.0;
input double InpFixedLot = 0.0;
input bool InpDiagnosticMode = false;
input double rr = 2.5;
input int swing_bars = 10;
input int signal_window = 3;
input int ssma_period = 150;
input int rsi_period = 3;
input double rsi_low = 20.0;
input double rsi_high = 80.0;
input int stoch_k = 6;
input int stoch_d = 3;
input int stoch_slowing = 3;
input double stoch_low = 30.0;
input double stoch_high = 70.0;

const int HA_WARMUP = 300;

SStrategyContext g_ctx;
int g_ssma = INVALID_HANDLE;
int g_rsi = INVALID_HANDLE;
int g_stoch = INVALID_HANDLE;
bool g_uncertain = false;
int g_rsi_up_age = -1;
int g_rsi_dn_age = -1;
int g_sto_up_age = -1;
int g_sto_dn_age = -1;

int OnInit()
  {
   if(InpMaxPositions != 1 || InpFixedLot != 0.0 || !MathIsValidNumber(InpRiskPerTrade) || InpRiskPerTrade <= 0.0 || InpRiskPerTrade > 50.0
      || !MathIsValidNumber(rr) || rr <= 0.0 || rr > 20.0 || swing_bars < 2 || swing_bars > 200 || signal_window < 1 || signal_window > 50
      || ssma_period < 1 || ssma_period > 1000 || rsi_period < 2 || rsi_period > 200
      || stoch_k < 1 || stoch_d < 1 || stoch_slowing < 1 || stoch_k > 200 || stoch_d > 200 || stoch_slowing > 200
      || !MathIsValidNumber(rsi_low) || !MathIsValidNumber(rsi_high) || rsi_low <= 0.0 || rsi_high >= 100.0 || rsi_low >= rsi_high
      || !MathIsValidNumber(stoch_low) || !MathIsValidNumber(stoch_high) || stoch_low <= 0.0 || stoch_high >= 100.0 || stoch_low >= stoch_high)
      return INIT_PARAMETERS_INCORRECT;
   if(!Context_Init(g_ctx, InpMagicNumber, _Symbol, _Period, InpMaxPositions, InpDiagnosticMode))
      return INIT_FAILED;
   g_ssma = iMA(_Symbol, _Period, ssma_period, 0, MODE_SMMA, PRICE_CLOSE);
   if(g_ssma == INVALID_HANDLE) return INIT_FAILED;
   g_rsi = iRSI(_Symbol, _Period, rsi_period, PRICE_CLOSE);
   if(g_rsi == INVALID_HANDLE) return INIT_FAILED;
   g_stoch = iStochastic(_Symbol, _Period, stoch_k, stoch_d, stoch_slowing, MODE_SMA, STO_LOWHIGH);
   if(g_stoch == INVALID_HANDLE) return INIT_FAILED;
   return INIT_SUCCEEDED;
  }

void OnDeinit(const int reason)
  {
   if(g_ssma != INVALID_HANDLE) IndicatorRelease(g_ssma);
   if(g_rsi != INVALID_HANDLE) IndicatorRelease(g_rsi);
   if(g_stoch != INVALID_HANDLE) IndicatorRelease(g_stoch);
  }

double OnGrid(const double price)
  {
   double tick_size = SymbolInfoDouble(_Symbol, SYMBOL_TRADE_TICK_SIZE);
   if(!MathIsValidNumber(tick_size) || tick_size <= 0.0)
      tick_size = _Point;
   return NormalizeDouble(MathRound(price / tick_size) * tick_size, _Digits);
  }

bool Valid(const double &values[], const int count)
  {
   for(int i = 0; i < count; i++)
      if(!MathIsValidNumber(values[i]) || values[i] == EMPTY_VALUE) return false;
   return true;
  }

int Age(const bool fired, const int age)
  {
   if(fired) return 0;
   if(age >= 0) return age + 1;
   return -1;
  }

void OnTick()
  {
   if(!Context_IsNewBar(g_ctx)) return;
   MqlTick tick;
   if(!SymbolInfoTick(_Symbol, tick) || tick.time <= 0 || !MathIsValidNumber(tick.bid) || !MathIsValidNumber(tick.ask) || tick.bid <= 0.0 || tick.ask < tick.bid)
      return;
   if(_Point <= 0.0) return;

   double ssma[], rsi[], main[], signal_line[];
   ArraySetAsSeries(ssma, true); ArraySetAsSeries(rsi, true); ArraySetAsSeries(main, true); ArraySetAsSeries(signal_line, true);
   if(CopyBuffer(g_ssma, 0, 1, 1, ssma) != 1 || CopyBuffer(g_rsi, 0, 1, 2, rsi) != 2 || CopyBuffer(g_stoch, 0, 1, 2, main) != 2 || CopyBuffer(g_stoch, 1, 1, 2, signal_line) != 2)
      return;
   if(!Valid(ssma, 1) || !Valid(rsi, 2) || !Valid(main, 2) || !Valid(signal_line, 2)) return;

   int count = MathMax(HA_WARMUP, swing_bars);
   MqlRates bars[];
   ArraySetAsSeries(bars, true);
   if(CopyRates(_Symbol, _Period, 1, count, bars) != count) return;

   // Heikin Ashi seeded on the oldest copied bar, rolled forward to bar [1].
   double ha_open = (bars[count - 1].open + bars[count - 1].close) / 2.0;
   double ha_close = (bars[count - 1].open + bars[count - 1].high + bars[count - 1].low + bars[count - 1].close) / 4.0;
   for(int i = count - 2; i >= 0; i--)
     {
      ha_open = (ha_open + ha_close) / 2.0;
      ha_close = (bars[i].open + bars[i].high + bars[i].low + bars[i].close) / 4.0;
     }
   bool ha_bull = ha_close > ha_open;
   bool ha_bear = ha_close < ha_open;

   // Oscillator cross memory: closed bars since each cross (0 = latest closed bar).
   bool rsi_up = rsi[1] < rsi_low && rsi[0] >= rsi_low;
   bool rsi_dn = rsi[1] > rsi_high && rsi[0] <= rsi_high;
   bool sto_up = main[1] <= signal_line[1] && main[0] > signal_line[0] && signal_line[0] < stoch_low && main[0] > main[1];
   bool sto_dn = main[1] >= signal_line[1] && main[0] < signal_line[0] && signal_line[0] > stoch_high && main[0] < main[1];
   g_rsi_up_age = Age(rsi_up, g_rsi_up_age);
   g_rsi_dn_age = Age(rsi_dn, g_rsi_dn_age);
   g_sto_up_age = Age(sto_up, g_sto_up_age);
   g_sto_dn_age = Age(sto_dn, g_sto_dn_age);
   if(g_rsi_up_age >= signal_window) g_rsi_up_age = -1;
   if(g_rsi_dn_age >= signal_window) g_rsi_dn_age = -1;
   if(g_sto_up_age >= signal_window) g_sto_up_age = -1;
   if(g_sto_dn_age >= signal_window) g_sto_dn_age = -1;
   bool osc_long = g_rsi_up_age >= 0 && g_sto_up_age >= 0 && (g_rsi_up_age == 0 || g_sto_up_age == 0);
   bool osc_short = g_rsi_dn_age >= 0 && g_sto_dn_age >= 0 && (g_rsi_dn_age == 0 || g_sto_dn_age == 0);

   double close1 = bars[0].close;
   bool above = close1 > ssma[0];
   bool below = close1 < ssma[0];
   bool long_setup = osc_long && above && ha_bull;
   bool short_setup = osc_short && below && ha_bear;
   bool trend_block_long = osc_long && ha_bull && !above;

   double swing_low = bars[0].low;
   double swing_high = bars[0].high;
   for(int i = 1; i < swing_bars; i++)
     { swing_low = MathMin(swing_low, bars[i].low); swing_high = MathMax(swing_high, bars[i].high); }

   int own = 0, pending = 0;
   if(!Trade_ReadOwnBook(g_ctx, own, pending) || own > 1 || pending != 0) { g_uncertain = true; return; }
   bool held_long = false, held_short = false;
   if(own == 1)
     {
      STradeStopSnapshot snap;
      if(!Trade_ReadOwnStopAt(g_ctx, 0, snap)) { g_uncertain = true; return; }
      held_long = snap.side == POSITION_TYPE_BUY;
      held_short = snap.side == POSITION_TYPE_SELL;
      if(!held_long && !held_short) { g_uncertain = true; return; }
     }

   // Trend cancellation: close crossed the SMMA and the Heikin Ashi bar flipped.
   bool exit_requested = (held_long && below && ha_bear) || (held_short && above && ha_bull);
   bool exited = false;
   if(exit_requested)
     {
      if(Trade_CloseAllOwn(g_ctx) < 1) Signal_Log(g_ctx, "close_refused", "reason=trend_cancellation");
      int after = 0, after_pending = 0;
      if(!Trade_ReadOwnBook(g_ctx, after, after_pending)) { g_uncertain = true; return; }
      if(after != 0 || after_pending != 0) { g_uncertain = true; return; }
      own = 0; held_long = false; held_short = false; exited = true;
     }

   bool can_trade = !g_uncertain && !Trade_IsBlocked();
   double long_sl = OnGrid(swing_low);
   double short_sl = OnGrid(swing_high);
   double long_dist = tick.ask - long_sl;
   double short_dist = short_sl - tick.bid;
   bool want_long = long_setup && can_trade && !held_long && long_sl > 0.0 && long_sl < tick.bid && long_dist > 0.0;
   bool want_short = short_setup && can_trade && !held_short && short_sl > tick.ask && short_dist > 0.0;
   if(want_long && want_short) { want_long = false; want_short = false; }
   double lot = want_long ? Risk_LotForCashRisk(g_ctx, InpRiskPerTrade, long_dist / _Point) : (want_short ? Risk_LotForCashRisk(g_ctx, InpRiskPerTrade, short_dist / _Point) : 0.0);
   bool risk_ok = MathIsValidNumber(lot) && lot > 0.0;
   string signal = want_long && risk_ok ? "long" : (want_short && risk_ok ? "short" : "none");
   bool reverse = (signal == "long" && held_short) || (signal == "short" && held_long);
   bool long_ready = long_setup && can_trade && risk_ok && signal == "long";
   bool short_ready = short_setup && can_trade && risk_ok && signal == "short";

   Signal_Log(g_ctx, "SIGNAL_EVAL", StringFormat("bar_time=%s;shift=1;signal=%s;own_count=%d;max_positions=%d;lot=%.8f;long_ready=%d;short_ready=%d;can_trade=%d;risk_ok=%d;osc_long=%d;osc_short=%d;above=%d;below=%d;ha_bull=%d;ha_bear=%d;trend_block_long=%d;reverse=%d;exit=%d;exit_requested=%d", TimeToString(bars[0].time, TIME_DATE | TIME_SECONDS), signal, own, InpMaxPositions, signal == "none" ? 0.0 : lot, long_ready ? 1 : 0, short_ready ? 1 : 0, can_trade ? 1 : 0, risk_ok ? 1 : 0, osc_long ? 1 : 0, osc_short ? 1 : 0, above ? 1 : 0, below ? 1 : 0, ha_bull ? 1 : 0, ha_bear ? 1 : 0, trend_block_long ? 1 : 0, reverse ? 1 : 0, exited ? 1 : 0, exit_requested ? 1 : 0));

   if(reverse)
     {
      int closed = Trade_CloseAllOwn(g_ctx);
      if(closed < own) { g_uncertain = true; return; }
      own = 0;
     }
   if(signal == "long")
     {
      double tp = OnGrid(tick.ask + rr * long_dist);
      if(!Trade_OpenLong(g_ctx, lot, long_sl, tp)) Signal_Log(g_ctx, "entry_refused", "side=long");
      else { g_rsi_up_age = -1; g_sto_up_age = -1; }
      return;
     }
   if(signal == "short")
     {
      double tp = OnGrid(tick.bid - rr * short_dist);
      if(!Trade_OpenShort(g_ctx, lot, short_sl, tp)) Signal_Log(g_ctx, "entry_refused", "side=short");
      else { g_rsi_dn_age = -1; g_sto_dn_age = -1; }
      return;
     }
  }
