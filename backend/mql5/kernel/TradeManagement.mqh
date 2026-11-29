//+------------------------------------------------------------------+
//|                                            TradeManagement.mqh   |
//|  RTB audited kernel -- change `rtb-flow-generation-front`, Slice |
//|  1. See StrategyContext.mqh's header for the "why outside         |
//|  src/rtb" placement rationale.                                    |
//|                                                                    |
//|  THE ONLY functions in the entire generated project that touch    |
//|  CTrade / place, modify, or close a position. Generated logic      |
//|  (Slice 2) never calls CTrade directly -- it calls audited wrappers:|
//|  Trade_OpenLong, Trade_OpenShort, Trade_OpenLongPostFillBracket,    |
//|  Trade_OpenLongChecked, Trade_OpenShortChecked,                   |
//|  Trade_TightenOwnStop, Trade_TightenOwnStopByTicket,               |
//|  Trade_PlaceOwnStop, Trade_CancelOwnStop,     |
//|  Trade_OwnStopStatus, Trade_CloseOwn, Trade_CloseAllOwn.           |
//|  They unconditionally set the magic number                        |
//|  from `ctx` (a generated project cannot open a position under      |
//|  any OTHER magic, even by mistake) and refuse to open a new        |
//|  exposure once checked own positions plus resting orders reach     |
//|  ctx.max_positions, or activated journal authority is uncertain.                                                 |
//|                                                                    |
//|  Versioned together with the rest of the kernel via                |
//|  StrategyContext.mqh's RTB_KERNEL_VERSION.                          |
//+------------------------------------------------------------------+
#include <Trade\Trade.mqh>
#include "StrategyContext.mqh"
#include "PositionOwnership.mqh"
#include "SignalLogger.mqh"
#include "RiskSizing.mqh"

// Public read-only API: Trade_ReadOwnBook(ctx, own_positions, own_pending).
// Consume outputs ONLY on true; zero on false is NOT proof of flatness.
// Two bounded, checked inventories must agree, including ticket/property identity.
// Cooperative observation, not an atomic broker transaction: transient changes
// wholly between observations cannot be excluded. No journal, files or cache.
bool Trade_ReadOwnBook(const SStrategyContext &ctx, int &own_positions, int &own_pending)
  {
   own_positions = 0;
   own_pending = 0;
   if(ctx.symbol == "" || ctx.magic <= 0) return false;
   ulong position_tickets[4096], order_tickets[4096];
   string position_facts[4096], order_facts[4096];
   int first_positions = -1, first_orders = -1;
   int counted_positions = 0, counted_orders = 0;
   for(int pass = 0; pass < 2; pass++)
     {
      ResetLastError();
      int positions = PositionsTotal();
      if(GetLastError() != 0 || positions < 0 || positions > 4096) return false;
      ResetLastError();
      int orders = OrdersTotal();
      if(GetLastError() != 0 || orders < 0 || orders > 4096) return false;
      if(pass == 1 && (positions != first_positions || orders != first_orders)) return false;
      first_positions = positions;
      first_orders = orders;
      counted_positions = 0;
      counted_orders = 0;
      for(int i = 0; i < positions; i++)
        {
         ResetLastError();
         ulong ticket = PositionGetTicket(i);
         if(ticket == 0 || GetLastError() != 0 || !PositionSelectByTicket(ticket)) return false;
         long identity, identifier, magic, type;
         string symbol;
         double volume;
         if(!PositionGetInteger(POSITION_TICKET, identity) || (ulong)identity != ticket
            || !PositionGetInteger(POSITION_IDENTIFIER, identifier) || identifier <= 0
            || !PositionGetInteger(POSITION_MAGIC, magic) || magic < 0
            || !PositionGetString(POSITION_SYMBOL, symbol) || symbol == ""
            || !PositionGetInteger(POSITION_TYPE, type)
            || (type != POSITION_TYPE_BUY && type != POSITION_TYPE_SELL)
            || !PositionGetDouble(POSITION_VOLUME, volume)
            || !MathIsValidNumber(volume) || volume <= 0.0) return false;
         string facts = StringFormat("%I64d|%I64d|%I64d|%.17g|", identifier, magic, type, volume) + symbol;
         if(pass == 0)
           {
            for(int j = 0; j < i; j++)
               if(position_tickets[j] == ticket) return false;
            position_tickets[i] = ticket;
            position_facts[i] = facts;
           }
         else if(position_tickets[i] != ticket || position_facts[i] != facts) return false;
         if(symbol == ctx.symbol && magic == ctx.magic) counted_positions++;
        }
      for(int i = 0; i < orders; i++)
        {
         ResetLastError();
         ulong ticket = OrderGetTicket(i);
         if(ticket == 0 || GetLastError() != 0 || !OrderSelect(ticket)) return false;
         long identity, magic, type, state, setup;
         string symbol;
         double volume;
         if(!OrderGetInteger(ORDER_TICKET, identity) || (ulong)identity != ticket
            || !OrderGetInteger(ORDER_TIME_SETUP_MSC, setup) || setup <= 0
            || !OrderGetInteger(ORDER_MAGIC, magic) || magic < 0
            || !OrderGetString(ORDER_SYMBOL, symbol) || symbol == ""
            || !OrderGetInteger(ORDER_TYPE, type)
            || !OrderGetInteger(ORDER_STATE, state)
            || (state != ORDER_STATE_PLACED && state != ORDER_STATE_PARTIAL)
            || !OrderGetDouble(ORDER_VOLUME_CURRENT, volume)
            || !MathIsValidNumber(volume) || volume <= 0.0) return false;
         if(type != ORDER_TYPE_BUY_LIMIT && type != ORDER_TYPE_SELL_LIMIT
            && type != ORDER_TYPE_BUY_STOP && type != ORDER_TYPE_SELL_STOP
            && type != ORDER_TYPE_BUY_STOP_LIMIT && type != ORDER_TYPE_SELL_STOP_LIMIT) return false;
         string facts = StringFormat("%I64d|%I64d|%I64d|%I64d|%.17g|", setup, magic, type, state, volume) + symbol;
         if(pass == 0)
           {
            for(int j = 0; j < i; j++)
               if(order_tickets[j] == ticket) return false;
            order_tickets[i] = ticket;
            order_facts[i] = facts;
           }
         else if(order_tickets[i] != ticket || order_facts[i] != facts) return false;
         if(symbol == ctx.symbol && magic == ctx.magic) counted_orders++;
        }
      ResetLastError();
      if(positions != PositionsTotal() || GetLastError() != 0) return false;
      ResetLastError();
      if(orders != OrdersTotal() || GetLastError() != 0) return false;
     }
   own_positions = counted_positions;
   own_pending = counted_orders;
   return true;
  }

// Public read-only API: Trade_ReadOwnCloseBetween(ctx, from_time, to_time,
// has_close). Inclusive broker-time seconds; callers MUST check its boolean.
// No persistent cache: selection and position-entry lineage are rebuilt each call.
// INOUT is deliberately unsupported (netting attribution is ambiguous).
bool Trade_ReadOwnCloseBetween(const SStrategyContext &ctx,
                               const datetime from_time, const datetime to_time,
                               bool &has_close)
  {
   has_close = false;
   const datetime now = TimeCurrent();
   if(now <= 0 || from_time <= 0 || from_time > to_time || to_time > now
      || ctx.symbol == "" || ctx.magic <= 0) return false;
   if(!HistorySelect(from_time, to_time)) return false;
   ResetLastError();
   const int total = HistoryDealsTotal();
   if(GetLastError() != 0 || total < 0 || total > 4096) return false;
   ulong tickets[4096];
   ulong positions[4096];
   int count = 0;
   // Snapshot BEFORE HistorySelectByPosition replaces the selected range.
   for(int i = 0; i < total; i++)
     {
      ResetLastError();
      const ulong ticket = HistoryDealGetTicket(i);
      if(ticket == 0 || GetLastError() != 0) return false;
      long type, entry, stamp, position;
      string symbol;
      if(!HistoryDealGetInteger(ticket, DEAL_TYPE, type)) return false;
      if(type != DEAL_TYPE_BUY && type != DEAL_TYPE_SELL) continue;
      if(!HistoryDealGetString(ticket, DEAL_SYMBOL, symbol) || symbol == ""
         || !HistoryDealGetInteger(ticket, DEAL_TIME_MSC, stamp)
         || stamp <= 0 || stamp > (long)now * 1000 + 999
         || stamp / 1000 < (long)from_time || stamp / 1000 > (long)to_time
         || !HistoryDealGetInteger(ticket, DEAL_POSITION_ID, position)
         || position <= 0
         || !HistoryDealGetInteger(ticket, DEAL_ENTRY, entry)) return false;
      if(entry != DEAL_ENTRY_IN && entry != DEAL_ENTRY_OUT
         && entry != DEAL_ENTRY_OUT_BY && entry != DEAL_ENTRY_INOUT) return false;
      if(symbol != ctx.symbol || entry == DEAL_ENTRY_IN) continue;
      tickets[count] = ticket;
      positions[count] = position;
      count++;
     }
   bool found = false;
   int work = total;
   for(int c = 0; c < count; c++)
     {
      if(!HistorySelectByPosition(positions[c])) return false;
      ResetLastError();
      const int size = HistoryDealsTotal();
      if(GetLastError() != 0 || size <= 0 || size > 4096) return false;
      work += size;
      if(work > 16384) return false;
      bool own = false, foreign = false, seen = false;
      long first_entry = 0, close_stamp = 0;
      for(int j = 0; j < size; j++)
        {
         ResetLastError();
         const ulong ticket = HistoryDealGetTicket(j);
         if(ticket == 0 || GetLastError() != 0) return false;
         long type, entry, stamp, position, magic;
         string symbol;
         if(!HistoryDealGetInteger(ticket, DEAL_TYPE, type)) return false;
         if(type != DEAL_TYPE_BUY && type != DEAL_TYPE_SELL) continue;
         if(!HistoryDealGetInteger(ticket, DEAL_POSITION_ID, position)
            || position <= 0 || (ulong)position != positions[c]
            || !HistoryDealGetString(ticket, DEAL_SYMBOL, symbol)
            || symbol != ctx.symbol
            || !HistoryDealGetInteger(ticket, DEAL_TIME_MSC, stamp)
            || stamp <= 0 || stamp > (long)now * 1000 + 999
            || !HistoryDealGetInteger(ticket, DEAL_ENTRY, entry)
            || !HistoryDealGetInteger(ticket, DEAL_MAGIC, magic)) return false;
         if(entry == DEAL_ENTRY_INOUT) return false;
         if(entry != DEAL_ENTRY_IN && entry != DEAL_ENTRY_OUT
            && entry != DEAL_ENTRY_OUT_BY) return false;
         if(entry == DEAL_ENTRY_IN)
           {
            if(first_entry == 0 || stamp < first_entry) first_entry = stamp;
            if(magic == ctx.magic) own = true;
            else foreign = true;
           }
         if(ticket == tickets[c])
           {
            if(entry != DEAL_ENTRY_OUT && entry != DEAL_ENTRY_OUT_BY) return false;
            if(stamp / 1000 < (long)from_time || stamp / 1000 > (long)to_time)
               return false;
            seen = true;
            close_stamp = stamp;
           }
        }
      if(!seen || (!own && !foreign) || (own && foreign)
         || first_entry > close_stamp) return false;
      if(own) found = true;
     }
   has_close = found;
   return true;
  }
// End owned-close query

// Internal admission shared by every market/pending entry.
bool RtbPending_Admission(const SStrategyContext &ctx);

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
   if(!RtbPending_Admission(ctx))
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

// BEGIN CHECKED OWN IDENTITY
// Read-only ownership/identity observation, independent of SL/TP protection.
// A zero/missing stop cannot prevent an already authorized owned exit.
struct STradePositionIdentity
  {
   ulong ticket;
   long identifier;
   long side;
   double volume;
   double opened;
  };

// Failure clears output and grants no authority. Two fresh selections must agree;
// this is cooperative observation, not an atomic broker transaction.
bool Trade_ReadOwnIdentityByTicket(const SStrategyContext &ctx, const ulong ticket,
                                   STradePositionIdentity &value)
  {
   ZeroMemory(value);
   if(ticket == 0 || ctx.symbol == "" || ctx.magic <= 0)
      return false;
   STradePositionIdentity first;
   for(int pass = 0; pass < 2; pass++)
     {
      ResetLastError();
      if(!PositionSelectByTicket(ticket) || GetLastError() != 0)
         return false;
      long magic = 0, observed_ticket = 0;
      string symbol = "";
      STradePositionIdentity observed;
      observed.ticket = ticket;
      if(!PositionGetInteger(POSITION_TICKET, observed_ticket)
         || (ulong)observed_ticket != ticket
         || !PositionGetInteger(POSITION_MAGIC, magic)
         || !PositionGetString(POSITION_SYMBOL, symbol)
         || magic != ctx.magic || symbol != ctx.symbol
         || !PositionGetInteger(POSITION_IDENTIFIER, observed.identifier)
         || !PositionGetInteger(POSITION_TYPE, observed.side)
         || !PositionGetDouble(POSITION_VOLUME, observed.volume)
         || !PositionGetDouble(POSITION_PRICE_OPEN, observed.opened)
         || GetLastError() != 0 || observed.identifier <= 0
         || (observed.side != POSITION_TYPE_BUY && observed.side != POSITION_TYPE_SELL)
         || !MathIsValidNumber(observed.volume) || observed.volume <= 0.0
         || !MathIsValidNumber(observed.opened) || observed.opened <= 0.0)
         return false;
      if(pass == 0)
         first = observed;
      else if(first.ticket != observed.ticket || first.identifier != observed.identifier
              || first.side != observed.side || first.volume != observed.volume
              || first.opened != observed.opened)
         return false;
     }
   value = first;
   return true;
  }

// The owned index is transient: retain the returned ticket, not the index.
bool Trade_ReadOwnIdentityAt(const SStrategyContext &ctx, const int owned_index,
                             STradePositionIdentity &value)
  {
   ZeroMemory(value);
   if(owned_index < 0 || ctx.symbol == "" || ctx.magic <= 0)
      return false;
   ResetLastError();
   const int total = PositionsTotal();
   if(GetLastError() != 0 || total < 0 || total > 4096)
      return false;
   int found = 0;
   for(int i = 0; i < total; i++)
     {
      ResetLastError();
      const ulong ticket = PositionGetTicket(i);
      long magic = 0;
      string symbol = "";
      if(ticket == 0 || GetLastError() != 0
         || !PositionGetInteger(POSITION_MAGIC, magic)
         || !PositionGetString(POSITION_SYMBOL, symbol) || GetLastError() != 0)
         return false;
      if(magic != ctx.magic || symbol != ctx.symbol)
         continue;
      if(found++ != owned_index)
         continue;
      if(!Trade_ReadOwnIdentityByTicket(ctx, ticket, value))
         return false;
      ResetLastError();
      if(PositionsTotal() != total || GetLastError() != 0)
        {
         ZeroMemory(value);
         return false;
        }
      return true;
     }
   return false;
  }
// END CHECKED OWN IDENTITY

// Checked snapshots keep a ticket's ownership AND stable position identity
// bound across dispatch/readback. Volume/open price also reject netting changes.
struct STradeStopSnapshot
  {
   ulong ticket;
   long identifier;
   long side;
   double sl;
   double tp;
   double volume;
   double opened;
  };

// Read-only public snapshots. An index is transient, never a stable identity:
// retain the returned ticket and reauthenticate it for every later operation.
// Failure confers no authority to consume the output snapshot.
bool Trade_ReadOwnStopByTicket(const SStrategyContext &ctx, const ulong ticket,
                               STradeStopSnapshot &value)
  {
   long magic = 0;
   string symbol = "";
   if(ticket == 0 || !PositionSelectByTicket(ticket)
      || !PositionGetInteger(POSITION_MAGIC, magic)
      || !PositionGetString(POSITION_SYMBOL, symbol)
      || magic != ctx.magic || symbol != ctx.symbol || !Ownership_IsOwn(ctx, ticket))
      return false;
   STradeStopSnapshot observed;
   observed.ticket = ticket;
   if(!PositionGetInteger(POSITION_IDENTIFIER, observed.identifier)
      || !PositionGetInteger(POSITION_TYPE, observed.side)
      || !PositionGetDouble(POSITION_SL, observed.sl)
      || !PositionGetDouble(POSITION_TP, observed.tp)
      || !PositionGetDouble(POSITION_VOLUME, observed.volume)
      || !PositionGetDouble(POSITION_PRICE_OPEN, observed.opened)
      || observed.identifier <= 0
      || (observed.side != POSITION_TYPE_BUY && observed.side != POSITION_TYPE_SELL)
      || !MathIsValidNumber(observed.sl) || observed.sl <= 0.0
      || !MathIsValidNumber(observed.tp) || observed.tp < 0.0
      || !MathIsValidNumber(observed.volume) || observed.volume <= 0.0
      || !MathIsValidNumber(observed.opened) || observed.opened <= 0.0)
      return false;
   value = observed;
   return true;
  }

