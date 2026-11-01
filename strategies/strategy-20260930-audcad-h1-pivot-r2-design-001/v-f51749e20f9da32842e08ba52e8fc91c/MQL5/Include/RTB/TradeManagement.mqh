//+------------------------------------------------------------------+
//|                                            TradeManagement.mqh   |
//|  RTB audited kernel -- change `rtb-flow-generation-front`, Slice |
//|  1. See StrategyContext.mqh's header for the "why outside         |
//|  src/rtb" placement rationale.                                    |
//|                                                                    |
//|  THE ONLY functions in the entire generated project that touch    |
//|  CTrade / place, modify, or close a position. Generated logic      |
//|  (Slice 2) never calls CTrade directly -- it calls these five      |
//|  wrappers (Trade_OpenLong, Trade_OpenShort, Trade_OpenLongPostFillBracket,|
//|  Trade_CloseOwn, Trade_CloseAllOwn), which unconditionally set the magic number |
//|  from `ctx` (a generated project cannot open a position under      |
//|  any OTHER magic, even by mistake) and refuse to open a new        |
//|  position once Ownership_CountOwn() has already reached             |
//|  ctx.max_positions.                                                 |
//|                                                                    |
//|  Versioned together with the rest of the kernel via                |
//|  StrategyContext.mqh's RTB_KERNEL_VERSION.                          |
//+------------------------------------------------------------------+
#include <Trade\Trade.mqh>
#include "StrategyContext.mqh"
#include "PositionOwnership.mqh"
#include "SignalLogger.mqh"

//+------------------------------------------------------------------+
//| Trade_ResultIsSuccess -- true iff `retcode` is one of the server   |
//| retcodes CTrade itself treats as "the trade request actually       |
//| went through" (TRADE_RETCODE_DONE / _DONE_PARTIAL / _PLACED) --    |
//| a truthy CTrade call return value alone is NOT sufficient: it      |
//| reflects local request-building success, not the server's own      |
//| outcome.                                                            |
//+------------------------------------------------------------------+
bool Trade_ResultIsSuccess(const uint retcode)
  {
   return retcode == TRADE_RETCODE_DONE
       || retcode == TRADE_RETCODE_DONE_PARTIAL
       || retcode == TRADE_RETCODE_PLACED;
  }

//+------------------------------------------------------------------+
//| Post-fill bracket state is kernel-owned: generated code can read  |
//| it, but cannot clear it, mutate CTrade, or select a ticket.       |
//|                                                                    |
//| `TRADE_BRACKET_REQUEST_REJECTED` is APPENDED, never inserted: the  |
//| members are ordinals and `(int)result` is what a caller writes     |
//| into its own diagnostic payload, so renumbering the list would     |
//| silently relabel already-recorded outcomes. It is returned ONLY for |
//| a request the server DEFINITIVELY rejected -- named INVALID_STOPS   |
//| retcode, zero result deal, and an own-position count unchanged      |
//| against the count recorded immediately before the request was sent. |
//| That is not a success and not an unconfirmed fill: nothing was       |
//| executed, no close is attempted, `g_trade_blocked` is left false,    |
//| and the next eligible bar may attempt its own entry.                 |
//+------------------------------------------------------------------+
enum ENUM_TRADE_BRACKET_RESULT
  {
   TRADE_BRACKET_FINALIZED,
   TRADE_BRACKET_CLOSED_VERIFIED,
   TRADE_BRACKET_CLOSE_UNCONFIRMED_ESCALATED,
   TRADE_BRACKET_REFUSED_BLOCKED,
   TRADE_BRACKET_REFUSED_INPUT,
   TRADE_BRACKET_REQUEST_REJECTED
  };

bool g_trade_blocked = false;
ENUM_TRADE_BRACKET_RESULT g_trade_last_bracket_result = TRADE_BRACKET_REFUSED_INPUT;

bool Trade_IsBlocked()
  {
   return g_trade_blocked;
  }

