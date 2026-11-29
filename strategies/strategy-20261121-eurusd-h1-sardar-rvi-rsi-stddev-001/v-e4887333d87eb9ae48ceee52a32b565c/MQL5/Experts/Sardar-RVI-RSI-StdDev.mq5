#property strict
#include "../Include/RTB/StrategyContext.mqh"
#include "../Include/RTB/PositionOwnership.mqh"
#include "../Include/RTB/RiskSizing.mqh"
#include "../Include/RTB/TradeManagement.mqh"
#include "../Include/RTB/SignalLogger.mqh"

// RVI zero crossing, confirmed by RSI and standard deviation direction.
// RTB_DEPENDENCY iRVI PERIOD_CURRENT g_rvi 0 1 30
// RTB_DEPENDENCY iRVI_prev PERIOD_CURRENT g_rvi 0 2 30
// RTB_DEPENDENCY iRSI PERIOD_CURRENT g_rsi 0 1 30
// RTB_DEPENDENCY iRSI_prev PERIOD_CURRENT g_rsi 0 2 30
// RTB_DEPENDENCY iStdDev PERIOD_CURRENT g_stddev 0 1 30
// RTB_DEPENDENCY iStdDev_prev PERIOD_CURRENT g_stddev 0 2 30

input long InpMagicNumber = 2026112101;
input int InpMaxPositions = 1;
input double InpRiskPerTrade = 50.0;
input double InpFixedLot = 0.0;
input bool InpDiagnosticMode = false;
input int sl_pips = 45;
input int tp_pips = 100;
input int be_pips = 30;

SStrategyContext g_ctx;
int g_rvi = INVALID_HANDLE;
int g_rsi = INVALID_HANDLE;
int g_stddev = INVALID_HANDLE;
bool g_uncertain = false;

int OnInit()
  {
   if(InpMaxPositions != 1 || InpFixedLot != 0.0 || !MathIsValidNumber(InpRiskPerTrade) || InpRiskPerTrade <= 0.0 || InpRiskPerTrade > 50.0 || sl_pips < 35 || tp_pips < 1 || be_pips < 1)
      return INIT_PARAMETERS_INCORRECT;
   if(!Context_Init(g_ctx, InpMagicNumber, _Symbol, _Period, InpMaxPositions, InpDiagnosticMode)) return INIT_FAILED;
   g_rvi = iRVI(_Symbol, _Period, 10);
   if(g_rvi == INVALID_HANDLE) return INIT_FAILED;
   g_rsi = iRSI(_Symbol, _Period, 14, PRICE_CLOSE);
   if(g_rsi == INVALID_HANDLE) return INIT_FAILED;
   g_stddev = iStdDev(_Symbol, _Period, 20, 0, MODE_SMA, PRICE_CLOSE);
   if(g_stddev == INVALID_HANDLE) return INIT_FAILED;
   return INIT_SUCCEEDED;
  }

void OnDeinit(const int reason)
  {
   if(g_rvi != INVALID_HANDLE) IndicatorRelease(g_rvi);
   if(g_rsi != INVALID_HANDLE) IndicatorRelease(g_rsi);
   if(g_stddev != INVALID_HANDLE) IndicatorRelease(g_stddev);
  }

double OnGrid(const double price)
  {
   double tick_size = SymbolInfoDouble(_Symbol, SYMBOL_TRADE_TICK_SIZE);
   if(!MathIsValidNumber(tick_size) || tick_size <= 0.0) tick_size = _Point;
   return NormalizeDouble(MathRound(price / tick_size) * tick_size, _Digits);
  }

bool Valid(const double &values[])
  {
   for(int i = 0; i < 2; i++)
      if(!MathIsValidNumber(values[i]) || values[i] == EMPTY_VALUE) return false;
   return true;
  }

