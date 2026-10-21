//+------------------------------------------------------------------+
//| Development-only actual-fill bracket probe.                      |
//| It is never a production strategy: one 0.01-lot long attempt     |
//| proves the current audited kernel's post-fill diagnostic chain.  |
//+------------------------------------------------------------------+
#include "../Include/RTB/StrategyContext.mqh"
#include "../Include/RTB/PositionOwnership.mqh"
#include "../Include/RTB/TradeManagement.mqh"
#include "../Include/RTB/SignalLogger.mqh"

input long InpMagicNumber = 160001;
input bool InpDiagnosticMode = false;

enum ENUM_PROBE_MODE { BRACKET_ONLY, CLOSE_ONLY, MANAGEMENT };
input ENUM_PROBE_MODE InpProbeMode = BRACKET_ONLY;
input double InpProbeRewardMultiple = 3.0;
// Fixture-only observations, not elapsed time or a market-frequency claim.
const int PROBE_MAX_TICKS = 4096;
const double PROBE_GOLD_PIP = 0.10;
const double PROBE_BE = 25.0 * PROBE_GOLD_PIP;
const double PROBE_TRAIL = 35.0 * PROBE_GOLD_PIP;

SStrategyContext g_ctx;
bool g_attempted = false;
bool g_halted = false;
bool g_ready = false;
STradeStopSnapshot g_initial;
bool g_be_observed = false;
bool g_trail_observed = false;
bool g_unobservable = false;
int g_observations = 0;

void Probe_Halt(const string outcome)
  {
   g_halted = true;
   g_ready = false;
   Signal_Log(g_ctx, "post_fill_probe_outcome",
              StringFormat("result=%s;be_observed=%d;trail_observed=%d",
                           outcome, (int)g_be_observed, (int)g_trail_observed));
  }

bool Probe_CloseVerified(const bool ack, const bool book_ok, const int positions, const int pending)
  {
   return ack && book_ok && positions == 0 && pending == 0;
  }

bool Probe_Reachable(const double span, const double tick_size)
  {
   return MathIsValidNumber(span) && MathIsValidNumber(tick_size) && tick_size > 0.0
          && span > PROBE_TRAIL + tick_size && span > PROBE_BE + tick_size;
  }

bool Probe_RewardValid(const double rr)
  {
   return MathIsValidNumber(rr) && rr > 0.0;
  }

double Probe_PlannedSpan(const double rr, const double ask, const double sl)
  {
   return rr * (ask - sl);
  }

bool Probe_Triggered(const bool be, const double profit)
  {
   return MathIsValidNumber(profit) && ((be && profit >= PROBE_TRAIL) || (!be && profit >= PROBE_BE));
  }

bool Probe_ManagementVerified(const bool be, const bool trail, const bool flat)
  {
   return be && trail && flat;
  }

bool Probe_TargetMatches(const double sl, const double target, const double tick_size)
  {
   return MathIsValidNumber(sl) && MathAbs(sl - target) <= tick_size * 1e-7;
  }

bool Probe_Valid(const STradeStopSnapshot &value)
  {
   return value.ticket > 0 && value.identifier > 0 && value.side == POSITION_TYPE_BUY
          && MathIsValidNumber(value.volume) && value.volume == 0.01
          && MathIsValidNumber(value.opened) && value.opened > 0.0
          && MathIsValidNumber(value.tp) && value.tp > value.opened
          && MathIsValidNumber(value.sl) && value.sl > 0.0;
  }

bool Probe_StableIdentity(const STradeStopSnapshot &value)
  {
   return Probe_Valid(value) && value.ticket == g_initial.ticket
          && value.identifier == g_initial.identifier && value.side == g_initial.side
          && value.volume == g_initial.volume && value.opened == g_initial.opened
          && value.tp == g_initial.tp;
  }

bool Probe_SameIdentity(const STradeStopSnapshot &value)
  {
   return Probe_Valid(value) && value.ticket == g_initial.ticket
          && value.identifier == g_initial.identifier && value.side == g_initial.side
          && value.volume == g_initial.volume && value.opened == g_initial.opened
          && value.tp == g_initial.tp && value.sl >= g_initial.sl;
  }

