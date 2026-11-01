//+------------------------------------------------------------------+
//|                                          PositionOwnership.mqh   |
//|  RTB audited kernel -- change `rtb-flow-generation-front`, Slice |
//|  1. See StrategyContext.mqh's header for the "why outside         |
//|  src/rtb" placement rationale.                                    |
//|                                                                    |
//|  Generated logic MUST count/inspect positions ONLY through the    |
//|  two functions below -- never by reading POSITION_MAGIC/           |
//|  POSITION_SYMBOL directly -- so "own position" has exactly ONE      |
//|  definition across the whole generated codebase.                   |
//|                                                                    |
//|  Versioned together with the rest of the kernel via                |
//|  StrategyContext.mqh's RTB_KERNEL_VERSION.                          |
//+------------------------------------------------------------------+
#include "StrategyContext.mqh"

//+------------------------------------------------------------------+
//| Ownership_IsOwn -- true iff the position identified by `ticket`   |
//| exists AND its POSITION_MAGIC == ctx.magic AND its                 |
//| POSITION_SYMBOL == ctx.symbol. A ticket that fails to select        |
//| (already closed, or never existed) returns false -- fail closed,  |
//| never assumed "own".                                               |
//+------------------------------------------------------------------+
bool Ownership_IsOwn(const SStrategyContext &ctx, const ulong ticket)
  {
   if(!PositionSelectByTicket(ticket))
      return false;
   if(PositionGetInteger(POSITION_MAGIC) != ctx.magic)
      return false;
   if(PositionGetString(POSITION_SYMBOL) != ctx.symbol)
      return false;
   return true;
  }

//+------------------------------------------------------------------+
//| Ownership_CountOwn -- the number of currently open positions       |
//| that are "own" per Ownership_IsOwn()'s definition above.            |
//| TradeManagement.mqh's Trade_OpenLong/Trade_OpenShort refuse to      |
//| open a new position once this reaches ctx.max_positions.           |
//+------------------------------------------------------------------+
int Ownership_CountOwn(const SStrategyContext &ctx)
  {
   int owned = 0;
   const int total = PositionsTotal();
   for(int i = 0; i < total; i++)
     {
      const ulong ticket = PositionGetTicket(i);
      if(ticket == 0)
         continue;
      if(Ownership_IsOwn(ctx, ticket))
         owned++;
     }
   return owned;
  }
