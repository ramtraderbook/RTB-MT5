#property strict
#include "../Include/RTB/StrategyContext.mqh"
#include "../Include/RTB/PositionOwnership.mqh"
#include "../Include/RTB/RiskSizing.mqh"
#include "../Include/RTB/TradeManagement.mqh"
#include "../Include/RTB/SignalLogger.mqh"

// 4UJ SMA48 + ATR cross (4uj-sma48-atr-cross), revision 1.
// Evaluated at the close of bar [1]; entry at the open of the next bar (first tick of bar [0]).
// BUY: close[1] > SMA(48)[1] and ATR(14) crosses above its SMA(14) (ATR[2] <= MA[2], ATR[1] > MA[1]).
// SELL: close[1] < SMA(48)[1] and ATR(14) crosses below its SMA(14) (ATR[2] >= MA[2], ATR[1] < MA[1]).
// Flat filter: no entry when |SMA48[1] - SMA48[5]| < flat_atr_mult x ATR[1].
// Speculation filter: no entry when the signal bar range > spec_atr_mult x ATR[1].
// SL = max(sl_min_pips, distance from entry to the signal-bar low/high); TP = tp_pips.
// Breakeven: at +be_trigger_pips the SL moves to the open price (tighten only).
// Exit at the close of a bar that closes beyond SMA(48) against the position; when that bar
// also has the full opposite signal the position is reversed. An ATR cross alone never closes.
// Lot sized for InpRiskPerTrade projected price-stop risk. Max one position.
// One pip is 10 points on 3/5-digit quotes, otherwise one point.
// Symbol, timeframe and window agnostic.

// RTB_DEPENDENCY SMA48 PERIOD_CURRENT g_sma 0 1 5
// RTB_DEPENDENCY ATR14 PERIOD_CURRENT g_atr 0 1 15

input long InpMagicNumber = 2026111701;
input int InpMaxPositions = 1;
input double InpRiskPerTrade = 50.0;
input double InpFixedLot = 0.0;
input bool InpDiagnosticMode = false;
input double tp_pips = 110.0;
input double be_trigger_pips = 27.5;
input double sl_min_pips = 25.0;
input double flat_atr_mult = 0.1;
input double spec_atr_mult = 2.5;

const int SMA_PERIOD = 48;
const int ATR_PERIOD = 14;
const int ATR_MA_PERIOD = 14;
const int SLOPE_BARS = 4;

SStrategyContext g_ctx;
int g_sma = INVALID_HANDLE;
int g_atr = INVALID_HANDLE;
bool g_uncertain = false;
int g_be_refusals = 0;

int OnInit()
  {
   if(InpMaxPositions != 1 || InpFixedLot != 0.0 || !MathIsValidNumber(InpRiskPerTrade)
      || InpRiskPerTrade <= 0.0 || InpRiskPerTrade > 50.0
      || !MathIsValidNumber(tp_pips) || tp_pips < 1.0 || tp_pips > 10000.0
      || !MathIsValidNumber(be_trigger_pips) || be_trigger_pips < 1.0 || be_trigger_pips > 10000.0
      || !MathIsValidNumber(sl_min_pips) || sl_min_pips < 1.0 || sl_min_pips > 10000.0
      || !MathIsValidNumber(flat_atr_mult) || flat_atr_mult < 0.0 || flat_atr_mult > 5.0
      || !MathIsValidNumber(spec_atr_mult) || spec_atr_mult < 0.5 || spec_atr_mult > 20.0)
      return INIT_PARAMETERS_INCORRECT;
   if(!Context_Init(g_ctx, InpMagicNumber, _Symbol, _Period, InpMaxPositions, InpDiagnosticMode))
      return INIT_FAILED;
   g_sma = iMA(_Symbol, _Period, SMA_PERIOD, 0, MODE_SMA, PRICE_CLOSE);
   if(g_sma == INVALID_HANDLE) return INIT_FAILED;
   g_atr = iATR(_Symbol, _Period, ATR_PERIOD);
   if(g_atr == INVALID_HANDLE) return INIT_FAILED;
   return INIT_SUCCEEDED;
  }