void Probe_Capture(const double requested_sl, const double tick_size)
  {
   int positions = 0, pending = 0;
   STradeStopSnapshot observed;
   if(Trade_IsBlocked() || !Trade_ReadOwnBook(g_ctx, positions, pending)
      || positions != 1 || pending != 0
      || !Trade_ReadSingleOwnStop(g_ctx, observed) || !Probe_Valid(observed)
      || !Probe_TargetMatches(observed.sl, requested_sl, tick_size) || observed.sl >= observed.opened)
     {
      Probe_Halt("readiness_unconfirmed");
      return;
     }
   g_initial = observed;
   if(InpProbeMode == MANAGEMENT
      && !Probe_Reachable(observed.tp - observed.opened,
                         SymbolInfoDouble(_Symbol, SYMBOL_TRADE_TICK_SIZE)))
     {
      g_unobservable = true;
      Signal_Log(g_ctx, "post_fill_probe_unobserved", "result=actual_bracket_unreachable");
     }
   g_ready = true;
   Signal_Log(g_ctx, "post_fill_probe_ready", "result=close_ready");
  }

// True consumes this tick; false requests the existing independently checked close.
bool Probe_ManagementTick(const STradeStopSnapshot &observed)
  {
   g_observations++;
   if(g_unobservable || (g_be_observed && g_trail_observed) || g_observations >= PROBE_MAX_TICKS)
      return false;
   MqlTick quote;
   const double tick_size = SymbolInfoDouble(_Symbol, SYMBOL_TRADE_TICK_SIZE);
   if(!SymbolInfoTick(_Symbol, quote) || !MathIsValidNumber(quote.bid) || quote.bid <= 0.0
      || !MathIsValidNumber(tick_size) || tick_size <= 0.0)
     {
      Probe_Halt("management_quote_unconfirmed");
      return true;
     }
   const double profit = quote.bid - observed.opened;
   if(!Probe_Triggered(g_be_observed, profit))
      return true;
   const double target = g_be_observed ? quote.bid - PROBE_TRAIL : observed.opened;
   if(!Trade_StopOnTickGrid(target, tick_size))
     {
      Probe_Halt("management_target_offgrid");
      return true;
     }
   if(target <= observed.sl)
      return true;
   const bool tightened = Trade_TightenOwnStopByTicket(g_ctx, g_initial.ticket, target);
   int positions = 0, pending = 0;
   STradeStopSnapshot after;
   if(!tightened || !Trade_ReadOwnBook(g_ctx, positions, pending)
      || positions != 1 || pending != 0
      || !Trade_ReadOwnStopByTicket(g_ctx, g_initial.ticket, after)
      || !Probe_StableIdentity(after) || after.sl <= observed.sl
      || !Probe_TargetMatches(after.sl, target, tick_size))
     {
      Probe_Halt("tighten_unconfirmed");
      return true;
     }
   // Retain actual checked SL, including permitted tick-relative binary noise.
   g_initial.sl = after.sl;
   if(!g_be_observed)
     {
      g_be_observed = true;
      Signal_Log(g_ctx, "post_fill_probe_be", "result=verified");
     }
   else
     {
      g_trail_observed = true;
      Signal_Log(g_ctx, "post_fill_probe_trail", "result=verified");
     }
   return true;
  }

// CLOSE_ONLY deliberately closes on the NEXT tick, not the entry/readback tick.
void Probe_Manage()
  {
   int positions = 0, pending = 0;
   if(Trade_IsBlocked() || !Trade_ReadOwnBook(g_ctx, positions, pending))
     {
      Probe_Halt("preclose_unconfirmed");
      return;
     }
   if(positions == 0 && pending == 0)
     {
      Probe_Halt("flat_unobserved_close");
      return;
     }
   STradeStopSnapshot observed;
   if(positions != 1 || pending != 0
      || !Trade_ReadOwnStopByTicket(g_ctx, g_initial.ticket, observed)
      || !Probe_SameIdentity(observed)
      || (InpProbeMode == MANAGEMENT && observed.sl != g_initial.sl))
     {
      Probe_Halt("identity_unconfirmed");
      return;
     }
   if(InpProbeMode == MANAGEMENT && Probe_ManagementTick(observed))
      return;
   // Consume authority before dispatch; no retry, even after a false acknowledgement.
   g_ready = false;
   const bool ack = Trade_CloseOwn(g_ctx, g_initial.ticket);
   const bool book_ok = Trade_ReadOwnBook(g_ctx, positions, pending);
   if(Probe_CloseVerified(ack, book_ok, positions, pending))
     {
      if(InpProbeMode != MANAGEMENT)
         Probe_Halt("close_verified");
      else if(Probe_ManagementVerified(g_be_observed, g_trail_observed, true))
         Probe_Halt("management_verified");
      else
         Probe_Halt("management_milestones_unobserved");
     }
   else
      Probe_Halt("close_unconfirmed");
  }