void OnTick()
  {
   MqlTick tick;
   if(!SymbolInfoTick(_Symbol, tick) || tick.time <= 0 || !MathIsValidNumber(tick.bid) || !MathIsValidNumber(tick.ask) || tick.bid <= 0.0 || tick.ask < tick.bid || _Point <= 0.0) return;
   double pip = (_Digits == 3 || _Digits == 5) ? 10.0 * _Point : _Point;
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
      bool reach_be = held_long ? tick.bid - snap.opened >= be_pips * pip : snap.opened - tick.ask >= be_pips * pip;
      bool needs_be = held_long ? snap.sl < snap.opened : snap.sl > snap.opened;
      if(reach_be && needs_be)
        {
         if(!Trade_TightenOwnStopByTicket(g_ctx, snap.ticket, snap.opened)) Signal_Log(g_ctx, "breakeven_refused", "reason=unconfirmed");
        }
     }
   if(!Context_IsNewBar(g_ctx)) return;
   double rvi[], rsi[], stddev[];
   ArraySetAsSeries(rvi, true); ArraySetAsSeries(rsi, true); ArraySetAsSeries(stddev, true);
   if(CopyBuffer(g_rvi, 0, 1, 2, rvi) != 2 || CopyBuffer(g_rsi, 0, 1, 2, rsi) != 2 || CopyBuffer(g_stddev, 0, 1, 2, stddev) != 2) return;
   if(!Valid(rvi) || !Valid(rsi) || !Valid(stddev)) return;
   MqlRates bars[];
   ArraySetAsSeries(bars, true);
   if(CopyRates(_Symbol, _Period, 1, 1, bars) != 1) return;
   bool long_setup = rvi[1] <= 0.0 && rvi[0] > 0.0 && rsi[0] > rsi[1] && stddev[0] > stddev[1];
   bool short_setup = rvi[1] >= 0.0 && rvi[0] < 0.0 && rsi[0] < rsi[1] && stddev[0] < stddev[1];
   bool exit_requested = (held_long && short_setup) || (held_short && long_setup);
   bool exited = false;
   if(exit_requested)
     {
      if(Trade_CloseAllOwn(g_ctx) < 1) Signal_Log(g_ctx, "close_refused", "reason=opposite_signal");
      int after = 0, after_pending = 0;
      if(!Trade_ReadOwnBook(g_ctx, after, after_pending) || after != 0 || after_pending != 0) { g_uncertain = true; return; }
      own = 0; held_long = false; held_short = false; exited = true;
     }
   bool can_trade = !g_uncertain && !Trade_IsBlocked();
   double long_sl = OnGrid(tick.ask - sl_pips * pip);
   double short_sl = OnGrid(tick.bid + sl_pips * pip);
   double long_dist = tick.ask - long_sl;
   double short_dist = short_sl - tick.bid;
   bool want_long = long_setup && can_trade && !held_long && long_sl > 0.0 && long_sl < tick.bid && long_dist > 0.0;
   bool want_short = short_setup && can_trade && !held_short && short_sl > tick.ask && short_dist > 0.0;
   double lot = want_long ? Risk_LotForCashRisk(g_ctx, InpRiskPerTrade, long_dist / _Point) : (want_short ? Risk_LotForCashRisk(g_ctx, InpRiskPerTrade, short_dist / _Point) : 0.0);
   bool risk_ok = MathIsValidNumber(lot) && lot > 0.0;
   string signal = want_long && risk_ok ? "long" : (want_short && risk_ok ? "short" : "none");
   bool long_ready = signal == "long";
   bool short_ready = signal == "short";
   bool setup_blocked = !long_setup && !short_setup;
   Signal_Log(g_ctx, "SIGNAL_EVAL", StringFormat("bar_time=%s;shift=1;signal=%s;own_count=%d;max_positions=%d;lot=%.8f;long_ready=%d;short_ready=%d;can_trade=%d;risk_ok=%d;setup_blocked=%d;exit=%d;exit_requested=%d", TimeToString(bars[0].time, TIME_DATE | TIME_SECONDS), signal, own, InpMaxPositions, signal == "none" ? 0.0 : lot, long_ready ? 1 : 0, short_ready ? 1 : 0, can_trade ? 1 : 0, risk_ok ? 1 : 0, setup_blocked ? 1 : 0, exited ? 1 : 0, exit_requested ? 1 : 0));
   if(signal == "long")
     {
      double tp = OnGrid(tick.ask + tp_pips * pip);
      if(!Trade_OpenLong(g_ctx, lot, long_sl, tp)) Signal_Log(g_ctx, "entry_refused", "side=long");
      return;
     }
   if(signal == "short")
     {
      double tp = OnGrid(tick.bid - tp_pips * pip);
      if(!Trade_OpenShort(g_ctx, lot, short_sl, tp)) Signal_Log(g_ctx, "entry_refused", "side=short");
      return;
     }
  }