void OnDeinit(const int reason)
  {
   if(g_sma != INVALID_HANDLE) IndicatorRelease(g_sma);
   if(g_atr != INVALID_HANDLE) IndicatorRelease(g_atr);
  }

double OnGrid(const double price)
  {
   double tick_size = SymbolInfoDouble(_Symbol, SYMBOL_TRADE_TICK_SIZE);
   if(!MathIsValidNumber(tick_size) || tick_size <= 0.0)
      tick_size = _Point;
   return NormalizeDouble(MathRound(price / tick_size) * tick_size, _Digits);
  }

double PipSize()
  {
   return (_Digits == 3 || _Digits == 5) ? 10.0 * _Point : _Point;
  }

bool ValidSeries(const double &v[], const int count)
  {
   for(int i = 0; i < count; i++)
      if(!MathIsValidNumber(v[i]) || v[i] <= 0.0)
         return false;
   return true;
  }

void OnTick()
  {
   MqlTick tick;
   if(!SymbolInfoTick(_Symbol, tick) || tick.time <= 0 || !MathIsValidNumber(tick.bid) || !MathIsValidNumber(tick.ask) || tick.bid <= 0.0 || tick.ask < tick.bid)
      return;
   if(_Point <= 0.0) return;
   double pip = PipSize();

   bool new_bar = Context_IsNewBar(g_ctx);
   int own = 0, pending = 0;
   if(!Trade_ReadOwnBook(g_ctx, own, pending) || own > 1 || pending != 0)
     { g_uncertain = true; return; }
   int held_side = 0;
   if(own == 1)
     {
      STradeStopSnapshot snap;
      if(!Trade_ReadOwnStopAt(g_ctx, 0, snap)) { g_uncertain = true; return; }
      held_side = snap.side == POSITION_TYPE_BUY ? 1 : (snap.side == POSITION_TYPE_SELL ? -1 : 0);
      if(held_side == 0) { g_uncertain = true; return; }
      double be_sl = OnGrid(snap.opened);
      bool reached = held_side == 1 ? tick.bid - snap.opened >= be_trigger_pips * pip
                                    : snap.opened - tick.ask >= be_trigger_pips * pip;
      bool tighter = held_side == 1 ? be_sl > snap.sl : be_sl < snap.sl;
      if(reached && snap.sl > 0.0 && tighter)
        {
         if(!Trade_TightenOwnStop(g_ctx, be_sl))
            g_be_refusals++;
        }
      // Do not return here: bar-close exits also apply to a held position.
     }
   if(!new_bar) return;

   double sma[], atr[];
   ArraySetAsSeries(sma, true);
   ArraySetAsSeries(atr, true);
   if(CopyBuffer(g_sma, 0, 1, 5, sma) != 5 || !ValidSeries(sma, 5)) return;
   if(CopyBuffer(g_atr, 0, 1, 15, atr) != 15 || !ValidSeries(atr, 15)) return;
   MqlRates bars[];
   ArraySetAsSeries(bars, true);
   if(CopyRates(_Symbol, _Period, 1, 1, bars) != 1) return;
   if(!MathIsValidNumber(bars[0].high) || !MathIsValidNumber(bars[0].low) || !MathIsValidNumber(bars[0].close)
      || bars[0].low <= 0.0 || bars[0].high < bars[0].low) return;

   double ma_now = 0.0, ma_prev = 0.0;
   for(int i = 0; i < ATR_MA_PERIOD; i++)
     {
      ma_now += atr[i];
      ma_prev += atr[i + 1];
     }
   ma_now /= ATR_MA_PERIOD;
   ma_prev /= ATR_MA_PERIOD;
   bool atr_up = atr[1] <= ma_prev && atr[0] > ma_now;
   bool atr_dn = atr[1] >= ma_prev && atr[0] < ma_now;
   bool above = bars[0].close > sma[0];
   bool below = bars[0].close < sma[0];
   bool flat = MathAbs(sma[0] - sma[SLOPE_BARS]) < flat_atr_mult * atr[0];
   bool spec = (bars[0].high - bars[0].low) > spec_atr_mult * atr[0];
   bool long_setup = above && atr_up && !flat && !spec;
   bool short_setup = below && atr_dn && !flat && !spec;

   bool held_long = held_side == 1;
   bool held_short = held_side == -1;
   bool exit_long = held_long && (below || short_setup);
   bool exit_short = held_short && (above || long_setup);

   bool exited = false;
   if(exit_long || exit_short)
     {
      if(Trade_CloseAllOwn(g_ctx) < 1)
         Signal_Log(g_ctx, "close_refused", StringFormat("side=%d", held_side));
      int after = 0, after_pending = 0;
      if(!Trade_ReadOwnBook(g_ctx, after, after_pending)) { g_uncertain = true; return; }
      if(after != 0 || after_pending != 0) return;
      own = 0;
      pending = 0;
      exited = true;
     }

   double long_entry = tick.ask;
   double long_sl = OnGrid(MathMin(bars[0].low, long_entry - sl_min_pips * pip));
   double long_tp = OnGrid(long_entry + tp_pips * pip);
   double short_entry = tick.bid;
   double short_sl = OnGrid(MathMax(bars[0].high, short_entry + sl_min_pips * pip));
   double short_tp = OnGrid(short_entry - tp_pips * pip);
   double long_dist = (long_entry - long_sl) / _Point;
   double short_dist = (short_sl - short_entry) / _Point;
   bool can_trade = !g_uncertain && !Trade_IsBlocked() && own == 0;
   double lot = 0.0;
   if(long_setup && can_trade && long_sl > 0.0 && long_dist > 0.0 && long_tp > long_entry)
      lot = Risk_LotForCashRisk(g_ctx, InpRiskPerTrade, long_dist);
   else if(short_setup && can_trade && short_dist > 0.0 && short_tp > 0.0 && short_tp < short_entry)
      lot = Risk_LotForCashRisk(g_ctx, InpRiskPerTrade, short_dist);
   bool risk_ok = MathIsValidNumber(lot) && lot > 0.0;
   string signal = long_setup && can_trade && risk_ok ? "long" : (short_setup && can_trade && risk_ok ? "short" : "none");

   // One compact record per bar, written after checked exit processing and before entry.
   Signal_Log(g_ctx, "SIGNAL_EVAL", StringFormat("bar_time=%s;shift=1;signal=%s;own_count=%d;max_positions=%d;lot=%.8f;above=%d;below=%d;atr_up=%d;atr_dn=%d;flat=%d;spec=%d;long_setup=%d;short_setup=%d;held_long=%d;held_short=%d;can_trade=%d;risk_ok=%d;exit=%d;exit_requested=%d", TimeToString(bars[0].time, TIME_DATE | TIME_SECONDS), signal, own, InpMaxPositions, signal == "none" ? 0.0 : lot, above ? 1 : 0, below ? 1 : 0, atr_up ? 1 : 0, atr_dn ? 1 : 0, flat ? 1 : 0, spec ? 1 : 0, long_setup ? 1 : 0, short_setup ? 1 : 0, held_long ? 1 : 0, held_short ? 1 : 0, can_trade ? 1 : 0, risk_ok ? 1 : 0, exited ? 1 : 0, (exit_long || exit_short) ? 1 : 0));

   if(signal == "long")
     {
      if(!Trade_OpenLong(g_ctx, lot, long_sl, long_tp))
         Signal_Log(g_ctx, "order_refused", StringFormat("side=long;sl=%.10f;tp=%.10f", long_sl, long_tp));
     }
   else if(signal == "short")
     {
      if(!Trade_OpenShort(g_ctx, lot, short_sl, short_tp))
         Signal_Log(g_ctx, "order_refused", StringFormat("side=short;sl=%.10f;tp=%.10f", short_sl, short_tp));
     }
  }
