// XAUUSD-H1-BBATR r2: approved operator input, NOT a compiled/registered EA.
// Copy later through write_project_file(relpath="strategy.mq5"). Includes resolve
// in that sanctioned workspace, not beside this raw operator input.
// RTB_DEPENDENCY BB_MIDDLE PERIOD_H1 g_bands_handle 0 1 195
// RTB_DEPENDENCY BB_UPPER PERIOD_H1 g_bands_handle 1 1 195
// RTB_DEPENDENCY BB_LOWER PERIOD_H1 g_bands_handle 2 1 195
// RTB_DEPENDENCY ATR PERIOD_H1 g_atr_handle 0 1 25
#include "../Include/RTB/StrategyContext.mqh"
#include "../Include/RTB/PositionOwnership.mqh"
#include "../Include/RTB/RiskSizing.mqh"
#include "../Include/RTB/TradeManagement.mqh"
#include "../Include/RTB/SignalLogger.mqh"

input long InpMagicNumber = 20261014;
input int InpMaxPositions = 2;
input double InpFixedLot;
input double InpRiskPerTrade = 50.0;
input bool InpDiagnosticMode = false;
input int bb_period = 195;
input double bb_deviation = 2.0;
input int atr_period = 25;
input double entry_multiplier = 1.5;
input double sl_atr_multiplier = 3.1;
input int breakeven_pips = 25;
input int trailing_pips = 35;
input int pending_valid_bars = 32;
input int profit_target_pips = 100;

const double GoldPip = 0.10;
const double DesignMinLot = 0.01;
const double DesignMaxLot = 100.0;
SStrategyContext g_ctx;
int g_bands_handle = INVALID_HANDLE;
int g_atr_handle = INVALID_HANDLE;
datetime g_observed_bar = 0;
bool g_uncertain = false;
bool g_recovery_done = false;
string g_active[66];

bool Positive(const double value)
  {
   return MathIsValidNumber(value) && value > 0.0 && value != EMPTY_VALUE;
  }

// This tests representability; it never moves entry, SL or TP to a broker grid.
bool OnGrid(const double price, const double tick_size)
  {
   if(!Positive(price) || !Positive(tick_size))
      return false;
   const double scaled = price / tick_size;
   if(!MathIsValidNumber(scaled) || scaled >= 9007199254740992.0)
      return false;
   return MathAbs(price - MathRound(scaled) * tick_size) <= tick_size * 1e-8;
  }

// Only existing grid tolerance absorbs representation noise; never a price policy.
// Bounded binary64 arithmetic, no digit/point substitution or iterative snapping.
bool RoundOutward(const double price, const double tick_size, const bool up, double &result)
  {
   result = 0.0;
   if(!Positive(price) || !Positive(tick_size))
      return false;
   const double scaled = price / tick_size;
   if(!MathIsValidNumber(scaled) || scaled >= 9007199254740992.0)
      return false;
   const double tolerance = tick_size * 1e-8;
   const double nearest = MathRound(scaled) * tick_size;
   const double candidate = MathAbs(price - nearest) <= tolerance ? nearest
                           : (up ? MathCeil(scaled) : MathFloor(scaled)) * tick_size;
   const double movement = up ? candidate - price : price - candidate;
   if(!Positive(candidate) || !MathIsValidNumber(movement)
      || movement < -tolerance || movement > tick_size + tolerance
      || !OnGrid(candidate, tick_size))
      return false;
   result = candidate;
   return true;
  }

string Intent(const datetime bar, const int direction)
  {
   return StringFormat("bbatr-r2-%I64d-%s", (long)bar, direction > 0 ? "L" : "S");
  }

bool CacheLive(const string id)
  {
   if(StringLen(id) == 0)
      return false;
   for(int i = 0; i < 66; i++)
      if(g_active[i] == id)
         return true;
   for(int i = 0; i < 66; i++)
      if(StringLen(g_active[i]) == 0)
        {
         g_active[i] = id;
         return true;
        }
   return false;
  }