ENUM_TRADE_BRACKET_RESULT Trade_LastBracketResult()
  {
   return g_trade_last_bracket_result;
  }

ENUM_TRADE_BRACKET_RESULT Trade_SetBracketResult(const ENUM_TRADE_BRACKET_RESULT result)
  {
   g_trade_last_bracket_result = result;
   return result;
  }

void Trade_Block(const SStrategyContext &ctx, const string reason)
  {
   g_trade_blocked = true;
   Signal_Log(ctx, "trade_bracket_blocked", reason);
  }

bool Trade_NormalizeLongTpDown(const double raw_tp, const double tick_size, double &tp)
  {
   if(!MathIsValidNumber(raw_tp) || !MathIsValidNumber(tick_size) || tick_size <= 0.0)
      return false;
   tp = MathFloor(raw_tp / tick_size + 1e-8) * tick_size;
   // Allow only the snap's own 1e-8-tick representation gap. Prices farther
   // below a grid point still round down; invalid or non-positive TP refuses.
   return MathIsValidNumber(tp) && tp > 0.0 && tp <= raw_tp + tick_size * 1e-8;
  }

// A broker can retain a tick-valid bracket with only binary representation
// noise. The tolerance is deliberately tick-relative and far below one tick:
// it recognizes the same submitted price, never a materially different one.
bool Trade_BracketMatchesLive(const SStrategyContext &ctx, const ulong ticket,
                              const double sl, const double tp, const double tick_size)
  {
   if(!MathIsValidNumber(sl) || !MathIsValidNumber(tp)
      || !MathIsValidNumber(tick_size) || tick_size <= 0.0)
      return false;
   if(!Ownership_IsOwn(ctx, ticket))
      return false;
   const double live_sl = PositionGetDouble(POSITION_SL);
   const double live_tp = PositionGetDouble(POSITION_TP);
   const double tolerance = tick_size * 1e-7;
   return MathIsValidNumber(live_sl) && MathIsValidNumber(live_tp)
       && MathAbs(live_sl - sl) <= tolerance
       && MathAbs(live_tp - tp) <= tolerance;
  }

// A successful modify may report that the request made no change because the
// server already has the requested bracket. Readback remains mandatory.
bool Trade_ModifyRetcodeCompleted(const uint retcode)
  {
   return retcode == TRADE_RETCODE_DONE || retcode == TRADE_RETCODE_NO_CHANGES;
  }

// The deal is the causal record for this request. Its position identifier
// remains stable when netting updates an existing ticket and when hedging
// creates a new one, unlike a before/after ticket snapshot.
bool Trade_FindExactResultPosition(const SStrategyContext &ctx,
                                   const long position_identifier, ulong &ticket)
  {
   if(position_identifier <= 0)
      return false;
   int found = 0;
   const int total = PositionsTotal();
   for(int i = 0; i < total; i++)
     {
      const ulong candidate = PositionGetTicket(i);
      if(candidate == 0)
         continue;
      long observed_identifier = 0;
      if(!PositionGetInteger(POSITION_IDENTIFIER, observed_identifier))
         return false;
      if(observed_identifier != position_identifier)
         continue;
      if(!Ownership_IsOwn(ctx, candidate))
         return false;
      found++;
      ticket = candidate;
     }
   return found == 1 && ticket != 0;
  }

bool Trade_VerifyClosedOwnTicket(const SStrategyContext &ctx, const ulong ticket,
                                 const int own_before_close)
  {
   if(PositionSelectByTicket(ticket))
      return false;
   return Ownership_CountOwn(ctx) == own_before_close - 1;
  }