bool Trade_ReadOwnStopAt(const SStrategyContext &ctx, const int owned_index,
                         STradeStopSnapshot &value)
  {
   if(owned_index < 0)
      return false;
   int found = 0;
   const int total = PositionsTotal();
   for(int i = 0; i < total; i++)
     {
      const ulong ticket = PositionGetTicket(i);
      long magic = 0;
      string symbol = "";
      if(ticket == 0 || !PositionSelectByTicket(ticket)
         || !PositionGetInteger(POSITION_MAGIC, magic)
         || !PositionGetString(POSITION_SYMBOL, symbol))
         return false;
      if(magic != ctx.magic || symbol != ctx.symbol)
         continue;
      if(found++ == owned_index)
         return Trade_ReadOwnStopByTicket(ctx, ticket, value);
     }
   return false;
  }

bool Trade_ReadSingleOwnStop(const SStrategyContext &ctx, STradeStopSnapshot &value)
  {
   int found = 0;
   const int total = PositionsTotal();
   for(int i = 0; i < total; i++)
     {
      const ulong ticket = PositionGetTicket(i);
      long magic = 0;
      string symbol = "";
      // A failed enumeration/read is not proof of uniqueness.
      if(ticket == 0 || !PositionSelectByTicket(ticket)
         || !PositionGetInteger(POSITION_MAGIC, magic)
         || !PositionGetString(POSITION_SYMBOL, symbol))
         return false;
      if(magic != ctx.magic || symbol != ctx.symbol)
         continue;
      if(++found > 1 || !Ownership_IsOwn(ctx, ticket))
         return false;
      value.ticket = ticket;
      if(!PositionGetInteger(POSITION_IDENTIFIER, value.identifier)
         || !PositionGetInteger(POSITION_TYPE, value.side)
         || !PositionGetDouble(POSITION_SL, value.sl)
         || !PositionGetDouble(POSITION_TP, value.tp)
         || !PositionGetDouble(POSITION_VOLUME, value.volume)
         || !PositionGetDouble(POSITION_PRICE_OPEN, value.opened)
         || value.identifier <= 0
         || (value.side != POSITION_TYPE_BUY && value.side != POSITION_TYPE_SELL)
         || !MathIsValidNumber(value.sl) || value.sl <= 0.0
         || !MathIsValidNumber(value.tp) || value.tp < 0.0
         || !MathIsValidNumber(value.volume) || value.volume <= 0.0
         || !MathIsValidNumber(value.opened) || value.opened <= 0.0)
         return false;
     }
   return found == 1;
  }

bool Trade_StopSnapshotMatches(const STradeStopSnapshot &expected,
                               const STradeStopSnapshot &observed)
  {
   // Exact snapshot equality before dispatch: never overlook a newer SL/TP.
   return expected.ticket == observed.ticket
       && expected.identifier == observed.identifier && expected.side == observed.side
       && expected.volume == observed.volume && expected.opened == observed.opened
       && expected.sl == observed.sl && expected.tp == observed.tp;
  }

bool Trade_StopOnTickGrid(const double price, const double tick_size)
  {
   if(!MathIsValidNumber(price) || price <= 0.0
      || !MathIsValidNumber(tick_size) || tick_size <= 0.0
      || !MathIsValidNumber(price / tick_size))
      return false;
   // Representation noise only; never snap an off-grid caller price.
   return MathAbs(price - MathRound(price / tick_size) * tick_size) <= tick_size * 1e-7;
  }

bool Trade_StopPricesValid(const SStrategyContext &ctx, const STradeStopSnapshot &original,
                           const double new_sl, const double tick_size)
  {
   MqlTick quote;
   double point = 0.0;
   long stops = 0, freeze = 0;
   if(!Trade_StopOnTickGrid(new_sl, tick_size)
      || !Trade_StopOnTickGrid(original.sl, tick_size)
      || (original.tp != 0.0 && !Trade_StopOnTickGrid(original.tp, tick_size))
      || !SymbolInfoDouble(ctx.symbol, SYMBOL_POINT, point)
      || !MathIsValidNumber(point) || point <= 0.0
      || !SymbolInfoInteger(ctx.symbol, SYMBOL_TRADE_STOPS_LEVEL, stops)
      || !SymbolInfoInteger(ctx.symbol, SYMBOL_TRADE_FREEZE_LEVEL, freeze)
      || stops < 0 || freeze < 0 || !SymbolInfoTick(ctx.symbol, quote)
      || !MathIsValidNumber(quote.bid) || !MathIsValidNumber(quote.ask)
      || quote.bid <= 0.0 || quote.ask < quote.bid)
      return false;
   const bool is_long = original.side == POSITION_TYPE_BUY;
   if((is_long && new_sl <= original.sl) || (!is_long && new_sl >= original.sl))
      return false;
   const double market = is_long ? quote.bid : quote.ask;
   const double direction = is_long ? 1.0 : -1.0;
   const double sl_distance = direction * (market - new_sl);
   const double old_distance = direction * (market - original.sl);
   const double tp_distance = direction * (original.tp - market);
   const double stop_distance = stops * point;
   const double freeze_distance = freeze * point;
   // Freeze boundary is strictly excluded; stops boundary is inclusive.
   // Retained TP and existing SL must not prevent this modification either.
   return MathIsValidNumber(stop_distance) && MathIsValidNumber(freeze_distance)
       && MathIsValidNumber(sl_distance) && MathIsValidNumber(old_distance)
       && MathIsValidNumber(tp_distance)
       && sl_distance > 0.0 && sl_distance >= stop_distance
       && sl_distance > freeze_distance && old_distance > freeze_distance
       && (original.tp == 0.0
           || (tp_distance >= stop_distance && tp_distance > freeze_distance));
  }

// Unique-owned-position tightening ONLY, not bulk modification or initial SL
// installation. Zero/multiple own positions, absent SL, equal/looser/off-grid
// prices, failed reads and broker stop/freeze incompatibility refuse before send.
// Strategy BE/trailing thresholds are caller-owned. TP is passed unchanged.
// true means synchronous local success + DONE/NO_CHANGES + authenticated live
// readback. Every other post-send outcome latches the existing entry block;
// false never claims protection. No retry or forced close; close wrappers remain
// usable while blocked. Terminal readback is evidence, not broker atomicity:
// another same-magic actor or moving quotes can still race this operation.
bool Trade_TightenOwnStop(const SStrategyContext &ctx, const double new_sl)
  {
   if(g_trade_blocked)
      return false;
   STradeStopSnapshot original, before, after;
   double tick_size = 0.0;
   if(!Trade_ReadSingleOwnStop(ctx, original)
      || !SymbolInfoDouble(ctx.symbol, SYMBOL_TRADE_TICK_SIZE, tick_size)
      || !Trade_StopPricesValid(ctx, original, new_sl, tick_size)
      || !Trade_ReadSingleOwnStop(ctx, before)
      || !Trade_StopSnapshotMatches(original, before))
      return false;

   const ulong ticket = original.ticket;
   CTrade trade;
   trade.SetExpertMagicNumber(ctx.magic);
   trade.SetAsyncMode(false);
   const bool submitted = trade.PositionModify(ticket, new_sl, original.tp);
   const uint retcode = trade.ResultRetcode();
   STradeStopSnapshot expected = original;
   expected.sl = new_sl;
   // Allow tick-relative binary noise ONLY on returned bracket prices, after
   // validating finiteness in the checked reader. Identity/exposure stay exact.
   const bool readback = Trade_ReadSingleOwnStop(ctx, after);
   const bool bracket_matches = readback
       && ((original.side == POSITION_TYPE_BUY && after.sl > original.sl)
           || (original.side == POSITION_TYPE_SELL && after.sl < original.sl))
       && MathAbs(after.sl - new_sl) <= tick_size * 1e-7
       && (original.tp == 0.0 ? after.tp == 0.0
           : MathAbs(after.tp - original.tp) <= tick_size * 1e-7);
   if(bracket_matches)
     {
      after.sl = new_sl;
      after.tp = original.tp;
     }
   if(submitted && Trade_ModifyRetcodeCompleted(retcode) && bracket_matches
      && Trade_StopSnapshotMatches(expected, after))
     {
      Signal_Log(ctx, "trade_stop_tightened",
                 StringFormat("ticket=%I64u;identifier=%I64d;sl=%.10f;tp=%.10f;retcode=%u",
                              ticket, original.identifier, new_sl, original.tp, retcode));
      return true;
     }
   Trade_Block(ctx, StringFormat("reason=stop_modify_unconfirmed;ticket=%I64u;retcode=%u",
                                 ticket, retcode));
   return false;
  }

//+------------------------------------------------------------------+
// Ticket-scoped counterpart: never selects the other owned position, never
// installs an initial SL, and retains TP. The legacy helper above deliberately
// keeps its global unique-position checks before AND after dispatch.
// No retry: any unconfirmed dispatch latches the same entry uncertainty block.
bool Trade_TightenOwnStopByTicket(const SStrategyContext &ctx, const ulong ticket,
                                 const double new_sl)
  {
   if(g_trade_blocked)
      return false;
   STradeStopSnapshot original, before, after;
   double tick_size = 0.0;
   if(!Trade_ReadOwnStopByTicket(ctx, ticket, original)
      || !SymbolInfoDouble(ctx.symbol, SYMBOL_TRADE_TICK_SIZE, tick_size)
      || !Trade_StopPricesValid(ctx, original, new_sl, tick_size)
      || !Trade_ReadOwnStopByTicket(ctx, ticket, before)
      || !Trade_StopSnapshotMatches(original, before))
      return false;

   CTrade trade;
   trade.SetExpertMagicNumber(ctx.magic);
   trade.SetAsyncMode(false);
   const bool submitted = trade.PositionModify(ticket, new_sl, original.tp);
   const uint retcode = trade.ResultRetcode();
   STradeStopSnapshot expected = original;
   expected.sl = new_sl;
   // Same bracket tolerance as the legacy helper; identity/exposure stay exact.
   const bool readback = Trade_ReadOwnStopByTicket(ctx, ticket, after);
   const bool bracket_matches = readback
       && ((original.side == POSITION_TYPE_BUY && after.sl > original.sl)
           || (original.side == POSITION_TYPE_SELL && after.sl < original.sl))
       && MathAbs(after.sl - new_sl) <= tick_size * 1e-7
       && (original.tp == 0.0 ? after.tp == 0.0
           : MathAbs(after.tp - original.tp) <= tick_size * 1e-7);
   if(bracket_matches)
     {
      after.sl = new_sl;
      after.tp = original.tp;
     }
   if(submitted && Trade_ModifyRetcodeCompleted(retcode) && bracket_matches
      && Trade_StopSnapshotMatches(expected, after))
     {
      Signal_Log(ctx, "trade_stop_tightened",
                 StringFormat("ticket=%I64u;identifier=%I64d;sl=%.10f;tp=%.10f;retcode=%u",
                              ticket, original.identifier, new_sl, original.tp, retcode));
      return true;
     }
   Trade_Block(ctx, StringFormat("reason=stop_modify_unconfirmed;ticket=%I64u;retcode=%u",
                                 ticket, retcode));
   return false;
  }

//+------------------------------------------------------------------+
// BEGIN CHECKED MARKET ENTRY
// Optional single-position API. Each call returns its own outcome, not a stale
// global result. Never cast this enum to bool: compare a named member directly.
// A currently symbol-flat book (all magic numbers) is required before dispatch.
// Legacy bool entry/close/tightening APIs below are deliberately unchanged.
enum ENUM_TRADE_MARKET_RESULT
  {
   TRADE_MARKET_REFUSED_INPUT,
   TRADE_MARKET_REFUSED_BLOCKED,
   TRADE_MARKET_FILLED,
   TRADE_MARKET_REJECTED_NO_MONEY,
   TRADE_MARKET_UNCERTAIN
  };

// Kernel-only namespace. Checked observations are cooperative, not atomic
// against other actors changing the broker book wholly between observations.
bool RtbMarket_SymbolFlat(const SStrategyContext &ctx)
  {
   ResetLastError();
   const int positions = PositionsTotal();
   if(GetLastError() != 0 || positions < 0 || positions > 4096) return false;
   ResetLastError();
   const int orders = OrdersTotal();
   if(GetLastError() != 0 || orders < 0 || orders > 4096) return false;
   for(int i = 0; i < positions; i++)
     {
      string symbol;
      ResetLastError();
      const ulong ticket = PositionGetTicket(i);
      if(ticket == 0 || GetLastError() != 0 || !PositionGetString(POSITION_SYMBOL, symbol)
         || GetLastError() != 0 || symbol == "" || symbol == ctx.symbol) return false;
     }
   for(int i = 0; i < orders; i++)
     {
      string symbol;
      ResetLastError();
      const ulong ticket = OrderGetTicket(i);
      if(ticket == 0 || GetLastError() != 0 || !OrderGetString(ORDER_SYMBOL, symbol)
         || GetLastError() != 0 || symbol == "" || symbol == ctx.symbol) return false;
     }
   ResetLastError();
   if(positions != PositionsTotal() || GetLastError() != 0) return false;
   ResetLastError();
   return orders == OrdersTotal() && GetLastError() == 0;
  }

bool RtbMarket_FillConfirmed(const SStrategyContext &ctx, CTrade &trade,
                             const bool buy, const double lot, const double sl,
                             const double tp, const double tick_size,
                             const datetime dispatched_at)
  {
   const ulong deal = trade.ResultDeal(), order = trade.ResultOrder();
   const double volume = trade.ResultVolume(), price = trade.ResultPrice();
   if(deal == 0 || order == 0 || !MathIsValidNumber(volume) || volume <= 0.0
      || !MathIsValidNumber(price) || price <= 0.0
      || MathAbs(volume - lot) > 1e-10) return false;
   STradeStopSnapshot position, after;
   if(!Trade_ReadOwnStopAt(ctx, 0, position)
      || position.side != (buy ? POSITION_TYPE_BUY : POSITION_TYPE_SELL)
      || MathAbs(position.volume - lot) > 1e-10
      || MathAbs(position.opened - price) > tick_size * 1e-7
      || MathAbs(position.sl - sl) > tick_size * 1e-7
      || MathAbs(position.tp - tp) > tick_size * 1e-7
      || !HistoryDealSelect(deal)) return false;
   long magic, side, entry, identifier, deal_order, stamp;
   string symbol;
   double executed, filled_at;
   if(!HistoryDealGetInteger(deal, DEAL_MAGIC, magic) || magic != ctx.magic
      || !HistoryDealGetString(deal, DEAL_SYMBOL, symbol) || symbol != ctx.symbol
      || !HistoryDealGetInteger(deal, DEAL_TYPE, side)
      || side != (buy ? DEAL_TYPE_BUY : DEAL_TYPE_SELL)
      || !HistoryDealGetInteger(deal, DEAL_ENTRY, entry) || entry != DEAL_ENTRY_IN
      || !HistoryDealGetInteger(deal, DEAL_POSITION_ID, identifier)
      || identifier != position.identifier
      || !HistoryDealGetInteger(deal, DEAL_ORDER, deal_order) || (ulong)deal_order != order
      || !HistoryDealGetInteger(deal, DEAL_TIME_MSC, stamp)
      || stamp < (long)dispatched_at * 1000 || stamp > (long)TimeCurrent() * 1000 + 999
      || !HistoryDealGetDouble(deal, DEAL_VOLUME, executed)
      || !MathIsValidNumber(executed) || executed <= 0.0 || MathAbs(executed - lot) > 1e-10
      || !HistoryDealGetDouble(deal, DEAL_PRICE, filled_at)
      || !MathIsValidNumber(filled_at) || filled_at <= 0.0 || MathAbs(filled_at - price) > tick_size * 1e-7
      || !Trade_ReadOwnStopByTicket(ctx, position.ticket, after)
      || !Trade_StopSnapshotMatches(position, after)) return false;
   return true;
  }