// OBSERVER BEGIN
// First occurrence per distinct reason per instance, NOT event occurrence counts.
string g_diagnostic_seen[32];
// OBSERVER END
void Diagnostic(const string reason)
  {
// OBSERVER BEGIN
   for(int i = 0; i < 32; i++)
     {
      if(g_diagnostic_seen[i] == reason)
         return;
      if(StringLen(g_diagnostic_seen[i]) == 0)
        {
         g_diagnostic_seen[i] = reason;
         break;
        }
      if(i == 31)
         return;
     }
// OBSERVER END
   Signal_Log(g_ctx, "bbatr_state", "reason=" + reason + ";first_only=1");
  }

// A signal is an eligible placement DECISION, not a broker acceptance or fill.
// Direction-specific records avoid contradictory long/short example matching.
// Management records use phase=0. Pending cancellation never sets exit=1.
void Decision(const datetime bar, const int direction, const bool eligible,
              const int own, const double lot, const bool geometry_ok,
              const bool friday_block, const bool close_in_bar, const string facts = "")
  {
   string label = "none";
   if(eligible)
      label = direction > 0 ? "long" : "short";
   Signal_Log(g_ctx, "SIGNAL_EVAL",
      StringFormat("bar_time=%s;shift=1;signal=%s;own_count=%d;max_positions=%d;lot=%.8f;"
                   "exit=0;phase=1;direction=%d;eligible=%d;geometry_ok=%d;"
                   "friday_block=%d;close_in_bar=%d",
                   TimeToString(bar, TIME_DATE | TIME_SECONDS), label, own,
                   InpMaxPositions, lot, direction, eligible ? 1 : 0,
                   geometry_ok ? 1 : 0, friday_block ? 1 : 0, close_in_bar ? 1 : 0) + facts);
  }

// Only called after successful indicator, new-bar, book and close-history reads.
// Normalize ACTUAL proposed request prices, not parameter echoes or eligibility.
// Failed/invalid inputs produce no geometry facts, never invented zero readings.
string RequestFacts(const int direction, const double open, const double middle,
                    const double upper, const double lower, const double atr,
                    const double request_entry, const double request_sl, const double request_tp,
                    const int own, const int pending, const double lot)
  {
   if(!Positive(open) || !Positive(middle) || !Positive(upper) || !Positive(lower)
      || upper <= lower || !Positive(atr) || !Positive(request_entry)
      || !Positive(request_sl) || !Positive(request_tp))
      return "";
   const double band_price = ((upper - lower) / middle) * open;
   if(!Positive(band_price))
      return "";
   const double entry_ratio = direction * (request_entry - open) / band_price;
   const double sl_ratio = direction * (request_entry - request_sl) / atr;
   const double tp_pips = direction * (request_tp - request_entry) / GoldPip;
   const double sl_distance_price = direction * (request_entry - request_sl);
   if(!MathIsValidNumber(entry_ratio) || !MathIsValidNumber(sl_ratio)
      || !MathIsValidNumber(tp_pips) || !MathIsValidNumber(sl_distance_price))
      return "";
   return StringFormat(";open=%.10f;middle=%.10f;upper=%.10f;lower=%.10f;atr=%.10f;"
                       "request_entry=%.10f;request_sl=%.10f;request_tp=%.10f;"
                       "entry_ratio=%.10f;sl_ratio=%.10f;tp_pips=%.10f;sl_distance_price=%.10f;"
                       "new_bar=1;book_ok=1;flat_positions=%d;own_pending=%d;close_query_ok=1;"
                       "warmup_ok=1;lot_positive=%d;sl_in_range=%d",
                       open, middle, upper, lower, atr, request_entry, request_sl, request_tp,
                       entry_ratio, sl_ratio, tp_pips, sl_distance_price, own, pending,
                       Positive(lot) ? 1 : 0,
                       sl_distance_price >= 3.0 && sl_distance_price <= 20.0 ? 1 : 0);
  }