ENUM_TRADE_BRACKET_RESULT Trade_CloseProvenBracketPosition(const SStrategyContext &ctx,
                                                            const ulong ticket,
                                                            const string reason)
  {
   const int own_before_close = Ownership_CountOwn(ctx);
   if(Ownership_IsOwn(ctx, ticket))
     {
      CTrade trade;
      trade.SetExpertMagicNumber(ctx.magic);
      trade.PositionClose(ticket);
      const uint retcode = trade.ResultRetcode();
      if(!Trade_ResultIsSuccess(retcode))
         Signal_Log(ctx, "trade_error", StringFormat("operation=bracket_close;retcode=%u", retcode));
     }
   if(Trade_VerifyClosedOwnTicket(ctx, ticket, own_before_close))
     {
      g_trade_last_bracket_result = TRADE_BRACKET_CLOSED_VERIFIED;
      Signal_Log(ctx, "trade_bracket_closed", reason);
      return g_trade_last_bracket_result;
     }
   g_trade_last_bracket_result = TRADE_BRACKET_CLOSE_UNCONFIRMED_ESCALATED;
   Signal_Log(ctx, "trade_bracket_escalated", reason);
   return g_trade_last_bracket_result;
  }

// Opens with original SL plus a conservative provisional TP, then finalizes
// once from a positively identified fill, modifying at most once when needed.
ENUM_TRADE_BRACKET_RESULT Trade_OpenLongPostFillBracket(const SStrategyContext &ctx,
                                                         const double lot, const double sl,
                                                         const double reward_multiple)
  {
   if(g_trade_blocked)
      return Trade_SetBracketResult(TRADE_BRACKET_REFUSED_BLOCKED);
   double provisional_tp = 0.0;
   MqlTick quote;
   const double tick_size = SymbolInfoDouble(ctx.symbol, SYMBOL_TRADE_TICK_SIZE);
   if(!MathIsValidNumber(lot) || !MathIsValidNumber(sl) || !MathIsValidNumber(reward_multiple)
      || lot <= 0.0 || sl <= 0.0 || reward_multiple <= 0.0
      || !SymbolInfoTick(ctx.symbol, quote)
      || !Trade_NormalizeLongTpDown(quote.ask + reward_multiple * (quote.ask - sl),
                                    tick_size, provisional_tp))
      return Trade_SetBracketResult(TRADE_BRACKET_REFUSED_INPUT);
   if(Ownership_CountOwn(ctx) >= ctx.max_positions)
      return Trade_SetBracketResult(TRADE_BRACKET_REFUSED_INPUT);

   // The owned-position count immediately BEFORE the request is sent is the
   // reference the definitive-rejection proof below compares against once the
   // request returns. It is a separate read from the max_positions guard above
   // on purpose: that guard is a pre-trade refusal and must keep its own
   // meaning, while this snapshot is evidence about THIS request.
   const int own_before_request = Ownership_CountOwn(ctx);

   Signal_Log(ctx, "trade_bracket_provisional",
              StringFormat("ask=%.10f;raw_tp=%.10f;provisional_tp=%.10f;provisional_rounding=%.10f",
                           quote.ask, quote.ask + reward_multiple * (quote.ask - sl), provisional_tp,
                           provisional_tp - (quote.ask + reward_multiple * (quote.ask - sl))));

   CTrade trade;
   trade.SetExpertMagicNumber(ctx.magic);
   trade.Buy(lot, ctx.symbol, 0.0, sl, provisional_tp);
   const uint retcode = trade.ResultRetcode();
   // TRADE_RETCODE_INVALID_STOPS (10016) is the server refusing the REQUEST
   // ITSELF -- the official return-code reference defines it as "invalid stops
   // in the request", so nothing was executed. It only counts as a definitive
   // rejection when the request is ALSO proven position-free: no result deal
   // exists, and the own-position count is unchanged against the count taken
   // immediately before the send. Absent or contradictory proof (a deal exists,
   // or ownership moved -- including a position closed by something else during
   // the request) falls through to the permanent block below, unchanged. Every
   // other non-DONE retcode -- TIMEOUT, ERROR, PLACED, a zero/local failure,
   // anything else -- is execution-uncertain and keeps that same permanent
   // block. Nothing here retries the order, and an already-latched
   // `g_trade_blocked` is never cleared: the function's own entry guard above
   // has already returned for that case.
   if(retcode == TRADE_RETCODE_INVALID_STOPS
      && trade.ResultDeal() == 0
      && Ownership_CountOwn(ctx) == own_before_request)
     {
      Signal_Log(ctx, "trade_bracket_request_rejected",
                 StringFormat("operation=buy;retcode=%u", retcode));
      return Trade_SetBracketResult(TRADE_BRACKET_REQUEST_REJECTED);
     }
   if(retcode != TRADE_RETCODE_DONE && retcode != TRADE_RETCODE_DONE_PARTIAL)
     {
      Trade_Block(ctx, StringFormat("reason=fill_unconfirmed;retcode=%u", retcode));
      return Trade_SetBracketResult(TRADE_BRACKET_CLOSE_UNCONFIRMED_ESCALATED);
     }

   const ulong deal = trade.ResultDeal();
   const double fill = trade.ResultPrice();
   const double executed_volume = trade.ResultVolume();
   if(deal == 0 || !MathIsValidNumber(fill) || fill <= 0.0
      || !MathIsValidNumber(executed_volume) || executed_volume <= 0.0)
     {
      Trade_Block(ctx, StringFormat("reason=result_missing;deal=%I64u", deal));
      return Trade_SetBracketResult(TRADE_BRACKET_CLOSE_UNCONFIRMED_ESCALATED);
     }
   if(!HistoryDealSelect(deal))
     {
      Trade_Block(ctx, StringFormat("reason=history_deal_select_failed;deal=%I64u", deal));
      return Trade_SetBracketResult(TRADE_BRACKET_CLOSE_UNCONFIRMED_ESCALATED);
     }
   long position_identifier = 0;
   if(!HistoryDealGetInteger(deal, DEAL_POSITION_ID, position_identifier))
     {
      Trade_Block(ctx, StringFormat("reason=position_identifier_get_failed;deal=%I64u", deal));
      return Trade_SetBracketResult(TRADE_BRACKET_CLOSE_UNCONFIRMED_ESCALATED);
     }
   if(position_identifier <= 0)
     {
      Trade_Block(ctx, StringFormat("reason=position_identifier_invalid;deal=%I64u", deal));
      return Trade_SetBracketResult(TRADE_BRACKET_CLOSE_UNCONFIRMED_ESCALATED);
     }
   ulong ticket = 0;
   if(!Trade_FindExactResultPosition(ctx, position_identifier, ticket))
     {
      Trade_Block(ctx, StringFormat("reason=position_ambiguous;deal=%I64u;position_identifier=%I64d",
                                    deal, position_identifier));
      return Trade_SetBracketResult(TRADE_BRACKET_CLOSE_UNCONFIRMED_ESCALATED);
     }
   Signal_Log(ctx, "trade_bracket_fill",
              StringFormat("ticket=%I64u;requested_volume=%.8f;executed_volume=%.8f;partial=%s",
                           ticket, lot, executed_volume,
                           retcode == TRADE_RETCODE_DONE_PARTIAL ? "true" : "false"));

   double final_tp = 0.0;
   const double raw_final_tp = fill + reward_multiple * (fill - sl);
   if(!Trade_NormalizeLongTpDown(raw_final_tp, tick_size, final_tp))
     {
      Trade_Block(ctx, StringFormat("reason=final_tp_invalid;ticket=%I64u", ticket));
      return Trade_CloseProvenBracketPosition(ctx, ticket, StringFormat("reason=final_tp_invalid;ticket=%I64u", ticket));
     }
   Signal_Log(ctx, "trade_bracket_final",
              StringFormat("ticket=%I64u;fill=%.10f;raw_tp=%.10f;final_tp=%.10f;final_rounding=%.10f",
                           ticket, fill, raw_final_tp, final_tp, final_tp - raw_final_tp));

   if(Trade_BracketMatchesLive(ctx, ticket, sl, final_tp, tick_size))
     {
      Signal_Log(ctx, "trade_bracket_finalized",
                 StringFormat("ticket=%I64u;modified=%s;retcode=%u", ticket, "false", 0));
      return Trade_SetBracketResult(TRADE_BRACKET_FINALIZED);
     }

   trade.PositionModify(ticket, sl, final_tp);
   const uint modify_retcode = trade.ResultRetcode();
   if(Trade_ModifyRetcodeCompleted(modify_retcode)
      && Trade_BracketMatchesLive(ctx, ticket, sl, final_tp, tick_size))
     {
      Signal_Log(ctx, "trade_bracket_finalized",
                 StringFormat("ticket=%I64u;modified=%s;retcode=%u", ticket, "true", modify_retcode));
      return Trade_SetBracketResult(TRADE_BRACKET_FINALIZED);
     }

   Trade_Block(ctx, StringFormat("reason=modify_unconfirmed;retcode=%u;ticket=%I64u",
                                 modify_retcode, ticket));
   return Trade_CloseProvenBracketPosition(ctx, ticket,
                                           StringFormat("reason=modify_unconfirmed;ticket=%I64u", ticket));
  }