ENUM_TRADE_MARKET_RESULT RtbMarket_Enter(const SStrategyContext &ctx,
                                        const bool buy, const double lot,
                                        const double sl, const double tp)
  {
   if(g_trade_blocked) return TRADE_MARKET_REFUSED_BLOCKED;
   double tick_size = 0.0;
   const datetime dispatched_at = TimeCurrent();
   if(ctx.symbol == "" || ctx.magic <= 0 || ctx.max_positions != 1
      || !MathIsValidNumber(lot) || lot <= 0.0
      || !MathIsValidNumber(sl) || sl <= 0.0
      || !MathIsValidNumber(tp) || tp < 0.0 || dispatched_at <= 0
      || !SymbolInfoDouble(ctx.symbol, SYMBOL_TRADE_TICK_SIZE, tick_size)
      || !MathIsValidNumber(tick_size) || tick_size <= 0.0)
      return TRADE_MARKET_REFUSED_INPUT;
   int positions = 0, pending = 0;
   if(!Trade_ReadOwnBook(ctx, positions, pending) || positions != 0 || pending != 0
      || !RtbMarket_SymbolFlat(ctx) || !RtbPending_Admission(ctx))
      return g_trade_blocked ? TRADE_MARKET_REFUSED_BLOCKED : TRADE_MARKET_REFUSED_INPUT;

   CTrade trade;
   trade.SetExpertMagicNumber(ctx.magic);
   trade.SetAsyncMode(false);
   // Exactly one call, unchanged SL/TP/volume and the SDK's legacy filling mode.
   const bool submitted = buy ? trade.Buy(lot, ctx.symbol, 0.0, sl, tp)
                              : trade.Sell(lot, ctx.symbol, 0.0, sl, tp);
   const uint retcode = trade.ResultRetcode();
   const bool book_known = Trade_ReadOwnBook(ctx, positions, pending);
   if(retcode == TRADE_RETCODE_NO_MONEY && trade.ResultDeal() == 0
      && trade.ResultOrder() == 0 && MathIsValidNumber(trade.ResultVolume())
      && trade.ResultVolume() == 0.0 && book_known && positions == 0 && pending == 0
      && RtbMarket_SymbolFlat(ctx))
     {
      Signal_Log(ctx, "trade_market_rejected",
                 StringFormat("operation=%s;retcode=%u", buy ? "buy" : "sell", retcode));
      return TRADE_MARKET_REJECTED_NO_MONEY;
     }
   if(submitted && retcode == TRADE_RETCODE_DONE && book_known
      && positions == 1 && pending == 0
      && RtbMarket_FillConfirmed(ctx, trade, buy, lot, sl, tp, tick_size, dispatched_at)
      && Trade_ReadOwnBook(ctx, positions, pending) && positions == 1 && pending == 0)
     {
      Signal_Log(ctx, "trade_market_filled",
                 StringFormat("operation=%s;retcode=%u", buy ? "buy" : "sell", retcode));
      return TRADE_MARKET_FILLED;
     }
   // TIMEOUT/ERROR/PLACED/partial/absent/contradictory facts never grant another
   // entry. No retry, corrective close, stop change or clearing of an old latch.
   Trade_Block(ctx, StringFormat("reason=market_entry_unconfirmed;operation=%s;retcode=%u",
                                 buy ? "buy" : "sell", retcode));
   return TRADE_MARKET_UNCERTAIN;
  }

// Consume directly in OnTick. A confirmed refusal is NOT a fill; unknown
// execution blocks new entries, but existing checked close APIs remain available.
ENUM_TRADE_MARKET_RESULT Trade_OpenLongChecked(const SStrategyContext &ctx,
                                              const double lot, const double sl,
                                              const double tp)
  {
   return RtbMarket_Enter(ctx, true, lot, sl, tp);
  }
ENUM_TRADE_MARKET_RESULT Trade_OpenShortChecked(const SStrategyContext &ctx,
                                               const double lot, const double sl,
                                               const double tp)
  {
   return RtbMarket_Enter(ctx, false, lot, sl, tp);
  }
// END CHECKED MARKET ENTRY

//+------------------------------------------------------------------+
//| Trade_OpenLong -- opens a long position of `lot` volume with the  |
//| given `sl`/`tp` (0.0 disables either), magic forced from `ctx`.   |
//| Refuses (returns false, no order sent) if `lot <= 0` or if         |
//| shared checked exposure/journal admission refuses. Returns true ONLY |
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
   if(!RtbPending_Admission(ctx))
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
   if(!RtbPending_Admission(ctx))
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

// K2b1 journal with K2b2 checked dispatch integration. All RtbPending_ names
// remain kernel-only; public pending wrappers and status are defined below.
// One exclusive binary handle, one frozen scope, bounded replay once. FILE_WRITE
// may create an empty file in a race: a missing/empty genesis never grants rights.
// Flush + checked readback is buffer-level evidence, NOT hardware durability.
struct RtbPending_Row
  {
   string id;
   string spec;
   string state;
   string ticket;
   ulong setup;
   // LIMIT deadline is separate from the immutable initial GTC request.
   ulong deadline;
   int active_slot;
  };
struct RtbPending_Request
  {
   bool buy;
   bool limit;
   double entry;
   double sl;
   double tp;
   double volume;
   ulong expiry;
   double cash_risk;
  };
const int RtbPending_MAX_INTENTS = 65536;
const int RtbPending_MAX_BYTES = 134217728;
const int RtbPending_MAX_RECORD = 2048;
RtbPending_Row RtbPending_rows[65536];
// Bounded hash index and live working set avoid quadratic historical scans.
int RtbPending_hash[131072]; // zero is empty; store row index + 1
int RtbPending_active[65536];
int RtbPending_active_count = 0;
int RtbPending_unsettled = 0;
int RtbPending_count = 0;
int RtbPending_handle = INVALID_HANDLE;
int RtbPending_sequence = 0;
ulong RtbPending_offset = 0;
bool RtbPending_started = false;
bool RtbPending_bad = false;
string RtbPending_context = "";
string RtbPending_scope = "";

bool RtbPending_Fail()
  {
   // Never clear this latch or retry a failed append in this runtime. A complete
   // valid settlement may already exist despite failed flush/seek/readback ACK.
   // Restart replays those bytes, not this runtime latch; only an unsettled
   // reservation or explicit UNCERTAIN remains a recovery barrier. Torn/corrupt
   // records refuse recovery, never imply no dispatch. Audited wrappers must
   // verify broker facts BEFORE settlement; an old intent never places again.
   RtbPending_bad = true;
   return false;
  }
string RtbPending_Decimal(const ulong value)
  {
   return StringFormat("%I64u", value);
  }
bool RtbPending_Ulong(const string text, ulong &value)
  {
   value = 0;
   int n = StringLen(text);
   if(n == 0 || n > 20 || (n > 1 && StringGetCharacter(text, 0) == '0'))
      return false;
   for(int i = 0; i < n; i++)
     {
      ushort c = StringGetCharacter(text, i);
      if(c < '0' || c > '9') return false;
      ulong digit = (ulong)(c - '0');
      if(value > 1844674407370955161 ||
         (value == 1844674407370955161 && digit > 5)) return false;
      value = value * 10 + digit;
     }
   return true;
  }
bool RtbPending_Hex(const string text, const int maximum)
  {
   int n = StringLen(text);
   if(n == 0 || n > maximum || n % 2 != 0) return false;
   for(int i = 0; i < n; i++)
     {
      ushort c = StringGetCharacter(text, i);
      if(!((c >= '0' && c <= '9') || (c >= 'a' && c <= 'f'))) return false;
     }
   return true;
  }
string RtbPending_Encode(const string text)
  {
   uchar bytes[];
   int n = StringToCharArray(text, bytes, 0, WHOLE_ARRAY, CP_UTF8);
   string encoded = "";
   for(int i = 0; i < n - 1; i++) encoded += StringFormat("%02x", (uint)bytes[i]);
   return encoded;
  }
string RtbPending_Root(string root)
  {
   StringReplace(root, "/", "\\");
   StringToLower(root);
   while(StringLen(root) > 0 && StringSubstr(root, StringLen(root)-1) == "\\")
      root = StringSubstr(root, 0, StringLen(root)-1);
   return root;
  }
string RtbPending_Context(const SStrategyContext &ctx)
  {
   long account = AccountInfoInteger(ACCOUNT_LOGIN);
   string server = AccountInfoString(ACCOUNT_SERVER);
   if(account <= 0 || server == "" || ctx.symbol == "" || ctx.magic <= 0) return "";
   // Encode EACH variable component before joining, then encode the context as
   // a single hex field. Embedded delimiters/Unicode cannot alias another scope.
   return RtbPending_Encode(RtbPending_Encode(IntegerToString(account)) + "," +
          RtbPending_Encode(server) + "," + RtbPending_Encode(ctx.symbol) + "," +
          RtbPending_Encode(IntegerToString(ctx.magic)));
  }
string RtbPending_Checksum(const string body)
  {
   uint hash = 2166136261;
   for(int i = 0; i < StringLen(body); i++)
      hash = (hash ^ (uint)StringGetCharacter(body, i)) * 16777619;
   return RtbPending_Decimal((ulong)hash);
  }
string RtbPending_Float(const double value)
  {
   return StringFormat("%.17g", value);
  }
bool RtbPending_TesterLimitAllowed()
  {
   return MQLInfoInteger(MQL_TESTER) && InpRTBRequireLimitCompletion;
  }
bool RtbPending_DecodeKind(const string tag, bool &buy, bool &limit)
  {
   // Existing BUY/SELL records retain their implicit STOP identity.
   buy = tag == "BUY" || tag == "BUY_LIMIT";
   limit = tag == "BUY_LIMIT" || tag == "SELL_LIMIT";
   return buy || limit || tag == "SELL";
  }
bool RtbPending_SpecValid(const string spec)
  {
   string parts[];
   bool buy, limit;
   if(StringSplit(spec, ',', parts) != 7 || !RtbPending_DecodeKind(parts[0], buy, limit) ||
      (limit && !RtbPending_TesterLimitAllowed())) return false;
   for(int i = 1; i < 7; i++)
     {
      if(i == 5)
        {
         ulong expiry;
         // LIMIT request specs are immutable and start GTC. A later arming
         // record, not a spec rewrite, will carry the effective deadline.
         if(!RtbPending_Ulong(parts[i], expiry) || (limit && expiry != 0)) return false;
         continue;
        }
      double value = StringToDouble(parts[i]);
      // Only canonical zero TP disables protection; entry/SL, volume and risk
      // remain strictly positive. Canonical formatting also refuses signed zero.
      if(!MathIsValidNumber(value) || value < 0.0 || (value == 0.0 && i != 3) ||
         (value == 0.0 && parts[i] != "0") || RtbPending_Float(value) != parts[i])
         return false;
     }
   return true;
  }
string RtbPending_Spec(const RtbPending_Request &request)
  {
   string kind = request.buy ? (request.limit ? "BUY_LIMIT" : "BUY")
                             : (request.limit ? "SELL_LIMIT" : "SELL");
   return kind + "," + RtbPending_Float(request.entry) + "," + RtbPending_Float(request.sl) + "," + RtbPending_Float(request.tp) + "," +
          RtbPending_Float(request.volume) + "," + RtbPending_Decimal(request.expiry) + "," +
          RtbPending_Float(request.cash_risk);
  }
int RtbPending_Slot(const string id)
  {
   uint hash = 2166136261;
   for(int i = 0; i < StringLen(id); i++)
      hash = (hash ^ (uint)StringGetCharacter(id, i)) * 16777619;
   int slot = (int)(hash % 131072);
   for(int i = 0; i < 131072; i++)
     {
      int value = RtbPending_hash[slot];
      if(value == 0 || RtbPending_rows[value-1].id == id) return slot;
      slot = (slot + 1) % 131072;
     }
   return -1;
  }
int RtbPending_Find(const string id)
  {
   int slot = RtbPending_Slot(id);
   return slot < 0 ? -1 : RtbPending_hash[slot] - 1;
  }
bool RtbPending_ClearToEnter()
  {
   if(RtbPending_bad) return false;
   return RtbPending_unsettled == 0;
  }
bool RtbPending_Apply(const string kind, const string id, const string spec,
                      const string ticket, const bool commit)
  {
   ulong number;
   if(!RtbPending_Ulong(ticket, number)) return false;
   if(kind == "CTX")
     {
      if(RtbPending_context != "" || RtbPending_count != 0 || spec != "-" || ticket != "0" ||
         !RtbPending_Hex(id, 1024)) return false;
      if(commit) RtbPending_context = id;
      return true;
     }
   string ordinary_spec = spec;
   ulong setup = 0;
   ulong deadline = 0;
   if(kind == "BIND" || kind == "ARM_RESERVE" || kind == "ARM_ACK")
     {
      int split = -1;
      for(int i = 0; i < StringLen(spec); i++)
         if(StringGetCharacter(spec, i) == ',') split = i;
      ulong suffix;
      if(split < 0 || !RtbPending_Ulong(StringSubstr(spec, split+1), suffix) || suffix == 0)
         return false;
      if(kind == "BIND") setup = suffix;
      else deadline = suffix;
      ordinary_spec = StringSubstr(spec, 0, split);
     }
   if(RtbPending_context == "" || !RtbPending_Hex(id, 128) || !RtbPending_SpecValid(ordinary_spec))
      return false;
   // Replay must enforce the same printable-ASCII intent domain as Reserve,
   // not merely accept arbitrary bytes which happen to have a valid checksum.
   for(int i = 0; i < StringLen(id); i += 2)
     {
      int byte = 0;
      for(int j = 0; j < 2; j++)
        {
         ushort c = StringGetCharacter(id, i+j);
         byte = byte * 16 + (c <= '9' ? c-'0' : c-'a'+10);
        }
      if(byte < 33 || byte > 126) return false;
     }
   int index = RtbPending_Find(id);
   if(kind == "RESERVE")
     {
      if(index >= 0 || RtbPending_count >= RtbPending_MAX_INTENTS || ticket != "0" || !RtbPending_ClearToEnter())
         return false;
      if(commit)
        {
         index = RtbPending_count++;
         RtbPending_rows[index].id = id;
         RtbPending_rows[index].spec = spec;
         RtbPending_rows[index].state = kind;
         RtbPending_rows[index].ticket = ticket;
         RtbPending_rows[index].setup = 0;
         RtbPending_rows[index].deadline = 0;
         RtbPending_rows[index].active_slot = -1;
         int slot = RtbPending_Slot(id);
         if(slot < 0) return false;
         RtbPending_hash[slot] = index + 1;
         RtbPending_unsettled++;
        }
      return true;
     }
   if(index < 0 || RtbPending_rows[index].spec != ordinary_spec) return false;
   // Additive identity record: old LIVE without BIND parses but grants no proof.
   if(kind == "BIND")
     {
      if(RtbPending_rows[index].state != "RESERVE" || RtbPending_rows[index].setup != 0
         || number == 0) return false;
      if(commit)
        {
         RtbPending_rows[index].setup = setup;
         RtbPending_rows[index].ticket = ticket;
        }
      return true;
     }
   string prior = RtbPending_rows[index].state;
   if(kind == "ARM_RESERVE" || kind == "ARM_ACK")
     {
      string parts[];
      bool buy, limit;
      if(StringSplit(ordinary_spec, ',', parts) != 7 ||
         !RtbPending_DecodeKind(parts[0], buy, limit) || !limit || deadline == 0 ||
         RtbPending_rows[index].setup == 0 || deadline <= RtbPending_rows[index].setup / 1000 ||
         deadline > 32535215999 || ticket != RtbPending_rows[index].ticket)
         return false;
      if(kind == "ARM_RESERVE")
        {
         if(prior != "LIVE" || RtbPending_rows[index].deadline != 0) return false;
         if(commit)
           {
            RtbPending_rows[index].deadline = deadline;
            RtbPending_rows[index].state = "ARM_RESERVE";
            RtbPending_unsettled++;
           }
        }
      else
        {
         if(prior != "ARM_RESERVE" || RtbPending_rows[index].deadline != deadline) return false;
         if(commit)
           {
            RtbPending_rows[index].state = "LIVE";
            RtbPending_unsettled--;
           }
        }
      return true;
     }
   bool allowed = false;
   if(prior == "RESERVE")
      allowed = (kind == "LIVE" && number > 0 &&
                 (RtbPending_rows[index].setup == 0 || ticket == RtbPending_rows[index].ticket)) ||
                ((kind == "REJECTED" || kind == "UNCERTAIN") && ticket == "0");
   if(prior == "LIVE")
      allowed = ticket == RtbPending_rows[index].ticket &&
                (kind == "CANCEL_RESERVE" || kind == "FILLED" || kind == "CANCELED" ||
                 kind == "EXPIRED" || kind == "UNCERTAIN");
   if(prior == "CANCEL_RESERVE")
      allowed = ticket == RtbPending_rows[index].ticket &&
                (kind == "CANCELED" || kind == "FILLED" || kind == "EXPIRED" || kind == "UNCERTAIN");
   if(prior == "ARM_RESERVE")
      allowed = ticket == RtbPending_rows[index].ticket && kind == "UNCERTAIN";
   if(!allowed) return false;
   if(commit)
     {
      bool old_unsettled = prior == "RESERVE" || prior == "CANCEL_RESERVE" || prior == "ARM_RESERVE" || prior == "UNCERTAIN";
      bool new_unsettled = kind == "CANCEL_RESERVE" || kind == "UNCERTAIN";
      RtbPending_unsettled += (new_unsettled ? 1 : 0) - (old_unsettled ? 1 : 0);
      if(prior == "RESERVE" && kind == "LIVE")
        {
         RtbPending_rows[index].active_slot = RtbPending_active_count;
         RtbPending_active[RtbPending_active_count++] = index;
        }
      if(kind == "FILLED" || kind == "CANCELED" || kind == "EXPIRED")
        {
         int slot = RtbPending_rows[index].active_slot;
         if(slot >= 0)
           {
            int moved = RtbPending_active[--RtbPending_active_count];
            RtbPending_active[slot] = moved;
            RtbPending_rows[moved].active_slot = slot;
            RtbPending_rows[index].active_slot = -1;
           }
        }
      RtbPending_rows[index].state = kind;
      RtbPending_rows[index].ticket = ticket;
     }
   return true;
  }