int OnInit()
  {
   for(int i = 0; i < ArraySize(g_active); i++)
      g_active[i] = "";
   // Freeze explicit reference inputs; only predeclared PT selection may vary.
   if(_Symbol != "XAUUSD" || _Period != PERIOD_H1 || InpMaxPositions != 2
      || InpRiskPerTrade != 50.0 || bb_period != 195 || bb_deviation != 2.0
      || atr_period != 25 || entry_multiplier != 1.5 || sl_atr_multiplier != 3.1
      || breakeven_pips != 25 || trailing_pips != 35 || pending_valid_bars != 32
      || profit_target_pips < 30 || profit_target_pips > 200
      || (profit_target_pips - 30) % 10 != 0)
      return INIT_FAILED;
   if(!Context_Init(g_ctx, InpMagicNumber, _Symbol, PERIOD_H1,
                    InpMaxPositions, InpDiagnosticMode))
      return INIT_FAILED;
   g_bands_handle = iBands(_Symbol, PERIOD_H1, bb_period, 0, bb_deviation, PRICE_CLOSE);
   g_atr_handle = iATR(_Symbol, PERIOD_H1, atr_period);
   if(g_bands_handle == INVALID_HANDLE || g_atr_handle == INVALID_HANDLE)
      return INIT_FAILED;
   // Never backfill an unobserved bar transition after initialization/restart.
   g_observed_bar = iTime(_Symbol, PERIOD_H1, 0);
   return INIT_SUCCEEDED;
  }

void OnDeinit(const int reason)
  {
   if(g_bands_handle != INVALID_HANDLE)
      IndicatorRelease(g_bands_handle);
   if(g_atr_handle != INVALID_HANDLE)
      IndicatorRelease(g_atr_handle);
  }