//+------------------------------------------------------------------+
//| Trade_OpenLong -- opens a long position of `lot` volume with the  |
//| given `sl`/`tp` (0.0 disables either), magic forced from `ctx`.   |
//| Refuses (returns false, no order sent) if `lot <= 0` or if         |
//| Ownership_CountOwn(ctx) >= ctx.max_positions. Returns true ONLY     |
//| when the server retcode confirms the trade actually went through  |
//| (TRADE_RETCODE_DONE/_DONE_PARTIAL/_PLACED) -- a truthy CTrade      |
//| return value alone does not mean the order was filled.             |
//+------------------------------------------------------------------+
bool Trade_OpenLong(const SStrategyContext &ctx, const double lot, const double sl,
                    const double tp)
  {
   if(g_trade_blocked)
      return false;
   // Non-finite guard BEFORE the `<= 0.0` test: every comparison
   // against NaN is false under IEEE-754, so a NaN lot would sail past
   // `lot <= 0.0` and be handed straight to the trade object as a
   // volume. See RiskSizing.mqh's own NaN NOTE -- that function is this
   // one's usual source of `lot`, and the two guards are deliberately
   // independent so neither is load-bearing alone.
   if(!MathIsValidNumber(lot) || !MathIsValidNumber(sl) || !MathIsValidNumber(tp))
      return false;
   if(lot <= 0.0)
      return false;
   if(Ownership_CountOwn(ctx) >= ctx.max_positions)
      return false;

   CTrade trade;
   trade.SetExpertMagicNumber(ctx.magic);
   trade.Buy(lot, ctx.symbol, 0.0, sl, tp);
   const uint retcode = trade.ResultRetcode();
   if(!Trade_ResultIsSuccess(retcode))
     {
      Signal_Log(ctx, "trade_error", StringFormat("Trade_OpenLong retcode=%u", retcode));
      return false;
     }
   return true;
  }