int OnInit()
  {
   if(!MQLInfoInteger(MQL_TESTER))
      return INIT_FAILED;
   if(InpProbeMode != BRACKET_ONLY && InpProbeMode != CLOSE_ONLY && InpProbeMode != MANAGEMENT)
      return INIT_PARAMETERS_INCORRECT;
   if(InpProbeMode != BRACKET_ONLY && (_Symbol != "XAUUSD" || _Period != PERIOD_H1))
      return INIT_PARAMETERS_INCORRECT;
   return Context_Init(g_ctx, InpMagicNumber, _Symbol, PERIOD_H1, 1, InpDiagnosticMode)
          ? INIT_SUCCEEDED
          : INIT_FAILED;
  }

void OnTick()
  {
   if(g_halted)
      return;
   if(g_attempted)
     {
      if(InpProbeMode != BRACKET_ONLY && g_ready)
         Probe_Manage();
      return;
     }

   if(InpProbeMode != BRACKET_ONLY)
     {
      int positions = 0, pending = 0;
      if(Trade_IsBlocked() || !Trade_ReadOwnBook(g_ctx, positions, pending)
         || positions != 0 || pending != 0)
        {
         Probe_Halt("entry_book_unconfirmed");
         return;
        }
     }

   MqlTick quote;
   const double tick_size = SymbolInfoDouble(_Symbol, SYMBOL_TRADE_TICK_SIZE);
   const double point = SymbolInfoDouble(_Symbol, SYMBOL_POINT);
   long stops_level = 0;
   if(!SymbolInfoInteger(_Symbol, SYMBOL_TRADE_STOPS_LEVEL, stops_level))
     {
      Probe_Halt("stops_level_unconfirmed");
      return;
     }
   if(!SymbolInfoTick(_Symbol, quote) || !MathIsValidNumber(quote.ask) || quote.ask <= 0.0
      || !MathIsValidNumber(tick_size) || tick_size <= 0.0
      || !MathIsValidNumber(point) || point <= 0.0 || stops_level < 0)
     {
      if(InpProbeMode != BRACKET_ONLY)
         Probe_Halt("invalid_quote");
      return;
     }

   const double minimum_ticks = MathMax(100.0, (double)stops_level * point / tick_size + 2.0);
   const double requested_sl = MathFloor((quote.ask - minimum_ticks * tick_size) / tick_size) * tick_size;
   if(!MathIsValidNumber(requested_sl) || requested_sl <= 0.0 || requested_sl >= quote.ask)
     {
      if(InpProbeMode != BRACKET_ONLY)
         Probe_Halt("invalid_stop");
      return;
     }

   if(InpProbeMode == MANAGEMENT
      && (!Probe_RewardValid(InpProbeRewardMultiple)
          || !Probe_Reachable(Probe_PlannedSpan(InpProbeRewardMultiple, quote.ask, requested_sl), tick_size)))
     {
      Probe_Halt("planned_bracket_unreachable");
      return;
     }
   const double reward_multiple = InpProbeMode == MANAGEMENT ? InpProbeRewardMultiple : 3.0;
   g_attempted = true;
   const double lot = 0.01;
   const ENUM_TRADE_BRACKET_RESULT result = Trade_OpenLongPostFillBracket(g_ctx, lot, requested_sl, reward_multiple);
   if(result != TRADE_BRACKET_FINALIZED)
     {
      Signal_Log(g_ctx, "post_fill_probe_outcome", StringFormat("result=%d", (int)result));
      if(InpProbeMode != BRACKET_ONLY)
         Probe_Halt("entry_not_finalized");
      return;
     }

   if(InpProbeMode != BRACKET_ONLY)
     {
      Probe_Capture(requested_sl, tick_size);
      return;
     }

   for(int index = 0; index < PositionsTotal(); index++)
     {
      const ulong ticket = PositionGetTicket(index);
      if(ticket == 0 || !Ownership_IsOwn(g_ctx, ticket))
         continue;
      Signal_Log(g_ctx, "post_fill_probe_readback",
                 StringFormat("requested_sl=%.10f;observed_sl=%.10f;observed_tp=%.10f;tick_size=%.10f;result=finalized",
                              requested_sl, PositionGetDouble(POSITION_SL), PositionGetDouble(POSITION_TP),
                              tick_size));
      return;
     }
   Signal_Log(g_ctx, "post_fill_probe_outcome", "result=finalized_position_missing");
  }