bool RtbPending_Size()
  {
   if(RtbPending_bad || RtbPending_handle == INVALID_HANDLE) return false;
   ResetLastError();
   ulong size = FileSize(RtbPending_handle);
   if(GetLastError() != 0 || size != RtbPending_offset || size > RtbPending_MAX_BYTES) return RtbPending_Fail();
   ResetLastError();
   ulong offset = FileTell(RtbPending_handle);
   if(GetLastError() != 0 || offset != RtbPending_offset) return RtbPending_Fail();
   return true;
  }
bool RtbPending_Read(const int count, string &text)
  {
   uchar bytes[];
   ResetLastError();
   uint got = FileReadArray(RtbPending_handle, bytes, 0, count);
   if(GetLastError() != 0 || got != (uint)count) return false;
   for(int i = 0; i < count; i++)
      if(bytes[i] < 32 || bytes[i] > 126)
         if(bytes[i] != 13 && bytes[i] != 10) return false;
   text = CharArrayToString(bytes, 0, count, CP_UTF8);
   return true;
  }
bool RtbPending_Append(const string kind, const string id, const string spec, const string ticket)
  {
   if(!RtbPending_Size() || !RtbPending_Apply(kind, id, spec, ticket, false)) return RtbPending_Fail();
   string body = IntegerToString(RtbPending_sequence + 1) + "|" + kind + "|" + id + "|" + spec + "|" + ticket;
   string line = body + "|" + RtbPending_Checksum(body) + "\r\n";
   int length = StringLen(line);
   if(length > RtbPending_MAX_RECORD || RtbPending_offset + (ulong)length > RtbPending_MAX_BYTES) return RtbPending_Fail();
   uchar bytes[];
   if(StringToCharArray(line, bytes, 0, WHOLE_ARRAY, CP_UTF8) != length + 1) return RtbPending_Fail();
   ResetLastError();
   uint written = FileWriteArray(RtbPending_handle, bytes, 0, length);
   if(GetLastError() != 0 || written != (uint)length) return RtbPending_Fail();
   ResetLastError();
   FileFlush(RtbPending_handle); // void: inspect LastError, do not test a return value
   if(GetLastError() != 0) return RtbPending_Fail();
   ResetLastError();
   if(!FileSeek(RtbPending_handle, (long)RtbPending_offset, SEEK_SET) || GetLastError() != 0)
      return RtbPending_Fail();
   string observed;
   if(!RtbPending_Read(length, observed) || observed != line) return RtbPending_Fail();
   RtbPending_offset += (ulong)length;
   if(!RtbPending_Size() || !RtbPending_Apply(kind, id, spec, ticket, true)) return RtbPending_Fail();
   RtbPending_sequence++;
   return true;
  }
bool RtbPending_Open(const SStrategyContext &ctx)
  {
   string context = RtbPending_Context(ctx);
   string scope = InpRTBPendingNamespace + "|" + InpRTBPendingProfileSha256 + "|" +
                  RtbPending_Root(InpRTBPendingCommonRoot);
   if(RtbPending_started)
     {
      if(context == "" || context != RtbPending_context || scope != RtbPending_scope)
         return RtbPending_Fail();
      return RtbPending_Size();
     }
   RtbPending_started = true;
   RtbPending_scope = scope;
   string root = InpRTBPendingCommonRoot;
   StringTrimLeft(root);
   StringTrimRight(root);
   if(context == "" || !RtbPending_Hex(context, 1024) || root == "" ||
      StringLen(InpRTBPendingNamespace) != 64 || !RtbPending_Hex(InpRTBPendingNamespace, 64) ||
      StringLen(InpRTBPendingProfileSha256) != 64 || !RtbPending_Hex(InpRTBPendingProfileSha256, 64) ||
      RtbPending_Root(InpRTBPendingCommonRoot) !=
      RtbPending_Root(TerminalInfoString(TERMINAL_COMMONDATA_PATH))) return RtbPending_Fail();
   ResetLastError();
   RtbPending_handle = FileOpen("RTBPending/v1/" + InpRTBPendingNamespace + "/journal",
                                FILE_READ | FILE_WRITE | FILE_BIN | FILE_COMMON);
   if(RtbPending_handle == INVALID_HANDLE || GetLastError() != 0) return RtbPending_Fail();
   ResetLastError();
   ulong size = FileSize(RtbPending_handle);
   if(GetLastError() != 0 || size == 0 || size > RtbPending_MAX_BYTES) return RtbPending_Fail();
   string wire;
   if(!RtbPending_Read((int)size, wire)) return RtbPending_Fail();
   string genesis = "RTB_PENDING_V1|" + InpRTBPendingNamespace + "|" + InpRTBPendingProfileSha256 + "\r\n";
   if(StringSubstr(wire, 0, StringLen(genesis)) != genesis) return RtbPending_Fail();
   int cursor = StringLen(genesis);
   while(cursor < StringLen(wire))
     {
      int end = StringFind(wire, "\r\n", cursor);
      if(end < cursor || end - cursor + 2 > RtbPending_MAX_RECORD) return RtbPending_Fail();
      string line = StringSubstr(wire, cursor, end - cursor);
      string fields[];
      if(StringSplit(line, '|', fields) != 6 ||
         fields[0] != IntegerToString(RtbPending_sequence + 1)) return RtbPending_Fail();
      string body = fields[0] + "|" + fields[1] + "|" + fields[2] + "|" + fields[3] + "|" + fields[4];
      if(fields[5] != RtbPending_Checksum(body) ||
         !RtbPending_Apply(fields[1], fields[2], fields[3], fields[4], true)) return RtbPending_Fail();
      RtbPending_sequence++;
      cursor = end + 2;
     }
   RtbPending_offset = size;
   if(!RtbPending_Size()) return false;
   if(RtbPending_context == "") return RtbPending_Append("CTX", context, "-", "0");
   if(RtbPending_context != context) return RtbPending_Fail();
   return true;
  }
// This wire is matched against the exact final journal by the Python report
// boundary. A digest binds bytes; it is not a signature or lifecycle proof.
bool RtbPending_CompletionWire(const uchar &journal[], const string scope,
                               const string profile, string &wire)
  {
   wire = "";
   if(ArraySize(journal) == 0 || ArraySize(journal) > RtbPending_MAX_BYTES ||
      StringLen(scope) != 64 || !RtbPending_Hex(scope, 64) ||
      StringLen(profile) != 64 || !RtbPending_Hex(profile, 64)) return false;
   uchar key[], digest[];
   if(CryptEncode(CRYPT_HASH_SHA256, journal, key, digest) != 32 ||
      ArraySize(digest) != 32) return false;
   string hex = "";
   for(int i = 0; i < 32; i++) hex += StringFormat("%02x", (uint)digest[i]);
   wire = "RTB_LIMIT_COMPLETE_V1|" + scope + "|" + profile + "|" + hex + "\r\n";
   return true;
  }

// Internal, not an order-status query. The final lifecycle hook must positively
// authenticate the intended states before calling this once; do not emit a
// seal from a user callback or before final reconciliation.
bool RtbPending_WriteLimitCompletion(const SStrategyContext &ctx)
  {
   if(!MQLInfoInteger(MQL_TESTER) || !InpRTBRequireLimitCompletion) return false;
   if(!RtbPending_started || g_trade_blocked || RtbPending_active_count != 0 ||
      RtbPending_unsettled != 0 || !RtbPending_Open(ctx)) return false;

   const int length = (int)RtbPending_offset; // Size() in Open checked the bound.
   uchar journal[];
   ResetLastError();
   if(!FileSeek(RtbPending_handle, 0, SEEK_SET) || GetLastError() != 0 ||
      FileReadArray(RtbPending_handle, journal, 0, length) != (uint)length ||
      GetLastError() != 0 || ArraySize(journal) != length || !RtbPending_Size())
      return RtbPending_Fail();

   string wire;
   if(!RtbPending_CompletionWire(journal, InpRTBPendingNamespace,
                                InpRTBPendingProfileSha256, wire)) return RtbPending_Fail();
   const int size = StringLen(wire);
   uchar bytes[];
   if(StringToCharArray(wire, bytes, 0, WHOLE_ARRAY, CP_UTF8) != size + 1)
      return RtbPending_Fail();

   const string path = "RTBPending/v1/" + InpRTBPendingNamespace + "/limit-completion";
   const string staged = path + ".stage";
   if(FileIsExist(path, FILE_COMMON) || FileIsExist(staged, FILE_COMMON)) return RtbPending_Fail();
   ResetLastError();
   const int seal = FileOpen(staged, FILE_READ | FILE_WRITE | FILE_BIN | FILE_COMMON);
   if(seal == INVALID_HANDLE) return RtbPending_Fail();
   bool written = GetLastError() == 0 && FileSize(seal) == 0 && GetLastError() == 0
               && FileWriteArray(seal, bytes, 0, size) == (uint)size && GetLastError() == 0;
   if(written)
     {
      FileFlush(seal);
      written = GetLastError() == 0 && FileSize(seal) == (ulong)size && GetLastError() == 0
             && FileSeek(seal, 0, SEEK_SET) && GetLastError() == 0;
     }
   uchar observed[];
   if(written)
      written = FileReadArray(seal, observed, 0, size) == (uint)size && GetLastError() == 0
             && CharArrayToString(observed, 0, size, CP_UTF8) == wire;
   ResetLastError();
   FileClose(seal);
   if(!written || GetLastError() != 0 || !RtbPending_Size()) return RtbPending_Fail();
   // The read-back staging file has no authority. Publish as the final action,
   // with native no-replace semantics; never clean up or retry failed bytes.
   if(!FileMove(staged, FILE_COMMON, path, FILE_COMMON)) return RtbPending_Fail();
   return true;
  }

bool RtbPending_Gate(const SStrategyContext &ctx)
  {
   return RtbPending_Open(ctx) && RtbPending_ClearToEnter();
  }
bool RtbPending_Id(const string intent, string &id)
  {
   if(StringLen(intent) == 0 || StringLen(intent) > 64) return false;
   for(int i = 0; i < StringLen(intent); i++)
      if(StringGetCharacter(intent, i) < 33 || StringGetCharacter(intent, i) > 126) return false;
   id = RtbPending_Encode(intent);
   return true;
  }
bool RtbPending_ReadCandidate(const SStrategyContext &ctx, const string intent, RtbPending_Row &row)
  {
   string id;
   if(!RtbPending_Open(ctx) || !RtbPending_Id(intent, id)) return false;
   int index = RtbPending_Find(id);
   if(index < 0) return false; // absence is never permission to replay an existing intent
   row = RtbPending_rows[index];
   return true;
  }
bool RtbPending_Reserve(const SStrategyContext &ctx, const string intent, const RtbPending_Request &request)
  {
   string id;
   if(!RtbPending_Gate(ctx) || !RtbPending_Id(intent, id)) return false;
   return RtbPending_Append("RESERVE", id, RtbPending_Spec(request), "0");
  }
bool RtbPending_Settle(const SStrategyContext &ctx, const string intent, const RtbPending_Request &request,
                       const string state, const ulong ticket)
  {
   // Audited wrapper supplies positively verified broker facts. This is
   // not ticket discovery/adoption and never itself touches an order. In
   // particular CANCEL_RESERVE must commit before that wrapper dispatches cancel.
   string id;
   if(!RtbPending_Open(ctx) || !RtbPending_Id(intent, id) || state == "RESERVE" || state == "CTX")
      return false;
   return RtbPending_Append(state, id, RtbPending_Spec(request), RtbPending_Decimal(ticket));
  }

// Status is a checked lifecycle operation, NOT SELECT-only: positively verified
// live/history/deal facts may append terminal settlement. No raw ticket escapes.
enum ENUM_TRADE_PENDING_STATUS
  {
   TRADE_PENDING_UNKNOWN,
   TRADE_PENDING_NEVER_RESERVED,
   TRADE_PENDING_LIVE,
   TRADE_PENDING_FILLED,
   TRADE_PENDING_CANCELED,
   TRADE_PENDING_EXPIRED,
   TRADE_PENDING_REJECTED
  };

bool RtbPending_DecodeSpec(const string spec, RtbPending_Request &value)
  {
   if(!RtbPending_SpecValid(spec)) return false;
   string fields[];
   if(StringSplit(spec, ',', fields) != 7) return false;
   if(!RtbPending_DecodeKind(fields[0], value.buy, value.limit)) return false;
   value.entry = StringToDouble(fields[1]);
   value.sl = StringToDouble(fields[2]);
   value.tp = StringToDouble(fields[3]);
   value.volume = StringToDouble(fields[4]);
   value.cash_risk = StringToDouble(fields[6]);
   return RtbPending_Ulong(fields[5], value.expiry);
  }

// Checked getters have no zero/default fallback. History selection is by saved
// exact ticket; setup milliseconds bind that ticket to its original incarnation.
bool RtbPending_Integer(const ulong ticket, const bool history,
                         const ENUM_ORDER_PROPERTY_INTEGER field, long &value)
  {
   return history ? HistoryOrderGetInteger(ticket, field, value) : OrderGetInteger(field, value);
  }
// OBSERVER BEGIN
bool g_pending_double_read_ok = false;
string g_pending_double_observed = "unavailable";
// OBSERVER END
bool RtbPending_Double(const ulong ticket, const bool history,
                        const ENUM_ORDER_PROPERTY_DOUBLE field, double &value)
  {
   bool ok = history ? HistoryOrderGetDouble(ticket, field, value) : OrderGetDouble(field, value);
// OBSERVER BEGIN
   g_pending_double_read_ok = ok;
   g_pending_double_observed = "unavailable";
   if(ok) g_pending_double_observed = StringFormat("%.17g", value);
// OBSERVER END
   return ok && MathIsValidNumber(value);
  }
bool RtbPending_String(const ulong ticket, const bool history,
                        const ENUM_ORDER_PROPERTY_STRING field, string &value)
  {
   return history ? HistoryOrderGetString(ticket, field, value) : OrderGetString(field, value);
  }

// OBSERVER BEGIN
// Failure-only, capped per instance; counts are not occurrence totals.
int g_observation_count = 0;
bool RtbPending_Failed(const bool failed, const SStrategyContext &ctx,
                       const ulong ticket, const bool history, const string predicate,
                       const string observed = "unavailable", const string expected = "true")
  {
   if(failed && ctx.diagnostic && g_observation_count < 128)
     {
      g_observation_count++;
      string actual = observed, target = expected, cause = "comparison_or_selection";
      if(StringFind(predicate, "checked_getter:") == 0)
        {
         // Read only AFTER the checked getter argument has finished evaluating.
         actual = g_pending_double_observed;
         target = "successful getter and finite number";
         cause = g_pending_double_read_ok ? "nonfinite" : "getter_failure";
        }
      else if(StringFind(predicate, "getter:") == 0)
         cause = "getter_failure";
      Signal_Log(ctx, "pending_predicate", StringFormat("ticket=%I64u;history=%d;predicate=%s;observed=%s;expected=%s;cause=%s",
                 ticket, history ? 1 : 0, predicate, actual, target, cause));
     }
   return failed;
  }