//+------------------------------------------------------------------+
//| Trade_OpenShort -- the short-side mirror of Trade_OpenLong().     |
//+------------------------------------------------------------------+
bool Trade_OpenShort(const SStrategyContext &ctx, const double lot, const double sl,
                     const double tp)
  {
   if(g_trade_blocked)
      return false;
   // See Trade_OpenLong() above for why the non-finite guard precedes
   // the `<= 0.0` test.
   if(!MathIsValidNumber(lot) || !MathIsValidNumber(sl) || !MathIsValidNumber(tp))
      return false;
   if(lot <= 0.0)
      return false;
   if(Ownership_CountOwn(ctx) >= ctx.max_positions)
      return false;

   CTrade trade;
   trade.SetExpertMagicNumber(ctx.magic);
   trade.Sell(lot, ctx.symbol, 0.0, sl, tp);
   const uint retcode = trade.ResultRetcode();
   if(!Trade_ResultIsSuccess(retcode))
     {
      Signal_Log(ctx, "trade_error", StringFormat("Trade_OpenShort retcode=%u", retcode));
      return false;
     }
   return true;
  }

//+------------------------------------------------------------------+
//| Trade_CloseOwn -- closes `ticket` ONLY if Ownership_IsOwn(ctx,     |
//| ticket) is true; refuses (returns false, no order sent) for any    |
//| ticket this context does not own. Returns true ONLY when the       |
//| server retcode confirms the close actually went through.           |
//+------------------------------------------------------------------+
bool Trade_CloseOwn(const SStrategyContext &ctx, const ulong ticket)
  {
   if(!Ownership_IsOwn(ctx, ticket))
      return false;

   CTrade trade;
   trade.SetExpertMagicNumber(ctx.magic);
   trade.PositionClose(ticket);
   const uint retcode = trade.ResultRetcode();
   if(!Trade_ResultIsSuccess(retcode))
     {
      Signal_Log(ctx, "trade_error", StringFormat("Trade_CloseOwn retcode=%u", retcode));
      return false;
     }
   return true;
  }

