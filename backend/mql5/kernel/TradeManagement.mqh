//+------------------------------------------------------------------+
//|                                            TradeManagement.mqh   |
//|  RTB audited kernel -- change `rtb-flow-generation-front`, Slice |
//|  1. See StrategyContext.mqh's header for the "why outside         |
//|  src/rtb" placement rationale.                                    |
//|                                                                    |
//|  THE ONLY functions in the entire generated project that touch    |
//|  CTrade / place, modify, or close a position. Generated logic      |
//|  (Slice 2) never calls CTrade directly -- it calls these three     |
//|  wrappers, which unconditionally set the magic number from `ctx`   |
//|  (a generated project cannot open a position under any OTHER      |
//|  magic, even by mistake) and refuse to open a new position once    |
//|  Ownership_CountOwn() has already reached ctx.max_positions.        |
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