// OBSERVER END
// TICK METADATA OBSERVER BEGIN
bool g_pending_tick_metadata_seen = false;
// TICK METADATA OBSERVER END
// PRICE IDENTITY BEGIN
// Return a certified positive integer cell, or zero (unsupported/off-grid).
// Binary64 division error is <= u/(1-u)*abs(q), u=DBL_EPSILON/2.
// After the early residual test, q and n satisfy Sterbenz: q-n is exact.
// 2*DBL_EPSILON*max(q,n) exceeds that division error by nearly 4x;
// this slack also covers rounding the bound and residual+bound addition.
// Charge all uncertainty to the existing 1e-7 grid tolerance, not slippage.
double RtbPending_PriceCell(const double price, const double tick)
  {
   if(!MathIsValidNumber(price) || price < DBL_MIN
      || !MathIsValidNumber(tick) || tick < DBL_MIN) return 0.0;
   double q = price / tick;
   if(!MathIsValidNumber(q) || q < 0.5 || q >= 9007199254740992.0) return 0.0;
   double n = MathRound(q);
   if(n < 1.0 || n >= 9007199254740992.0) return 0.0;
   double d = MathAbs(q - n);
   if(d > 1e-7) return 0.0;
   double budget = 2.0 * DBL_EPSILON * MathMax(MathAbs(q), MathAbs(n));
   if(budget >= 1e-7 || d + budget >= 1e-7) return 0.0;
   return n;
  }

// VOLUME IDENTITY BEGIN
// Broker volumes round-trip through fixed-point units, so the same lot can differ
// by one binary ULP. 1e-8 is far below any volume step and never merges lots.
bool RtbPending_SameVolume(const double observed, const double requested)
  {
   return MathIsValidNumber(observed) && MathIsValidNumber(requested)
          && MathAbs(observed - requested) <= 1e-8;
  }
// VOLUME IDENTITY END

bool RtbPending_SamePrice(const double observed, const double requested, const double tick)
  {
   double cell = RtbPending_PriceCell(requested, tick);
   return cell > 0.0 && RtbPending_PriceCell(observed, tick) == cell;
  }
// PRICE IDENTITY END
bool RtbPending_Order(const SStrategyContext &ctx, const RtbPending_Request &request,
                       const ulong ticket, const ulong saved_setup, const bool history,
                       ulong &setup, long &state, double &remaining,
                       const bool limit_proof = false)
  {
   // STOP callers cannot authenticate LIMITs. Explicit LIMIT live proof may
   // use initial GTC or an already journal-bound specified deadline.
   if(request.limit && (!limit_proof || !RtbPending_TesterLimitAllowed() || request.expiry > 32535215999)) return false;
   if(RtbPending_Failed((ticket == 0), ctx, ticket, history, "ticket_zero", StringFormat("%I64u", ticket), "nonzero" /*OBS*/) || RtbPending_Failed(((history ? !HistoryOrderSelect(ticket) : !OrderSelect(ticket))), ctx, ticket, history, "order_select" /*OBS*/)) return false;
   long magic, type, time_type, expiry, filling, stamp, observed_ticket;
   double entry, sl, tp, initial, stoplimit;
   // Checked runtime metadata, never point/digits or a cached default.
   double tick = 0.0;
   if(!SymbolInfoDouble(ctx.symbol, SYMBOL_TRADE_TICK_SIZE, tick)
      || !MathIsValidNumber(tick) || tick < DBL_MIN)
     {
      RtbPending_Failed(true, ctx, ticket, history, "trade_tick_metadata");
      return false;
     }
   // TICK METADATA OBSERVER BEGIN
   if(ctx.diagnostic && !g_pending_tick_metadata_seen)
     {
      g_pending_tick_metadata_seen = true;
      Signal_Log(ctx, "pending_tick_metadata", StringFormat("first_only=1;symbol=%s;trade_tick_size=%.17g;ticket=%I64u;history=%d",
                 ctx.symbol, tick, ticket, history ? 1 : 0));
     }
   // TICK METADATA OBSERVER END
   string symbol;
   long expected_type = request.limit ? (request.buy ? ORDER_TYPE_BUY_LIMIT : ORDER_TYPE_SELL_LIMIT)
                                      : (request.buy ? ORDER_TYPE_BUY_STOP : ORDER_TYPE_SELL_STOP);
   long expected_time = request.limit && request.expiry == 0 ? ORDER_TIME_GTC : ORDER_TIME_SPECIFIED;
   if(RtbPending_Failed((!RtbPending_Integer(ticket, history, ORDER_TICKET, observed_ticket)), ctx, ticket, history, "getter:ORDER_TICKET" /*OBS*/)
      || RtbPending_Failed(((ulong)observed_ticket != ticket), ctx, ticket, history, "ORDER_TICKET", StringFormat("%I64u", (ulong)observed_ticket), StringFormat("%I64u", ticket) /*OBS*/)
      || RtbPending_Failed((!RtbPending_Integer(ticket, history, ORDER_MAGIC, magic)), ctx, ticket, history, "getter:ORDER_MAGIC" /*OBS*/) || RtbPending_Failed((magic != ctx.magic), ctx, ticket, history, "ORDER_MAGIC", StringFormat("%I64d", magic), StringFormat("%I64d", ctx.magic) /*OBS*/)
      || RtbPending_Failed((!RtbPending_String(ticket, history, ORDER_SYMBOL, symbol)), ctx, ticket, history, "getter:ORDER_SYMBOL" /*OBS*/) || RtbPending_Failed((symbol != ctx.symbol), ctx, ticket, history, "ORDER_SYMBOL", symbol, ctx.symbol /*OBS*/)
      || RtbPending_Failed((!RtbPending_Integer(ticket, history, ORDER_TYPE, type)), ctx, ticket, history, "getter:ORDER_TYPE" /*OBS*/)
      || RtbPending_Failed((type != expected_type), ctx, ticket, history, "ORDER_TYPE", StringFormat("%I64d", type), StringFormat("%I64d", expected_type) /*OBS*/)
      || RtbPending_Failed((!RtbPending_Integer(ticket, history, ORDER_TYPE_TIME, time_type)), ctx, ticket, history, "getter:ORDER_TYPE_TIME" /*OBS*/) || RtbPending_Failed((time_type != expected_time), ctx, ticket, history, "ORDER_TYPE_TIME", StringFormat("%I64d", time_type), StringFormat("%I64d", expected_time) /*OBS*/)
      || RtbPending_Failed((!RtbPending_Integer(ticket, history, ORDER_TIME_EXPIRATION, expiry)), ctx, ticket, history, "getter:ORDER_TIME_EXPIRATION" /*OBS*/) || RtbPending_Failed(((ulong)expiry != request.expiry), ctx, ticket, history, "ORDER_TIME_EXPIRATION", StringFormat("%I64u", (ulong)expiry), StringFormat("%I64u", request.expiry) /*OBS*/)
      || RtbPending_Failed((!RtbPending_Integer(ticket, history, ORDER_TYPE_FILLING, filling)), ctx, ticket, history, "getter:ORDER_TYPE_FILLING" /*OBS*/) || RtbPending_Failed((filling != ORDER_FILLING_RETURN), ctx, ticket, history, "ORDER_TYPE_FILLING", StringFormat("%I64d", filling), StringFormat("%d", ORDER_FILLING_RETURN) /*OBS*/)
      || RtbPending_Failed((!RtbPending_Integer(ticket, history, ORDER_TIME_SETUP_MSC, stamp)), ctx, ticket, history, "getter:ORDER_TIME_SETUP_MSC" /*OBS*/) || RtbPending_Failed((stamp <= 0), ctx, ticket, history, "setup_positive", StringFormat("%I64d", stamp), ">0" /*OBS*/)
      || RtbPending_Failed(((saved_setup > 0 && (ulong)stamp != saved_setup)), ctx, ticket, history, "setup_identity", StringFormat("%I64u", (ulong)stamp), StringFormat("%I64u", saved_setup) /*OBS*/)
      || RtbPending_Failed((!RtbPending_Integer(ticket, history, ORDER_STATE, state)), ctx, ticket, history, "getter:ORDER_STATE" /*OBS*/)
      || RtbPending_Failed((!RtbPending_Double(ticket, history, ORDER_PRICE_OPEN, entry)), ctx, ticket, history, "checked_getter:ORDER_PRICE_OPEN" /*OBS*/) || RtbPending_Failed((!RtbPending_SamePrice(entry, request.entry, tick)), ctx, ticket, history, "ORDER_PRICE_OPEN", StringFormat("price=%.17g,tick=%.17g", entry, tick), StringFormat("%.17g", request.entry) /*OBS*/)
      || RtbPending_Failed((!RtbPending_Double(ticket, history, ORDER_SL, sl)), ctx, ticket, history, "checked_getter:ORDER_SL" /*OBS*/) || RtbPending_Failed((!RtbPending_SamePrice(sl, request.sl, tick)), ctx, ticket, history, "ORDER_SL", StringFormat("price=%.17g,tick=%.17g", sl, tick), StringFormat("%.17g", request.sl) /*OBS*/)
      || RtbPending_Failed((!RtbPending_Double(ticket, history, ORDER_TP, tp)), ctx, ticket, history, "checked_getter:ORDER_TP" /*OBS*/) || RtbPending_Failed((request.tp == 0.0 ? tp != 0.0 : !RtbPending_SamePrice(tp, request.tp, tick)), ctx, ticket, history, "ORDER_TP", StringFormat("price=%.17g,tick=%.17g", tp, tick), StringFormat("%.17g", request.tp) /*OBS*/)
      || RtbPending_Failed((!RtbPending_Double(ticket, history, ORDER_PRICE_STOPLIMIT, stoplimit)), ctx, ticket, history, "checked_getter:ORDER_PRICE_STOPLIMIT" /*OBS*/) || RtbPending_Failed((stoplimit != 0.0), ctx, ticket, history, "ORDER_PRICE_STOPLIMIT", StringFormat("%.17g", stoplimit), "0" /*OBS*/)
      || RtbPending_Failed((!RtbPending_Double(ticket, history, ORDER_VOLUME_INITIAL, initial)), ctx, ticket, history, "checked_getter:ORDER_VOLUME_INITIAL" /*OBS*/) || RtbPending_Failed((!RtbPending_SameVolume(initial, request.volume)), ctx, ticket, history, "ORDER_VOLUME_INITIAL", StringFormat("%.17g", initial), StringFormat("%.17g", request.volume) /*OBS*/)
      || RtbPending_Failed((!RtbPending_Double(ticket, history, ORDER_VOLUME_CURRENT, remaining)), ctx, ticket, history, "checked_getter:ORDER_VOLUME_CURRENT" /*OBS*/)
      || RtbPending_Failed((remaining < 0.0), ctx, ticket, history, "remaining_negative", StringFormat("%.17g", remaining), ">=0" /*OBS*/) || RtbPending_Failed((remaining > initial), ctx, ticket, history, "remaining_above_initial", StringFormat("%.17g", remaining), StringFormat("<=%.17g", initial) /*OBS*/)) return false;
   if(history)
     {
      long done;
      datetime now = TimeCurrent();
      if(RtbPending_Failed((!RtbPending_Integer(ticket, true, ORDER_TIME_DONE_MSC, done)), ctx, ticket, true, "getter:ORDER_TIME_DONE_MSC" /*OBS*/)
         || RtbPending_Failed((done < stamp), ctx, ticket, true, "done_before_setup", StringFormat("%I64d", done), StringFormat(">=%I64d", stamp) /*OBS*/) || RtbPending_Failed((done <= 0), ctx, ticket, true, "done_positive", StringFormat("%I64d", done), ">0" /*OBS*/) || RtbPending_Failed((now <= 0), ctx, ticket, true, "done_clock", StringFormat("%I64d", (long)now), ">0" /*OBS*/) || RtbPending_Failed(((ulong)done / 1000 > (ulong)now), ctx, ticket, true, "done_future", StringFormat("%I64u", (ulong)done / 1000), StringFormat("<=%I64u", (ulong)now) /*OBS*/))
         return false;
     }
   setup = (ulong)stamp;
   return true;
  }

// A matching fill must lie inside one of the first four actual bars, not
// merely inside four elapsed periods. Reject missing/unsynchronized history.
bool RtbPending_LimitDealTime(const SStrategyContext &ctx, const ulong setup,
                              const ulong stamp, const ulong deadline)
  {
   if(ctx.symbol != _Symbol || ctx.tf != _Period || setup == 0 || stamp < setup ||
      (deadline != 0 && stamp >= deadline * 1000) ||
      !SeriesInfoInteger(ctx.symbol, ctx.tf, SERIES_SYNCHRONIZED)) return false;
   int seconds = PeriodSeconds(ctx.tf);
   if(seconds <= 0 || (ctx.tf != PERIOD_M1 && ctx.tf != PERIOD_M5 &&
      ctx.tf != PERIOD_M15 && ctx.tf != PERIOD_M30 && ctx.tf != PERIOD_H1 &&
      ctx.tf != PERIOD_H4)) return false;
   int first = iBarShift(ctx.symbol, ctx.tf, (datetime)(setup / 1000), false);
   int last = iBarShift(ctx.symbol, ctx.tf, (datetime)(stamp / 1000), false);
   if(first < 0 || last < 0 || first < last || first - last > 3) return false;
   datetime initial = iTime(ctx.symbol, ctx.tf, first), filled = iTime(ctx.symbol, ctx.tf, last);
   if(initial <= 0 || filled <= 0 || (ulong)initial > setup / 1000 ||
      setup / 1000 >= (ulong)initial + (ulong)seconds ||
      (ulong)filled > stamp / 1000 || stamp / 1000 >= (ulong)filled + (ulong)seconds)
      return false;
   datetime newer = filled;
   for(int i = last + 1; i <= first; i++)
     {
      datetime older = iTime(ctx.symbol, ctx.tf, i);
      if(older <= 0 || (ulong)older + (ulong)seconds > (ulong)newer) return false;
      newer = older;
     }
   return newer == initial && iTime(ctx.symbol, ctx.tf, last) == filled &&
          SeriesInfoInteger(ctx.symbol, ctx.tf, SERIES_SYNCHRONIZED);
  }

bool RtbPending_LimitTerminalStamp(const ulong stamp, const ulong terminal_msc)
  {
   return stamp > 0 && terminal_msc > 0 && stamp <= terminal_msc;
  }