//+------------------------------------------------------------------+
//| Trade_CloseAllOwn -- closes every position this context owns,      |
//| the kernel's bulk-close entry point. Collect-then-close by         |
//| TICKET (never by index): first snapshots every own ticket into     |
//| a local array using the exact same read-only walk                  |
//| Ownership_CountOwn() uses (PositionOwnership.mqh:41-54 --          |
//| PositionsTotal()/PositionGetTicket(i), skip ticket==0, filter      |
//| Ownership_IsOwn), THEN makes one pass over that fixed snapshot     |
//| calling Trade_CloseOwn(ctx, ticket) per entry. Tickets are         |
//| stable identifiers; position INDICES are not -- closing by         |
//| index while iterating would shift every later index out from      |
//| under the loop, so the snapshot phase removes that hazard          |
//| structurally instead of managing it with reverse iteration or      |
//| a re-scan.                                                         |
//|                                                                    |
//| Continues past an individual failure (never stops the pass         |
//| early). A foreign position (different magic/symbol) is never in   |
//| the snapshot at all.                                                |
//|                                                                    |
//| RETURN VALUE -- what it answers and why: the return does NOT       |
//| count accepted/confirmed close ORDERS; it counts own POSITIONS     |
//| that actually disappeared across the call:                          |
//|                                                                    |
//|    closed = own_count (pre-call snapshot size) minus                |
//|             Ownership_CountOwn(ctx) (post-loop recount),            |
//|             clamped to >= 0.                                        |
//|                                                                    |
//| The question this return exists to answer is "am I flat?", never    |
//| "how many orders did the server accept?" -- and the caller's        |
//| documented reversal gate (`if(Trade_CloseAllOwn(ctx) == had) ...`)  |
//| only means what it says under the former reading. Counting          |
//| accepted orders instead would silently accept                       |
//| TRADE_RETCODE_DONE_PARTIAL (Trade_ResultIsSuccess treats a partial   |
//| fill as success) as a full close, letting the caller reverse into    |
//| a position that is still open -- an unintended hedge. Deriving the   |
//| count from a fresh Ownership_CountOwn() recount instead closes that  |
//| gap structurally. Three race outcomes, each landing on the safe      |
//| side:                                                                |
//|   - A close only partially fills -> that position still exists ->    |
//|     the recount is HIGHER than it would be for a full close ->       |
//|     `closed` is LOWER than own_count -> the caller's equality gate   |
//|     correctly REFUSES to reverse. This is the defect this           |
//|     derivation fixes.                                                |
//|   - Something external (SL/TP, another actor) closes an own          |
//|     position during this pass -> the recount is lower for a          |
//|     reason this call did not cause, so `closed` can include a        |
//|     position this call never itself closed -- but that position      |
//|     genuinely is gone, "flat" is genuinely true, and reversing is     |
//|     correct.                                                          |
//|   - A new own position opens concurrently -> the recount includes    |
//|     it, so `closed` comes out LOWER than it would without that       |
//|     open. In the common subcase -- every snapshotted close fully     |
//|     succeeds and exactly one concurrent open occurs -- this is       |
//|     `closed = own_count - 1`, which is >= 0 for any `own_count >=    |
//|     1`; the clamp does NOT fire here, and the equality gate refuses  |
//|     purely because `closed < had`. The clamp becomes the active      |
//|     mechanism only when the concurrent-open count exceeds what this  |
//|     pass itself removed -- e.g. `own_count == 0` with one concurrent |
//|     open, where the raw subtraction is `0 - 1 = -1` and the clamp    |
//|     maps it to 0. Either way the returned value never exceeds        |
//|     `own_count`, so the gate never accepts a reversal it should not. |
//|                                                                       |
//|   Composed case, disclosed rather than claimed away: if a same-      |
//|   magic/same-symbol position opens between the CALLER's own          |
//|   pre-call capture (`had = Ownership_CountOwn(ctx)`, taken BEFORE    |
//|   this function is even called) and this function's OWN snapshot     |
//|   phase (so `own_count == had + 1`), and exactly one close in the    |
//|   pass then partially fills and survives while every other close in  |
//|   the pass fully succeeds, then the post-pass recount is 1 and       |
//|   `closed = (had + 1) - 1 = had` -- the documented `== had` equality  |
//|   gate PASSES, and the caller opens an opposite position against      |
//|   exposure that is still open. This precondition is a second EA       |
//|   instance sharing this context's magic on this symbol -- the         |
//|   single-owner ownership model this whole kernel is built on          |
//|   assumes that never happens, but nothing at the broker enforces      |
//|   it. The trade was accepted anyway: the retired per-attempt          |
//|   derivation failed DETERMINISTICALLY on the far commoner single-     |
//|   partial-fill case above it (no concurrent opener required at all),  |
//|   which this derivation fixes unconditionally; this composed case     |
//|   additionally needs an own-magic opener outside this call's own      |
//|   control, and no derivation of a single integer return value from    |
//|   one `Trade_CloseAllOwn` call can distinguish "these positions        |
//|   existed all along" from "one appeared mid-call" without a           |
//|   separate, independently time-stamped signal this function does      |
//|   not have.                                                            |
//| A ticket that vanishes between snapshot and close (already closed    |
//| by something else in the meantime) is skipped by Trade_CloseOwn's    |
//| own Ownership_IsOwn re-check before any order is sent -- it still     |
//| contributes to the recount dropping, which is the correct outcome     |
//| under this derivation.                                                |
//|                                                                        |
//| Availability note: the post-pass recount reads the TERMINAL's         |
//| position table immediately after the close loop returns. If the       |
//| local book has not yet reflected a server-confirmed close by then,     |
//| the recount over-counts survivors, `closed` under-counts, and the      |
//| gate refuses a reversal the account genuinely earned -- fail-closed    |
//| direction, and it recovers on the next tick once the book catches      |
//| up. This is an availability degradation, not a danger.                 |
//+------------------------------------------------------------------+
int Trade_CloseAllOwn(const SStrategyContext &ctx)
  {
   ulong tickets[];
   int   own_count = 0;
   const int total = PositionsTotal();
   // ArrayResize() returns -1 on allocation failure and leaves the
   // array unsized; proceeding into the indexed write below would then
   // be an out-of-range access that halts the EA with positions still
   // open. Fail closed instead: report nothing closed rather than risk
   // that write.
   if(ArrayResize(tickets, total) < 0)
     {
      Signal_Log(ctx, "trade_error", "Trade_CloseAllOwn ArrayResize failed");
      return 0;
     }
   for(int i = 0; i < total; i++)
     {
      const ulong ticket = PositionGetTicket(i);
      if(ticket == 0)
         continue;
      if(!Ownership_IsOwn(ctx, ticket))
         continue;
      tickets[own_count] = ticket;
      own_count++;
     }

   for(int j = 0; j < own_count; j++)
     {
      Trade_CloseOwn(ctx, tickets[j]);
     }

   int closed = own_count - Ownership_CountOwn(ctx);
   if(closed < 0)
      closed = 0;
   return closed;
  }
