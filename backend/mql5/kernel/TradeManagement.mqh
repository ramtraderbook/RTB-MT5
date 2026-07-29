//+------------------------------------------------------------------+
//|                                            TradeManagement.mqh   |
//|  RTB audited kernel -- change `rtb-flow-generation-front`, Slice |
//|  1. See StrategyContext.mqh's header for the "why outside         |
//|  src/rtb" placement rationale.                                    |
//|                                                                    |
//|  THE ONLY functions in the entire generated project that touch    |
//|  CTrade / place, modify, or close a position. Generated logic      |
//|  (Slice 2) never calls CTrade directly -- it calls these four      |
//|  wrappers (Trade_OpenLong, Trade_OpenShort, Trade_CloseOwn,        |
//|  Trade_CloseAllOwn), which unconditionally set the magic number    |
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