// Full selected interval + checked enumeration, including foreign deals. Missing
// live data is never evidence of no execution. Every matching deal must carry
// exact order/symbol/magic/side and a finite positive volume; ambiguity refuses.
bool RtbPending_Deals(const SStrategyContext &ctx, const RtbPending_Request &request,
                       const ulong ticket, const ulong setup, double &executed,
                       const ulong terminal_msc = 0)
  {
   executed = 0.0;
   datetime now = TimeCurrent();
   if(RtbPending_Failed((now <= 0), ctx, ticket, true, "deals_clock", StringFormat("%I64d", (long)now), ">0" /*OBS*/) || RtbPending_Failed((setup == 0), ctx, ticket, true, "deals_setup_zero", StringFormat("%I64u", setup), "nonzero" /*OBS*/) || RtbPending_Failed((setup / 1000 > (ulong)now), ctx, ticket, true, "deals_setup_future", StringFormat("%I64u", setup / 1000), StringFormat("<=%I64u", (ulong)now) /*OBS*/)
      || RtbPending_Failed((!HistorySelect((datetime)(setup / 1000), now + 1)), ctx, ticket, true, "history_select" /*OBS*/)) return false;
   int total = HistoryDealsTotal();
   for(int i = 0; i < total; i++)
     {
      ulong deal = HistoryDealGetTicket(i);
      long order;
      if(RtbPending_Failed((deal == 0), ctx, ticket, true, "deal_ticket_zero", StringFormat("%I64u", deal), "nonzero" /*OBS*/) || RtbPending_Failed((!HistoryDealGetInteger(deal, DEAL_ORDER, order)), ctx, ticket, true, "getter:DEAL_ORDER" /*OBS*/)) return false;
      if((ulong)order != ticket) continue;
      long magic, type, stamp, entry;
      string symbol;
      double volume;
      if(RtbPending_Failed((!HistoryDealGetInteger(deal, DEAL_MAGIC, magic)), ctx, ticket, true, "getter:DEAL_MAGIC" /*OBS*/) || RtbPending_Failed((magic != ctx.magic), ctx, ticket, true, "DEAL_MAGIC", StringFormat("%I64d", magic), StringFormat("%I64d", ctx.magic) /*OBS*/)
         || RtbPending_Failed((!HistoryDealGetString(deal, DEAL_SYMBOL, symbol)), ctx, ticket, true, "getter:DEAL_SYMBOL" /*OBS*/) || RtbPending_Failed((symbol != ctx.symbol), ctx, ticket, true, "DEAL_SYMBOL", symbol, ctx.symbol /*OBS*/)
         || RtbPending_Failed((!HistoryDealGetInteger(deal, DEAL_TYPE, type)), ctx, ticket, true, "getter:DEAL_TYPE" /*OBS*/)
         || RtbPending_Failed((type != (request.buy ? DEAL_TYPE_BUY : DEAL_TYPE_SELL)), ctx, ticket, true, "DEAL_TYPE", StringFormat("%I64d", type), StringFormat("%d", request.buy ? DEAL_TYPE_BUY : DEAL_TYPE_SELL) /*OBS*/)
         || RtbPending_Failed((!HistoryDealGetInteger(deal, DEAL_TIME_MSC, stamp)), ctx, ticket, true, "getter:DEAL_TIME_MSC" /*OBS*/) || RtbPending_Failed((stamp < 0), ctx, ticket, true, "deal_time_negative", StringFormat("%I64d", stamp), ">=0" /*OBS*/) || RtbPending_Failed(((ulong)stamp < setup), ctx, ticket, true, "deal_before_setup", StringFormat("%I64u", (ulong)stamp), StringFormat(">=%I64u", setup) /*OBS*/)
         || RtbPending_Failed((!HistoryDealGetInteger(deal, DEAL_ENTRY, entry)), ctx, ticket, true, "getter:DEAL_ENTRY" /*OBS*/)
         || RtbPending_Failed(((entry != DEAL_ENTRY_IN && entry != DEAL_ENTRY_OUT && entry != DEAL_ENTRY_INOUT)), ctx, ticket, true, "DEAL_ENTRY", StringFormat("%I64d", entry), "IN|OUT|INOUT" /*OBS*/)
         || RtbPending_Failed((!HistoryDealGetDouble(deal, DEAL_VOLUME, volume)), ctx, ticket, true, "getter:DEAL_VOLUME" /*OBS*/)
         || RtbPending_Failed((!MathIsValidNumber(volume)), ctx, ticket, true, "deal_volume_nonfinite", StringFormat("%.17g", volume), "finite" /*OBS*/) || RtbPending_Failed((volume <= 0.0), ctx, ticket, true, "deal_volume_positive", StringFormat("%.17g", volume), ">0" /*OBS*/)) return false;
      if(request.limit && (RtbPending_Failed((!RtbPending_LimitTerminalStamp((ulong)stamp, terminal_msc)), ctx, ticket, true, "limit_terminal_stamp", StringFormat("%I64u", (ulong)stamp), StringFormat("<=%I64u", terminal_msc) /*OBS*/) ||
         RtbPending_Failed((!RtbPending_LimitDealTime(ctx, setup, (ulong)stamp, request.expiry)), ctx, ticket, true, "limit_deal_time", StringFormat("stamp=%I64u;setup=%I64u;sync=%I64d", (ulong)stamp, setup, SeriesInfoInteger(ctx.symbol, ctx.tf, SERIES_SYNCHRONIZED)), StringFormat("deadline=%I64u", request.expiry) /*OBS*/))) return false;
      executed += volume;
      if(RtbPending_Failed((!MathIsValidNumber(executed)), ctx, ticket, true, "executed_nonfinite", StringFormat("%.17g", executed), "finite" /*OBS*/) || RtbPending_Failed((executed > request.volume), ctx, ticket, true, "executed_above_request", StringFormat("%.17g", executed), StringFormat("<=%.17g", request.volume) /*OBS*/)) return false;
     }
// OBSERVER BEGIN
   int observed_total = HistoryDealsTotal();
// OBSERVER END
   return !RtbPending_Failed((!(total == observed_total)), ctx, ticket, true, "deals_total_changed", StringFormat("%d", observed_total), StringFormat("%d", total) /*OBS*/);
  }

// Placement proof only: no terminal settlement or late-fill inference.
bool RtbPending_LimitLive(const SStrategyContext &ctx, const RtbPending_Request &request,
                          const ulong ticket, const ulong expected_setup)
  {
   if(!request.limit || expected_setup == 0 || !RtbPending_TesterLimitAllowed()) return false;
   ulong setup;
   long state;
   double remaining, executed;
   if(!RtbPending_Order(ctx, request, ticket, expected_setup, false, setup, state, remaining, true)
      || state != ORDER_STATE_PLACED || !RtbPending_SameVolume(remaining, request.volume)
      || !RtbPending_Deals(ctx, request, ticket, setup, executed) || executed != 0.0)
      return false;
   return RtbPending_Order(ctx, request, ticket, expected_setup, false, setup, state, remaining, true)
          && state == ORDER_STATE_PLACED && RtbPending_SameVolume(remaining, request.volume);
  }

// Reauthenticate the exact terminal ticket and every matching fill before
// settlement. Cancellation or missing/partial/ambiguous evidence never settles.
ENUM_TRADE_PENDING_STATUS RtbPending_LimitHistory(const SStrategyContext &ctx,
                                                  const RtbPending_Row &row)
  {
   RtbPending_Request request;
   ulong ticket, setup;
   long state, done;
   double remaining, executed;
   if(row.setup == 0 || !RtbPending_Ulong(row.ticket, ticket) || ticket == 0 ||
      !RtbPending_DecodeSpec(row.spec, request) || !request.limit || OrderSelect(ticket))
      return TRADE_PENDING_UNKNOWN;
   request.expiry = row.deadline;
   if(RtbPending_Failed((!RtbPending_Order(ctx, request, ticket, row.setup, true, setup, state, remaining, true)), ctx, ticket, true, "limit_history_order" /*OBS*/) ||
      RtbPending_Failed((!RtbPending_Integer(ticket, true, ORDER_TIME_DONE_MSC, done) || done <= 0), ctx, ticket, true, "limit_history_done" /*OBS*/) ||
      RtbPending_Failed((!RtbPending_Deals(ctx, request, ticket, setup, executed, (ulong)done)), ctx, ticket, true, "limit_history_deals" /*OBS*/) ||
      RtbPending_Failed((OrderSelect(ticket)), ctx, ticket, true, "limit_history_live" /*OBS*/))
      return TRADE_PENDING_UNKNOWN;
   ulong setup_again;
   long state_again, done_again;
   double remaining_again;
   if(!RtbPending_Order(ctx, request, ticket, row.setup, true, setup_again, state_again, remaining_again, true) ||
      !RtbPending_Integer(ticket, true, ORDER_TIME_DONE_MSC, done_again) || done_again != done ||
      state_again != state || remaining_again != remaining || OrderSelect(ticket))
     {
      RtbPending_Failed(true, ctx, ticket, true, "limit_history_reread" /*OBS*/);
      return TRADE_PENDING_UNKNOWN;
     }
   if(state == ORDER_STATE_EXPIRED && row.deadline != 0 && (ulong)done >= row.deadline * 1000 &&
      executed == 0.0 && (remaining == 0.0 || RtbPending_SameVolume(remaining, request.volume)))
      return TRADE_PENDING_EXPIRED;
   if(state == ORDER_STATE_FILLED && remaining == 0.0 && RtbPending_SameVolume(executed, request.volume))
      return TRADE_PENDING_FILLED;
   // Server-side refusal at activation (e.g. tester "not enough money"): the
   // authenticated order left the book unexecuted. Every matching deal was
   // enumerated above and the full volume remains, so this is a proven no-fill.
   if(state == ORDER_STATE_CANCELED && executed == 0.0 && RtbPending_SameVolume(remaining, request.volume))
      return TRADE_PENDING_CANCELED;
   RtbPending_Failed(true, ctx, ticket, true, "limit_history_terminal_state", StringFormat("state=%I64d;remaining=%.17g;executed=%.17g;deadline=%I64u;done=%I64d", state, remaining, executed, row.deadline, done), "FILLED or EXPIRED" /*OBS*/);
   return TRADE_PENDING_UNKNOWN;
  }

ENUM_TRADE_PENDING_STATUS RtbPending_Observe(const SStrategyContext &ctx,
                                              const RtbPending_Row &row)
  {
   RtbPending_Request request;
   ulong ticket, setup;
   long state;
   double remaining, executed;
   if(RtbPending_Failed((row.setup == 0), ctx, 0, false, "row_setup_zero", StringFormat("%I64u", row.setup), "nonzero" /*OBS*/) || RtbPending_Failed((!RtbPending_Ulong(row.ticket, ticket)), ctx, 0, false, "row_ticket_invalid" /*OBS*/)
      || RtbPending_Failed((!RtbPending_DecodeSpec(row.spec, request)), ctx, ticket, false, "row_spec_invalid" /*OBS*/)) return TRADE_PENDING_UNKNOWN;
   if(OrderSelect(ticket))
     {
      if(!RtbPending_Order(ctx, request, ticket, row.setup, false, setup, state, remaining)
         || RtbPending_Failed((state != ORDER_STATE_PLACED), ctx, ticket, false, "live_state", StringFormat("%I64d", state), StringFormat("%d", ORDER_STATE_PLACED) /*OBS*/) || RtbPending_Failed((!RtbPending_SameVolume(remaining, request.volume)), ctx, ticket, false, "live_remaining", StringFormat("%.17g", remaining), StringFormat("%.17g", request.volume) /*OBS*/)
         || !RtbPending_Deals(ctx, request, ticket, setup, executed) || RtbPending_Failed((executed != 0.0), ctx, ticket, false, "live_executed", StringFormat("%.17g", executed), "0" /*OBS*/))
         return TRADE_PENDING_UNKNOWN;
      // Re-select/read after history enumeration to detect changed live identity.
      if(!RtbPending_Order(ctx, request, ticket, row.setup, false, setup, state, remaining)
         || RtbPending_Failed((state != ORDER_STATE_PLACED), ctx, ticket, false, "reread_state", StringFormat("%I64d", state), StringFormat("%d", ORDER_STATE_PLACED) /*OBS*/) || RtbPending_Failed((!RtbPending_SameVolume(remaining, request.volume)), ctx, ticket, false, "reread_remaining", StringFormat("%.17g", remaining), StringFormat("%.17g", request.volume) /*OBS*/)) return TRADE_PENDING_UNKNOWN;
      return TRADE_PENDING_LIVE;
     }
   if(!RtbPending_Order(ctx, request, ticket, row.setup, true, setup, state, remaining)
      || !RtbPending_Deals(ctx, request, ticket, setup, executed)) return TRADE_PENDING_UNKNOWN;
   // History data does not authorize a terminal claim while that order is live.
   if(RtbPending_Failed((OrderSelect(ticket)), ctx, ticket, true, "history_still_live", "true", "false" /*OBS*/)) return TRADE_PENDING_UNKNOWN;
   if(state == ORDER_STATE_FILLED && remaining == 0.0 && RtbPending_SameVolume(executed, request.volume))
      return TRADE_PENDING_FILLED;
   // Archived residual may be zero; only checked unfilled terminal states below settle.
   if(RtbPending_Failed((executed != 0.0), ctx, ticket, true, "history_executed", StringFormat("%.17g", executed), "0" /*OBS*/) || RtbPending_Failed((remaining != 0.0 && !RtbPending_SameVolume(remaining, request.volume)), ctx, ticket, true, "history_remaining", StringFormat("%.17g", remaining), StringFormat("0|%.17g", request.volume) /*OBS*/)) return TRADE_PENDING_UNKNOWN;
   if(state == ORDER_STATE_CANCELED) return TRADE_PENDING_CANCELED;
   if(state == ORDER_STATE_EXPIRED) return TRADE_PENDING_EXPIRED;
// OBSERVER BEGIN
   RtbPending_Failed(true, ctx, ticket, true, "history_terminal_state",
                     StringFormat("%I64d", state), "CANCELED|EXPIRED");
// OBSERVER END
   return TRADE_PENDING_UNKNOWN;
  }

ENUM_TRADE_PENDING_STATUS RtbPending_Reconcile(const SStrategyContext &ctx, const int index)
  {
   RtbPending_Row row = RtbPending_rows[index];
   RtbPending_Request kind_request;
   if(!RtbPending_DecodeSpec(row.spec, kind_request) || kind_request.limit) return TRADE_PENDING_UNKNOWN;
   if(row.state != "REJECTED" && row.setup == 0) return TRADE_PENDING_UNKNOWN;
   if(row.state == "FILLED") return TRADE_PENDING_FILLED;
   if(row.state == "CANCELED") return TRADE_PENDING_CANCELED;
   if(row.state == "EXPIRED") return TRADE_PENDING_EXPIRED;
   if(row.state == "REJECTED") return TRADE_PENDING_REJECTED;
   if(row.state != "LIVE" && row.state != "CANCEL_RESERVE") return TRADE_PENDING_UNKNOWN;
   ENUM_TRADE_PENDING_STATUS status = RtbPending_Observe(ctx, row);
   string kind = "";
   if(status == TRADE_PENDING_FILLED) kind = "FILLED";
   if(status == TRADE_PENDING_CANCELED) kind = "CANCELED";
   if(status == TRADE_PENDING_EXPIRED) kind = "EXPIRED";
   if(kind != "" && !RtbPending_Append(kind, row.id, row.spec, row.ticket))
      return TRADE_PENDING_UNKNOWN;
   if(status == TRADE_PENDING_UNKNOWN)
     {
      // Explicit uncertainty cannot be repaired/retried through this API.
      RtbPending_Append("UNCERTAIN", row.id, row.spec, row.ticket);
      Trade_Block(ctx, "reason=pending_identity_uncertain");
     }
   return status;
  }

ENUM_TRADE_PENDING_STATUS Trade_OwnStopStatus(const SStrategyContext &ctx, const string intent_id)
  {
   string id;
   if(!RtbPending_Open(ctx) || !RtbPending_Id(intent_id, id)) return TRADE_PENDING_UNKNOWN;
   int index = RtbPending_Find(id);
   if(index < 0) return TRADE_PENDING_NEVER_RESERVED;
   RtbPending_Request request;
   if(!RtbPending_DecodeSpec(RtbPending_rows[index].spec, request) || request.limit)
      return TRADE_PENDING_UNKNOWN;
   return RtbPending_Reconcile(ctx, index);
  }

// Directional limit includes foreign same-symbol positions/resting orders;
// they are read-only, never adopted. Unknown enumeration is not an empty book.
bool RtbPending_Book(const SStrategyContext &ctx, const bool buy,
                      int &own, double &directional, const bool legacy)
  {
   own = 0;
   directional = 0.0;
   int positions = PositionsTotal(), orders = OrdersTotal();
   for(int i = 0; i < positions; i++)
     {
      ulong ticket = PositionGetTicket(i);
      long magic, type;
      string symbol;
      double volume;
      if(ticket == 0 || !PositionSelectByTicket(ticket)
         || !PositionGetInteger(POSITION_MAGIC, magic)
         || !PositionGetString(POSITION_SYMBOL, symbol)) return false;
      if(symbol != ctx.symbol) continue;
      if(!PositionGetInteger(POSITION_TYPE, type)
         || (type != POSITION_TYPE_BUY && type != POSITION_TYPE_SELL)
         || !PositionGetDouble(POSITION_VOLUME, volume)
         || !MathIsValidNumber(volume) || volume <= 0.0) return false;
      if(magic == ctx.magic) own++;
      if((type == POSITION_TYPE_BUY) == buy) directional += volume;
     }
   for(int i = 0; i < orders; i++)
     {
      ulong ticket = OrderGetTicket(i);
      long magic, type, state;
      string symbol;
      double initial, current;
      if(ticket == 0 || !OrderSelect(ticket) || !OrderGetInteger(ORDER_MAGIC, magic)
         || !OrderGetString(ORDER_SYMBOL, symbol)) return false;
      if(symbol != ctx.symbol) continue;
      if(!OrderGetInteger(ORDER_TYPE, type) || !OrderGetInteger(ORDER_STATE, state)
         || state != ORDER_STATE_PLACED
         || !OrderGetDouble(ORDER_VOLUME_INITIAL, initial)
         || !OrderGetDouble(ORDER_VOLUME_CURRENT, current)
         || !MathIsValidNumber(initial) || !MathIsValidNumber(current)
         || current <= 0.0 || !RtbPending_SameVolume(current, initial)) return false;
      bool long_side = type == ORDER_TYPE_BUY_LIMIT || type == ORDER_TYPE_BUY_STOP || type == ORDER_TYPE_BUY_STOP_LIMIT;
      bool short_side = type == ORDER_TYPE_SELL_LIMIT || type == ORDER_TYPE_SELL_STOP || type == ORDER_TYPE_SELL_STOP_LIMIT;
      if(!long_side && !short_side) return false;
      if(magic == ctx.magic)
        {
         if(legacy || (type != ORDER_TYPE_BUY_STOP && type != ORDER_TYPE_SELL_STOP)) return false;
         bool known = false;
         for(int j = 0; j < RtbPending_active_count; j++)
           {
            RtbPending_Row row = RtbPending_rows[RtbPending_active[j]];
            if(row.ticket != RtbPending_Decimal(ticket)) continue;
            if(known || row.state != "LIVE" || RtbPending_Observe(ctx, row) != TRADE_PENDING_LIVE) return false;
            known = true;
           }
         if(!known) return false;
         own++;
        }
      if(long_side == buy) directional += current;
     }
   return MathIsValidNumber(directional) && positions == PositionsTotal() && orders == OrdersTotal();
  }