void OnTick()
  {
   const datetime now = TimeCurrent();
   const datetime bar = iTime(_Symbol, PERIOD_H1, 0);
   MqlDateTime clock;
   if(now <= 0 || bar <= 0 || now < bar || !TimeToStruct(now, clock))
     {
      Diagnostic("clock_or_bar_unavailable");
      return;
     }
   const bool new_bar = g_observed_bar > 0 && bar != g_observed_bar;
   g_observed_bar = bar;
   const bool friday_block = clock.day_of_week == 5 && clock.hour >= 21;

   // Recover deterministic IDs from actual H1 starts in the clock-time horizon,
   // not 32 trading bars. Include the exact expiry boundary conservatively.
   // Mutation-capable status calls remain physically/directly inside OnTick.
   if(!g_recovery_done || new_bar)
     {
      bool complete = false;
      for(int shift = 0; shift <= 33; shift++)
        {
         const datetime past_bar = iTime(_Symbol, PERIOD_H1, shift);
         if(past_bar <= 0 || past_bar > bar)
            break;
         if(past_bar < now - pending_valid_bars * 3600)
           {
            complete = true;
            break;
           }
         for(int side = 0; side < 2; side++)
           {
            const string id = Intent(past_bar, side == 0 ? 1 : -1);
            const ENUM_TRADE_PENDING_STATUS state = Trade_OwnStopStatus(g_ctx, id);
            if(state == TRADE_PENDING_UNKNOWN)
              {
               g_uncertain = true;
               Diagnostic("recovery_pending_unknown");
              }
            else if(state == TRADE_PENDING_LIVE && !CacheLive(id))
               g_uncertain = true;
            // NEVER_RESERVED is absence of this intent only, not empty-book proof.
           }
        }
      if(!complete)
        {
         g_uncertain = true;
         Diagnostic("recovery_history_incomplete");
        }
      g_recovery_done = true;
     }

   int live = 0;
   for(int i = 0; i < 66; i++)
     {
      if(StringLen(g_active[i]) == 0)
         continue;
      const ENUM_TRADE_PENDING_STATUS state = Trade_OwnStopStatus(g_ctx, g_active[i]);
      if(state == TRADE_PENDING_UNKNOWN || state == TRADE_PENDING_NEVER_RESERVED)
        {
         g_uncertain = true;
         Diagnostic(state == TRADE_PENDING_UNKNOWN ? "active_pending_unknown" : "known_intent_missing");
         continue; // Never discard an uncertain known intent or redispatch it.
        }
      if(state == TRADE_PENDING_LIVE)
        {
         live++;
         if(friday_block)
           {
            if(!Trade_CancelOwnStop(g_ctx, g_active[i]))
              {
               g_uncertain = true;
               Diagnostic("friday_cancel_unconfirmed");
              }
            else
              {
               Diagnostic("friday_pending_canceled_not_position_exit");
               live--;
               g_active[i] = "";
              }
           }
        }
      else
         g_active[i] = ""; // Only positively verified terminal status retires cache.
     }

   int own = 0, pending = 0;
   if(!Trade_ReadOwnBook(g_ctx, own, pending))
     {
      Diagnostic("book_uncertain_not_flat");
      return;
     }
   if(pending != live)
     {
      g_uncertain = true;
      Diagnostic("unresolved_own_pending");
     }

   // Emit the blocked entry decision BEFORE any position release on this tick.
   if(friday_block)
      Decision(bar, 0, false, own, 0.0, true, true, false);

   // Snapshot tickets before mutations; transient enumeration indices are not IDs.
   ulong tickets[2];
   if(own > 2)
     {
      g_uncertain = true;
      Diagnostic("unexpected_owned_capacity");
      return;
     }
   for(int i = 0; i < own; i++)
     {
      STradeStopSnapshot snapshot;
      if(!Trade_ReadOwnStopAt(g_ctx, i, snapshot))
        {
         Diagnostic("owned_snapshot_uncertain");
         return;
        }
      tickets[i] = snapshot.ticket;
      if(i > 0 && tickets[i] == tickets[0])
        {
         Diagnostic("owned_snapshot_changed");
         return;
        }
     }

   double tick_size = 0.0;
   MqlTick quote;
   const bool market_ok = SymbolInfoDouble(_Symbol, SYMBOL_TRADE_TICK_SIZE, tick_size)
                          && Positive(tick_size) && SymbolInfoTick(_Symbol, quote)
                          && Positive(quote.bid) && Positive(quote.ask) && quote.ask >= quote.bid;
   for(int i = 0; i < own; i++)
     {
      if(friday_block)
        {
         // ACK alone (including PLACED/DONE_PARTIAL) is not position release.
         // Fresh per-request inventories prevent the second close reusing a
         // stale count. A partial-volume close with the position still present
         // cannot decrease the count and therefore cannot claim exit=1.
         int before_close = 0, before_pending = 0;
         const bool before_ok = Trade_ReadOwnBook(g_ctx, before_close, before_pending);
         const bool accepted = Trade_CloseOwn(g_ctx, tickets[i]);
         if(!accepted)
            Diagnostic("friday_position_close_unconfirmed");
         int remaining = 0, resting = 0;
         const bool after_ok = Trade_ReadOwnBook(g_ctx, remaining, resting);
         const bool released = accepted && before_ok && after_ok && remaining < before_close;
         if(!after_ok)
           {
            Diagnostic("post_close_book_uncertain_exit_0");
            continue; // No valid own_count for a SIGNAL_EVAL; no absence claim.
           }
         Signal_Log(g_ctx, "SIGNAL_EVAL",
            StringFormat("bar_time=%s;shift=1;signal=none;own_count=%d;max_positions=2;"
                         "lot=0;exit=%d;phase=0;direction=0;friday_block=1",
                         TimeToString(bar, TIME_DATE | TIME_SECONDS), remaining, released ? 1 : 0));
         continue;
        }
      STradeStopSnapshot position;
      if(!market_ok || !Trade_ReadOwnStopByTicket(g_ctx, tickets[i], position))
        {
         Diagnostic("management_market_or_ticket_uncertain");
         continue; // Existing exposure also blocks entry below.
        }
      const bool buy = position.side == POSITION_TYPE_BUY;
      const double price = buy ? quote.bid : quote.ask;
      const double profit = buy ? price - position.opened : position.opened - price;
      double target = position.sl;
      if(profit >= breakeven_pips * GoldPip)
         target = buy ? MathMax(target, position.opened) : MathMin(target, position.opened);
      if(profit >= trailing_pips * GoldPip)
        {
         const double trail = buy ? price - trailing_pips * GoldPip : price + trailing_pips * GoldPip;
         target = buy ? MathMax(target, trail) : MathMin(target, trail);
        }
      if(OnGrid(target, tick_size) && (buy ? target > position.sl : target < position.sl))
        {
         if(!Trade_TightenOwnStopByTicket(g_ctx, tickets[i], target))
            Diagnostic("stop_tighten_refused_or_unconfirmed");
        }
     }

   if(friday_block)
      return;
   if(!new_bar)
      return;

   bool close_in_bar = false;
   // False is NOT evidence that no close occurred. Includes manual owned exits.
   if(!Trade_ReadOwnCloseBetween(g_ctx, bar, now, close_in_bar))
     {
      Diagnostic("close_history_uncertain");
      return;
     }
   // Fresh successful book proof before pair admission, never legacy count == 0.
   if(!Trade_ReadOwnBook(g_ctx, own, pending))
     {
      Diagnostic("entry_book_uncertain");
      return;
     }
   if(own != 0 || pending != 0 || close_in_bar || g_uncertain || Trade_IsBlocked())
     {
      Decision(bar, 0, false, own, 0.0, true, false, close_in_bar);
      return;
     }

   double middle[1], upper[1], lower[1], atr[1];
   bool geometry_ok = market_ok && BarsCalculated(g_bands_handle) >= bb_period + 1
                      && BarsCalculated(g_atr_handle) >= atr_period + 1;
   if(CopyBuffer(g_bands_handle, 0, 1, 1, middle) != 1
      || CopyBuffer(g_bands_handle, 1, 1, 1, upper) != 1
      || CopyBuffer(g_bands_handle, 2, 1, 1, lower) != 1
      || CopyBuffer(g_atr_handle, 0, 1, 1, atr) != 1)
      geometry_ok = false;
   // Do not consume failed CopyBuffer outputs.
   if(!geometry_ok)
     {
      Decision(bar, 0, false, own, 0.0, false, false, false);
      return;
     }
   const double open = iOpen(_Symbol, PERIOD_H1, 0);
   geometry_ok = Positive(open) && Positive(middle[0]) && Positive(upper[0])
                 && Positive(lower[0]) && upper[0] > lower[0] && Positive(atr[0]);
   if(!geometry_ok)
     {
      Decision(bar, 0, false, own, 0.0, false, false, false);
      return;
     }
   const double distance = sl_atr_multiplier * atr[0];
   const double offset = entry_multiplier * ((upper[0] - lower[0]) / middle[0]) * open;
   geometry_ok = geometry_ok && Positive(distance) && Positive(offset);
   if(geometry_ok && !(distance >= 3.0 && distance <= 20.0))
     {
      // Preserve the unchanged no-entry guard; expose its checked proposed
      // geometry so ATR=8 -> 24.8 is independently testable, never clamped.
      for(int side = 0; side < 2; side++)
        {
         const int direction = side == 0 ? 1 : -1;
         const double proposed_entry = open + direction * offset;
         const double proposed_sl = proposed_entry - direction * distance;
         const double proposed_tp = proposed_entry + direction * profit_target_pips * GoldPip;
         Decision(bar, direction, false, own, 0.0, false, false, false,
                  RequestFacts(direction, open, middle[0], upper[0], lower[0], atr[0],
                               proposed_entry, proposed_sl, proposed_tp, own, pending, 0.0));
        }
      return;
     }
   double entry[2], sl[2], tp[2], lot[2];
   double point = 0.0;
   geometry_ok = geometry_ok && SymbolInfoDouble(_Symbol, SYMBOL_POINT, point) && Positive(point);
   if(!geometry_ok)
     {
      Decision(bar, 0, false, own, 0.0, false, false, false);
      return;
     }
   for(int side = 0; side < 2; side++)
     {
      const int direction = side == 0 ? 1 : -1;
      if(!RoundOutward(open + direction * offset, tick_size, direction > 0, entry[side])
         || !RoundOutward(entry[side] - direction * distance, tick_size, direction < 0, sl[side]))
        {
         Decision(bar, 0, false, own, 0.0, false, false, false);
         return;
        }
      tp[side] = entry[side] + direction * profit_target_pips * GoldPip;
      const double final_distance = direction * (entry[side] - sl[side]);
      if(!OnGrid(entry[side], tick_size) || !OnGrid(sl[side], tick_size)
         || !OnGrid(tp[side], tick_size) || !Positive(final_distance)
         || !(final_distance >= 3.0 && final_distance <= 20.0))
        {
         Decision(bar, 0, false, own, 0.0, false, false, false);
         return; // No TP rounding, stop clamp or minimum-lot risk enlargement.
        }
      lot[side] = Risk_LotForCashRisk(g_ctx, InpRiskPerTrade, final_distance / point,
                                    DesignMinLot, DesignMaxLot);
      if(!Positive(lot[side]))
         geometry_ok = false;
      const ENUM_TRADE_PENDING_STATUS state = Trade_OwnStopStatus(g_ctx, Intent(bar, direction));
      if(state != TRADE_PENDING_NEVER_RESERVED)
        {
         if(state == TRADE_PENDING_UNKNOWN)
            g_uncertain = true;
         Diagnostic("current_pair_already_consumed_or_uncertain");
         return; // No filling a missing leg after restart/reservation uncertainty.
        }
     }
   if(!geometry_ok)
     {
      Decision(bar, 0, false, own, 0.0, false, false, false);
      return;
     }

   // Freeze both decisions from the same checked pair admission. Requests are
   // sequential and independent; no OCO or compensation if one leg refuses.
   for(int side = 0; side < 2; side++)
     {
      const int direction = side == 0 ? 1 : -1;
      Decision(bar, direction, true, own, lot[side], true, false, false,
               RequestFacts(direction, open, middle[0], upper[0], lower[0], atr[0],
                            entry[side], sl[side], tp[side], own, pending, lot[side]));
     }
   for(int side = 0; side < 2; side++)
     {
      const int direction = side == 0 ? 1 : -1;
      const string id = Intent(bar, direction);
      const ENUM_ORDER_TYPE kind = side == 0 ? ORDER_TYPE_BUY_STOP : ORDER_TYPE_SELL_STOP;
      const datetime deadline = bar + pending_valid_bars * 3600;
      const bool accepted = Trade_PlaceOwnStop(g_ctx, kind, entry[side], sl[side], tp[side],
                                              lot[side], deadline, id, InpRiskPerTrade);
      Diagnostic(accepted ? "pending_placement_confirmed" : "pending_placement_not_confirmed");
      const ENUM_TRADE_PENDING_STATUS state = Trade_OwnStopStatus(g_ctx, id);
      if(state == TRADE_PENDING_LIVE)
        {
         if(!CacheLive(id))
            g_uncertain = true;
        }
      else if(state == TRADE_PENDING_UNKNOWN)
         g_uncertain = true;
      // A definitive refusal/NEVER_RESERVED does not fabricate acceptance.
      // Uncertain dispatch blocks even the independent next request.
      if(g_uncertain || Trade_IsBlocked())
         return;
     }
  }