bool RtbPending_Admission(const SStrategyContext &ctx)
  {
   if(g_trade_blocked || ctx.max_positions <= 0) return false;
   bool legacy = InpRTBPendingCommonRoot == "" && InpRTBPendingProfileSha256 == "" && !RtbPending_started;
   if(!legacy)
     {
      if(!RtbPending_Open(ctx))
        {
         Trade_Block(ctx, "reason=pending_authority_failed");
         return false;
        }
      // Working set only, not all historical intents. Settlement may remove a
      // slot; revisit its swapped-in row rather than skipping it.
      int i = 0;
      while(i < RtbPending_active_count)
        {
         int index = RtbPending_active[i];
         ENUM_TRADE_PENDING_STATUS status = RtbPending_Reconcile(ctx, index);
         if(status == TRADE_PENDING_UNKNOWN) return false;
         if(RtbPending_rows[index].active_slot >= 0) i++;
        }
      if(!RtbPending_ClearToEnter()) return false;
     }
   int own;
   double directional;
   return RtbPending_Book(ctx, true, own, directional, legacy) && own < ctx.max_positions;
  }

bool RtbPending_ValidRequest(const SStrategyContext &ctx, const RtbPending_Request &request)
  {
   double tick, point, minimum, maximum, step, limit;
   long mode, permissions, expiration, stops, freeze, execution, filling;
   MqlTick quote;
   datetime now = TimeCurrent();
   if(AccountInfoString(ACCOUNT_CURRENCY) != "USD" || now <= 0
      || (request.limit ? request.expiry != 0 :
          (request.expiry <= (ulong)now || request.expiry > 32535215999))
      || !MathIsValidNumber(request.cash_risk) || request.cash_risk <= 0.0
      || !SymbolInfoDouble(ctx.symbol, SYMBOL_TRADE_TICK_SIZE, tick)
      || !SymbolInfoDouble(ctx.symbol, SYMBOL_POINT, point) || !MathIsValidNumber(point) || point <= 0.0
      || RtbPending_PriceCell(request.entry, tick) == 0.0 || RtbPending_PriceCell(request.sl, tick) == 0.0
      || (request.tp != 0.0 && RtbPending_PriceCell(request.tp, tick) == 0.0)
      || !SymbolInfoInteger(ctx.symbol, SYMBOL_TRADE_MODE, mode)
      || (mode != SYMBOL_TRADE_MODE_FULL && mode != (request.buy ? SYMBOL_TRADE_MODE_LONGONLY : SYMBOL_TRADE_MODE_SHORTONLY))
      || !SymbolInfoInteger(ctx.symbol, SYMBOL_ORDER_MODE, permissions)
      || (permissions & (request.limit ? SYMBOL_ORDER_LIMIT : SYMBOL_ORDER_STOP)) == 0
      || (permissions & SYMBOL_ORDER_SL) == 0
      || (request.tp != 0.0 && (permissions & SYMBOL_ORDER_TP) == 0)
      || !SymbolInfoInteger(ctx.symbol, SYMBOL_EXPIRATION_MODE, expiration)
      || (expiration & SYMBOL_EXPIRATION_SPECIFIED) == 0
      || (request.limit && (expiration & SYMBOL_EXPIRATION_GTC) == 0)
      || !SymbolInfoInteger(ctx.symbol, SYMBOL_TRADE_STOPS_LEVEL, stops) || stops < 0
      || !SymbolInfoInteger(ctx.symbol, SYMBOL_TRADE_FREEZE_LEVEL, freeze) || freeze < 0
      || !SymbolInfoInteger(ctx.symbol, SYMBOL_TRADE_EXEMODE, execution)
      || !SymbolInfoInteger(ctx.symbol, SYMBOL_FILLING_MODE, filling)
      || (execution != SYMBOL_TRADE_EXECUTION_REQUEST && execution != SYMBOL_TRADE_EXECUTION_INSTANT
          && execution != SYMBOL_TRADE_EXECUTION_MARKET && execution != SYMBOL_TRADE_EXECUTION_EXCHANGE)
      // Installed SDK checks MARKET filling before constructing pending action.
      // No bypass/retry for unsupported early preflight patterns.
      || (execution == SYMBOL_TRADE_EXECUTION_MARKET && (filling & (SYMBOL_FILLING_FOK | SYMBOL_FILLING_IOC)) == 0)
      || !SymbolInfoTick(ctx.symbol, quote) || !MathIsValidNumber(quote.ask) || !MathIsValidNumber(quote.bid)
      || quote.bid <= 0.0 || quote.ask < quote.bid) return false;
   double direction = request.buy ? 1.0 : -1.0;
   double distance = (request.limit ? -direction : direction) *
                     (request.entry - (request.buy ? quote.ask : quote.bid));
   double protection = direction * (request.entry - request.sl);
   double reward = direction * (request.tp - request.entry);
   double stop_distance = stops * point, freeze_distance = freeze * point;
   if(!MathIsValidNumber(distance) || !MathIsValidNumber(protection) || !MathIsValidNumber(reward)
      || !MathIsValidNumber(stop_distance) || !MathIsValidNumber(freeze_distance)
      || distance <= 0.0 || distance < stop_distance || distance <= freeze_distance
      || protection <= 0.0 || protection < stop_distance || protection <= freeze_distance
      || (request.tp != 0.0 && (reward <= 0.0 || reward < stop_distance || reward <= freeze_distance))) return false;
   if(!SymbolInfoDouble(ctx.symbol, SYMBOL_VOLUME_MIN, minimum)
      || !SymbolInfoDouble(ctx.symbol, SYMBOL_VOLUME_MAX, maximum)
      || !SymbolInfoDouble(ctx.symbol, SYMBOL_VOLUME_STEP, step)
      || !SymbolInfoDouble(ctx.symbol, SYMBOL_VOLUME_LIMIT, limit)
      || !MathIsValidNumber(minimum) || !MathIsValidNumber(maximum) || !MathIsValidNumber(step)
      || !MathIsValidNumber(limit) || minimum <= 0.0 || maximum < minimum || step <= 0.0 || limit < 0.0
      || !MathIsValidNumber(request.volume) || request.volume < minimum || request.volume > maximum
      || !MathIsValidNumber(request.volume / step)
      || MathAbs(request.volume - MathRound(request.volume / step) * step) > step * 1e-8) return false;
   if(request.limit)
     {
      double loss_tick_value;
      if(!SymbolInfoDouble(ctx.symbol, SYMBOL_TRADE_TICK_VALUE_LOSS, loss_tick_value)
         || !MathIsValidNumber(loss_tick_value) || loss_tick_value <= 0.0) return false;
      // Use the previously verified trade-tick grid instead of price subtraction.
      const double ticks = MathAbs(RtbPending_PriceCell(request.entry, tick)
                                   - RtbPending_PriceCell(request.sl, tick));
      const double unit_risk = ticks * loss_tick_value;
      const double projected = request.volume * unit_risk;
      if(!MathIsValidNumber(projected) || projected <= 0.0 || projected > request.cash_risk)
         return false;
     }
   else
     {
      double budget_lot = Risk_LotForCashRisk(ctx, request.cash_risk, protection / point);
      if(!MathIsValidNumber(budget_lot) || budget_lot <= 0.0 || request.volume > budget_lot) return false;
     }
   int own;
   double directional;
   return RtbPending_Book(ctx, request.buy, own, directional, false)
       && own < ctx.max_positions && MathIsValidNumber(directional + request.volume)
       && (limit == 0.0 || directional + request.volume <= limit);
  }

// Installed SDK's FillingCheck is nonvirtual. Override ONLY the final virtual
// send, validate the closed expected pending request, set effective RETURN and
// its SDK snapshot, then explicitly invoke the base send ONCE. Early SDK refusal
// never falls back to a raw request. No SDK edit, virtual recursion or second send.
class RtbPending_Trade : public CTrade
  {
public:
   RtbPending_Request expected;
   string expected_symbol;
   ulong expected_magic;
   bool sent;
   RtbPending_Trade(void) { sent = false; }
   virtual bool OrderSend(const MqlTradeRequest &request, MqlTradeResult &result)
     {
      if(sent || request.action != TRADE_ACTION_PENDING
         || request.type != (expected.limit ? (expected.buy ? ORDER_TYPE_BUY_LIMIT : ORDER_TYPE_SELL_LIMIT)
                                             : (expected.buy ? ORDER_TYPE_BUY_STOP : ORDER_TYPE_SELL_STOP))
         || request.symbol != expected_symbol || request.magic != expected_magic
         || request.volume != expected.volume || request.price != expected.entry
         || request.sl != expected.sl || request.tp != expected.tp || request.stoplimit != 0.0
         || request.type_time != (expected.limit ? ORDER_TIME_GTC : ORDER_TIME_SPECIFIED)
         || (ulong)request.expiration != expected.expiry
         || request.position != 0 || request.position_by != 0 || request.order != 0) return false;
      MqlTradeRequest effective = request;
      effective.type_filling = ORDER_FILLING_RETURN;
      m_request = effective;
      sent = true;
      return CTrade::OrderSend(effective, result);
     }
  };

bool RtbPending_LimitBar(const SStrategyContext &ctx, const ulong setup,
                         int &ordinal, ulong &deadline);
// A service pass authenticates the current chart tick before placement.
bool RtbPending_service_ready = false;
long RtbPending_service_tick_msc = 0;
bool RtbPending_LimitContext(const SStrategyContext &ctx, long &tick_msc)
  {
   tick_msc = 0;
   if(ctx.symbol != _Symbol || ctx.tf != _Period ||
      !SeriesInfoInteger(ctx.symbol, ctx.tf, SERIES_SYNCHRONIZED)) return false;
   MqlTick tick;
   datetime now = TimeCurrent();
   if(now <= 0 || !SymbolInfoTick(ctx.symbol, tick) || tick.time != now || tick.time_msc <= 0)
      return false;
   int ordinal;
   ulong deadline;
   if(!RtbPending_LimitBar(ctx, (ulong)tick.time_msc, ordinal, deadline) || ordinal != 1)
      return false;
   tick_msc = tick.time_msc;
   return true;
  }
bool RtbPending_LimitServiceReady()
  {
   return RtbPending_service_ready;
  }
bool RtbPending_LimitResultVolume(const double observed, const double requested)
  {
   // A pending acceptance may report the admitted quantity, not a fill.
   // The caller still requires no deal, full live readback and zero matched executions.
   return MathIsValidNumber(observed) && MathIsValidNumber(requested) && requested > 0.0 &&
          (observed == 0.0 || observed == requested);
  }
bool Trade_PlaceOwnLimit(const SStrategyContext &ctx, const ENUM_ORDER_TYPE side,
                         const double entry, const double sl, const double tp,
                         const double volume, const string intent_id,
                         const double cash_risk_ceiling)
  {
   if(!RtbPending_TesterLimitAllowed() || !RtbPending_LimitServiceReady()) return false;
   long tick_msc;
   if(!RtbPending_LimitContext(ctx, tick_msc) || tick_msc != RtbPending_service_tick_msc) return false;
   if(side != ORDER_TYPE_BUY_LIMIT && side != ORDER_TYPE_SELL_LIMIT) return false;
   RtbPending_Request request;
   request.buy = side == ORDER_TYPE_BUY_LIMIT; request.limit = true;
   request.entry = entry; request.sl = sl; request.tp = tp;
   request.volume = volume; request.expiry = 0; request.cash_risk = cash_risk_ceiling;
   string id;
   if(!RtbPending_Open(ctx))
     {
      Trade_Block(ctx, "reason=pending_authority_failed");
      return false;
     }
   if(!RtbPending_Id(intent_id, id) || RtbPending_Find(id) >= 0 ||
      !RtbPending_Admission(ctx) || !RtbPending_ValidRequest(ctx, request)) return false;
   if(!RtbPending_Reserve(ctx, intent_id, request))
     {
      Trade_Block(ctx, "reason=pending_reservation_failed");
      return false;
     }
   RtbPending_Trade trade;
   trade.expected = request; trade.expected_symbol = ctx.symbol; trade.expected_magic = (ulong)ctx.magic;
   trade.SetExpertMagicNumber(ctx.magic);
   trade.SetAsyncMode(false);
   trade.SetTypeFilling(ORDER_FILLING_RETURN);
   long send_tick_msc;
   if(!RtbPending_LimitContext(ctx, send_tick_msc) || send_tick_msc != tick_msc)
     {
      RtbPending_Settle(ctx, intent_id, request, "UNCERTAIN", 0);
      Trade_Block(ctx, "reason=pending_limit_tick_changed");
      return false;
     }
   datetime before_send = TimeCurrent();
   bool submitted;
   if(request.buy)
      submitted = trade.BuyLimit(volume, entry, ctx.symbol, sl, tp, ORDER_TIME_GTC, 0);
   else
      submitted = trade.SellLimit(volume, entry, ctx.symbol, sl, tp, ORDER_TIME_GTC, 0);
   uint retcode = trade.ResultRetcode();
   ulong ticket = trade.ResultOrder(), setup = 0;
   long state;
   double remaining;
   bool proven = submitted && trade.sent && trade.RequestTypeFilling() == ORDER_FILLING_RETURN
       && (retcode == TRADE_RETCODE_PLACED || retcode == TRADE_RETCODE_DONE)
       && trade.ResultDeal() == 0 && RtbPending_LimitResultVolume(trade.ResultVolume(), volume)
       && RtbPending_Order(ctx, request, ticket, 0, false, setup, state, remaining, true)
       && state == ORDER_STATE_PLACED && RtbPending_SameVolume(remaining, volume)
       && before_send > 0 && setup / 1000 >= (ulong)before_send
       && setup / 1000 <= (ulong)TimeCurrent()
       && RtbPending_LimitLive(ctx, request, ticket, setup);
   if(!proven)
     {
      RtbPending_Settle(ctx, intent_id, request, "UNCERTAIN", 0);
      Trade_Block(ctx, "reason=pending_limit_place_unconfirmed");
      return false;
     }
   string spec = RtbPending_Spec(request), ticket_text = RtbPending_Decimal(ticket);
   if(!RtbPending_Append("BIND", id, spec + "," + RtbPending_Decimal(setup), ticket_text)
      || !RtbPending_Settle(ctx, intent_id, request, "LIVE", ticket))
     {
      Trade_Block(ctx, "reason=pending_limit_live_ack_failed");
      return false;
     }
   return true;
  }
// Determine the ordinal from actual chart bars, never elapsed intervals. Only
// fixed intraday periods with a defined duration are supported. Missing bars,
// out-of-session timestamps or a missed fourth bar refuse rather than guess.
bool RtbPending_LimitBar(const SStrategyContext &ctx, const ulong setup,
                         int &ordinal, ulong &deadline)
  {
   ordinal = 0; deadline = 0;
   if(ctx.symbol != _Symbol || ctx.tf != _Period ||
      (ctx.tf != PERIOD_M1 && ctx.tf != PERIOD_M5 && ctx.tf != PERIOD_M15 &&
       ctx.tf != PERIOD_M30 && ctx.tf != PERIOD_H1 && ctx.tf != PERIOD_H4) ||
      !SeriesInfoInteger(ctx.symbol, ctx.tf, SERIES_SYNCHRONIZED) || setup == 0)
      return false;
   int seconds = PeriodSeconds(ctx.tf);
   datetime now = TimeCurrent();
   if(seconds <= 0 || now <= 0 || setup / 1000 > (ulong)now) return false;
   int shift = iBarShift(ctx.symbol, ctx.tf, (datetime)(setup / 1000), false);
   if(shift < 0 || shift > 3) return false;
   datetime current = iTime(ctx.symbol, ctx.tf, 0);
   datetime placed = iTime(ctx.symbol, ctx.tf, shift);
   if(current <= 0 || placed <= 0 || (ulong)placed > setup / 1000 ||
      setup / 1000 >= (ulong)placed + (ulong)seconds) return false;
   ulong end = (ulong)current + (ulong)seconds;
   if((ulong)now < (ulong)current || now >= end || end > 32535215999) return false;
   datetime newer = current;
   for(int i = 1; i <= shift; i++)
     {
      datetime older = iTime(ctx.symbol, ctx.tf, i);
      if(older <= 0 || (ulong)older + (ulong)seconds > (ulong)newer) return false;
      newer = older;
     }
   if(newer != placed || iTime(ctx.symbol, ctx.tf, 0) != current ||
      !SeriesInfoInteger(ctx.symbol, ctx.tf, SERIES_SYNCHRONIZED)) return false;
   ordinal = shift + 1;
   deadline = end;
   return true;
  }

// The SDK's Modify builder starts from an empty request, whose filling is FOK.
// Keep the checked pending order's RETURN discipline at the final virtual send,
// with no raw fallback or retry.
class RtbPending_LimitModify : public CTrade
  {
public:
   RtbPending_Request expected;
   ulong expected_ticket, expected_deadline, expected_magic;
   string expected_symbol;
   bool sent;
   RtbPending_LimitModify(void) { sent = false; }
   virtual bool OrderSend(const MqlTradeRequest &request, MqlTradeResult &result)
     {
      if(sent || !expected.limit || !RtbPending_TesterLimitAllowed() ||
         request.action != TRADE_ACTION_MODIFY || expected_ticket == 0 ||
         request.order != expected_ticket || request.price != expected.entry ||
         request.sl != expected.sl || request.tp != expected.tp || request.stoplimit != 0.0 ||
         request.type_time != ORDER_TIME_SPECIFIED || (ulong)request.expiration != expected_deadline ||
         (request.symbol != "" && request.symbol != expected_symbol) ||
         (request.magic != 0 && request.magic != expected_magic) ||
         request.volume != 0.0 || request.position != 0 || request.position_by != 0) return false;
      // Copy only the checked modification fields; SDK defaults belonging to
      // other actions (type, deviation, comment) never reach the base send.
      MqlTradeRequest effective;
      ZeroMemory(effective);
      effective.action = TRADE_ACTION_MODIFY;
      effective.order = expected_ticket;
      effective.price = expected.entry;
      effective.sl = expected.sl;
      effective.tp = expected.tp;
      effective.symbol = request.symbol;
      effective.magic = request.magic;
      effective.type_time = ORDER_TIME_SPECIFIED;
      effective.expiration = (datetime)expected_deadline;
      effective.type_filling = ORDER_FILLING_RETURN;
      m_request = effective;
      sent = true;
      return CTrade::OrderSend(effective, result);
     }
  };

bool RtbPending_ArmLimit(const SStrategyContext &ctx, const RtbPending_Row &row,
                         const RtbPending_Request &request, const ulong ticket,
                         const ulong deadline)
  {
   if(row.state != "LIVE" || row.deadline != 0 || deadline <= row.setup / 1000 ||
      deadline > 32535215999 || (ulong)TimeCurrent() >= deadline ||
      !RtbPending_LimitLive(ctx, request, ticket, row.setup)) return false;
   string armed_spec = row.spec + "," + RtbPending_Decimal(deadline);
   if(!RtbPending_Append("ARM_RESERVE", row.id, armed_spec, row.ticket))
     {
      Trade_Block(ctx, "reason=pending_limit_arm_reservation_failed");
      return false;
     }
   // A changed/absent order after the reservation is uncertain; never send or retry.
   if((ulong)TimeCurrent() >= deadline || !RtbPending_LimitLive(ctx, request, ticket, row.setup))
     {
      Trade_Block(ctx, "reason=pending_limit_arm_unconfirmed");
      return false;
     }
   RtbPending_LimitModify trade;
   trade.expected = request;
   trade.expected_ticket = ticket; trade.expected_deadline = deadline;
   trade.expected_symbol = ctx.symbol; trade.expected_magic = (ulong)ctx.magic;
   trade.SetExpertMagicNumber(ctx.magic);
   trade.SetAsyncMode(false);
   if(TimeCurrent() <= 0 || (ulong)TimeCurrent() >= deadline)
     {
      Trade_Block(ctx, "reason=pending_limit_arm_unconfirmed");
      return false;
     }
   bool submitted = trade.OrderModify(ticket, request.entry, request.sl, request.tp,
                                      ORDER_TIME_SPECIFIED, (datetime)deadline, 0.0);
   Signal_Log(ctx, "pending_limit_arm_result", StringFormat("submitted=%d;retcode=%u;deal=%d",
              submitted, trade.ResultRetcode(), trade.ResultDeal() != 0));
   RtbPending_Request armed = request;
   armed.expiry = deadline;
   if(!submitted || !trade.sent || trade.RequestTypeFilling() != ORDER_FILLING_RETURN ||
      trade.ResultRetcode() != TRADE_RETCODE_DONE || trade.ResultDeal() != 0 ||
      (ulong)TimeCurrent() >= deadline ||
      !RtbPending_LimitLive(ctx, armed, ticket, row.setup) ||
      (ulong)TimeCurrent() >= deadline)
     {
      Trade_Block(ctx, "reason=pending_limit_arm_unconfirmed");
      return false;
     }
   if(!RtbPending_Append("ARM_ACK", row.id, armed_spec, row.ticket))
     {
      Trade_Block(ctx, "reason=pending_limit_arm_ack_failed");
      return false;
     }
   return true;
  }

bool Trade_ServiceOwnLimits(const SStrategyContext &ctx)
  {
   if(!RtbPending_TesterLimitAllowed()) return false;
   RtbPending_service_ready = false;
   long tick_msc;
   if(!RtbPending_LimitContext(ctx, tick_msc)) return false;
   if(g_trade_blocked || !RtbPending_Open(ctx) || !RtbPending_ClearToEnter())
     {
      Trade_Block(ctx, "reason=pending_limit_service_authority_failed");
      return false;
     }
   int i = 0;
   while(i < RtbPending_active_count)
     {
      RtbPending_Row row = RtbPending_rows[RtbPending_active[i]];
      RtbPending_Request request;
      ulong ticket, deadline;
      int ordinal;
      if(!RtbPending_DecodeSpec(row.spec, request))
        {
         Trade_Block(ctx, "reason=pending_limit_service_spec_failed");
         return false;
        }
      if(!request.limit) { i++; continue; }
      if(row.state != "LIVE" || !RtbPending_Ulong(row.ticket, ticket) || ticket == 0)
        {
         Trade_Block(ctx, "reason=pending_limit_service_unconfirmed");
         return false;
        }
      if(!OrderSelect(ticket))
        {
         ENUM_TRADE_PENDING_STATUS status = RtbPending_LimitHistory(ctx, row);
         string kind = status == TRADE_PENDING_FILLED ? "FILLED" :
                       (status == TRADE_PENDING_EXPIRED ? "EXPIRED" :
                       (status == TRADE_PENDING_CANCELED ? "CANCELED" : ""));
         if(kind == "" || !RtbPending_Append(kind, row.id, row.spec, row.ticket))
           {
            Trade_Block(ctx, "reason=pending_limit_terminal_unconfirmed");
            return false;
           }
         continue;
        }
      if(!RtbPending_LimitBar(ctx, row.setup, ordinal, deadline))
        {
         Trade_Block(ctx, "reason=pending_limit_service_unconfirmed");
         return false;
        }
      if(row.deadline != 0)
        {
         request.expiry = row.deadline;
         if(ordinal != 4 || row.deadline != deadline || TimeCurrent() <= 0 ||
            (ulong)TimeCurrent() >= row.deadline ||
            !RtbPending_LimitLive(ctx, request, ticket, row.setup))
           {
            Trade_Block(ctx, "reason=pending_limit_service_unconfirmed");
            return false;
           }
        }
      else if(!RtbPending_LimitLive(ctx, request, ticket, row.setup) ||
              (ordinal == 4 && !RtbPending_ArmLimit(ctx, row, request, ticket, deadline)))
        {
         Trade_Block(ctx, "reason=pending_limit_service_unconfirmed");
         return false;
        }
      i++;
     }
   long final_tick;
   if(!RtbPending_LimitContext(ctx, final_tick) || final_tick != tick_msc) return false;
   RtbPending_service_tick_msc = tick_msc;
   RtbPending_service_ready = true;
   return true;
  }
bool Trade_FinalizeOwnLimits(const SStrategyContext &ctx)
  {
   if(!RtbPending_TesterLimitAllowed()) return false;
   if(!RtbPending_service_ready || g_trade_blocked || !RtbPending_started ||
      !RtbPending_Open(ctx) || RtbPending_unsettled != 0)
      return false;
   int own_positions, own_pending;
   if(!Trade_ReadOwnBook(ctx, own_positions, own_pending) || own_pending != 0) return false;
   if(RtbPending_active_count != 0)
     {
      // MT5 can cancel the last LIMIT after the final tick. Absence from the
      // book alone is not settlement. Never dispatch or clear uncertainty here.
      if(RtbPending_active_count != 1) return false;
      RtbPending_Row last = RtbPending_rows[RtbPending_active[0]];
      if(last.state != "LIVE" || RtbPending_LimitHistory(ctx, last) != TRADE_PENDING_CANCELED ||
         !RtbPending_Append("CANCELED", last.id, last.spec, last.ticket)) return false;
     }
   if(RtbPending_active_count != 0 || RtbPending_unsettled != 0) return false;
   for(int i = 0; i < RtbPending_count; i++)
     {
      RtbPending_Row row = RtbPending_rows[i];
      RtbPending_Request request;
      if(!RtbPending_DecodeSpec(row.spec, request)) return false;
      if(!request.limit) continue;
      ENUM_TRADE_PENDING_STATUS status = RtbPending_LimitHistory(ctx, row);
      if((row.state == "FILLED" && status == TRADE_PENDING_FILLED) ||
         (row.state == "EXPIRED" && status == TRADE_PENDING_EXPIRED) ||
         (row.state == "CANCELED" && status == TRADE_PENDING_CANCELED)) continue;
      return false;
     }
   return RtbPending_WriteLimitCompletion(ctx);
  }

// Initial price-stop risk only, using existing approximate sizing. Slippage,
// gaps/fees/swap and concurrent actors prevent any exact realized-loss guarantee.
bool Trade_PlaceOwnStop(const SStrategyContext &ctx, const ENUM_ORDER_TYPE side,
                        const double entry, const double sl, const double tp,
                        const double volume, const datetime deadline,
                        const string intent_id, const double cash_risk_ceiling)
  {
   if(side != ORDER_TYPE_BUY_STOP && side != ORDER_TYPE_SELL_STOP) return false;
   RtbPending_Request request;
   request.buy = side == ORDER_TYPE_BUY_STOP;
   request.limit = false;
   request.entry = entry; request.sl = sl; request.tp = tp;
   request.volume = volume; request.expiry = (ulong)deadline; request.cash_risk = cash_risk_ceiling;
   string id;
   if(!RtbPending_Open(ctx))
     {
      Trade_Block(ctx, "reason=pending_authority_failed");
      return false;
     }
   if(deadline <= 0 || !RtbPending_Id(intent_id, id)
      || RtbPending_Find(id) >= 0 || !RtbPending_Admission(ctx) || !RtbPending_ValidRequest(ctx, request)) return false;
   if(!RtbPending_Reserve(ctx, intent_id, request))
     {
      Trade_Block(ctx, "reason=pending_reservation_failed");
      return false;
     }
   RtbPending_Trade trade;
   trade.expected = request; trade.expected_symbol = ctx.symbol; trade.expected_magic = (ulong)ctx.magic;
   trade.SetExpertMagicNumber(ctx.magic);
   trade.SetAsyncMode(false);
   trade.SetTypeFilling(ORDER_FILLING_RETURN);
   datetime before_send = TimeCurrent();
   bool submitted;
   if(request.buy)
      submitted = trade.BuyStop(volume, entry, ctx.symbol, sl, tp, ORDER_TIME_SPECIFIED, deadline);
   else
      submitted = trade.SellStop(volume, entry, ctx.symbol, sl, tp, ORDER_TIME_SPECIFIED, deadline);
   uint retcode = trade.ResultRetcode();
   ulong ticket = trade.ResultOrder(), setup = 0;
   long state;
   double remaining;
   bool proven = submitted && trade.sent && trade.RequestTypeFilling() == ORDER_FILLING_RETURN
       && (retcode == TRADE_RETCODE_PLACED || retcode == TRADE_RETCODE_DONE)
       && trade.ResultDeal() == 0
       && RtbPending_Order(ctx, request, ticket, 0, false, setup, state, remaining)
       && state == ORDER_STATE_PLACED && RtbPending_SameVolume(remaining, volume)
       && before_send > 0 && setup / 1000 >= (ulong)before_send
       && setup / 1000 <= (ulong)TimeCurrent();
   RtbPending_Row observed;
   observed.spec = RtbPending_Spec(request); observed.ticket = RtbPending_Decimal(ticket); observed.setup = setup;
   proven = proven && RtbPending_Observe(ctx, observed) == TRADE_PENDING_LIVE;
   if(!proven)
     {
      // Even local/early SDK refusal remains consumed and blocked, not an
      // invented broker rejection or license to resend this intent.
      RtbPending_Settle(ctx, intent_id, request, "UNCERTAIN", 0);
      Trade_Block(ctx, "reason=pending_place_unconfirmed");
      return false;
     }
   if(!RtbPending_Append("BIND", id, observed.spec + "," + RtbPending_Decimal(setup), observed.ticket)
      || !RtbPending_Settle(ctx, intent_id, request, "LIVE", ticket))
     {
      Trade_Block(ctx, "reason=pending_live_ack_failed");
      return false;
     }
   return true;
  }

bool Trade_CancelOwnStop(const SStrategyContext &ctx, const string intent_id)
  {
   string id;
   if(!RtbPending_Open(ctx) || !RtbPending_Id(intent_id, id)) return false;
   int index = RtbPending_Find(id);
   RtbPending_Request request;
   if(index < 0 || !RtbPending_DecodeSpec(RtbPending_rows[index].spec, request) || request.limit
      || RtbPending_Reconcile(ctx, index) != TRADE_PENDING_LIVE
      || RtbPending_rows[index].state != "LIVE") return false;
   RtbPending_Row row = RtbPending_rows[index];
   ulong ticket;
   if(!RtbPending_Ulong(row.ticket, ticket)) return false;
   // Freeze distance can prohibit deletion. Checked facts are reread immediately
   // before reserving; no disappearance-only cancellation or retry is permitted.
   MqlTick quote;
   long freeze;
   double point;
   if(!SymbolInfoTick(ctx.symbol, quote)
      || !SymbolInfoInteger(ctx.symbol, SYMBOL_TRADE_FREEZE_LEVEL, freeze) || freeze < 0
      || !SymbolInfoDouble(ctx.symbol, SYMBOL_POINT, point) || !MathIsValidNumber(point) || point <= 0.0
      || !MathIsValidNumber(quote.ask) || !MathIsValidNumber(quote.bid) || quote.bid <= 0.0 || quote.ask < quote.bid)
      return false;
   double distance = (request.buy ? request.entry - quote.ask : quote.bid - request.entry);
   double frozen = freeze * point;
   if(!MathIsValidNumber(distance) || !MathIsValidNumber(frozen) || distance <= frozen
      || RtbPending_Observe(ctx, row) != TRADE_PENDING_LIVE
      || !RtbPending_Append("CANCEL_RESERVE", row.id, row.spec, row.ticket)) return false;
   // Reservation survives even if the order fills before the send. Reconcile
   // again rather than deleting a changed/terminal/foreign identity.
   if(RtbPending_Observe(ctx, row) != TRADE_PENDING_LIVE)
     {
      RtbPending_Reconcile(ctx, index);
      return false;
     }
   CTrade trade;
   trade.SetExpertMagicNumber(ctx.magic);
   trade.SetAsyncMode(false);
   bool submitted = trade.OrderDelete(ticket);
   uint retcode = trade.ResultRetcode();
   ENUM_TRADE_PENDING_STATUS status = RtbPending_Reconcile(ctx, index);
   if(submitted && retcode == TRADE_RETCODE_DONE && status == TRADE_PENDING_CANCELED) return true;
   // A verified fill/expiry is retained as its status, never called canceled.
   // A still-live cancel reservation cannot be repeated across runtime/restart.
   if(status == TRADE_PENDING_LIVE || status == TRADE_PENDING_UNKNOWN)
     {
      if(RtbPending_rows[index].state == "CANCEL_RESERVE")
         RtbPending_Append("UNCERTAIN", row.id, row.spec, row.ticket);
      Trade_Block(ctx, "reason=pending_cancel_unconfirmed");
     }
   return false;
  }
