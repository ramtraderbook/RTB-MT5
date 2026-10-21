// H1-BBATR portable r1: instrument-portable revision of the approved XAUUSD r2
// operator input, NOT a compiled/registered EA. Derived from
// config/research-20261018-xauusd-h1-bb-atr-own-close-observe/strategy.mq5
// (sha256 b4cc81fe8ca832daf50b01222caa00addcd7573607a8f5b52d8540b604f5dae7).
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
// Instrument distance unit, DECLARED and never inferred from the symbol name,
// digits, price magnitude or tick size. Pip count in ONE price unit: the
// gold-equivalent explicit default is 10 and a EURUSD invocation supplies
// 10000. Resolved once at initialization; an incompatible unit refuses.
input double InpPipsPerPriceUnit = 10.0;

// Declared unit, resolved once at initialization; zero until validated.
double g_pip_price = 0.0;
double g_min_stop = 0.0;
double g_max_stop = 0.0;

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

// Resolves the DECLARED distance unit and requires it to be GRID-COMPATIBLE:
// the pip spans at least one real tick and every derived bound lands on the
// observed grid. That is representability, NOT instrument identity: a wrong
// but grid-aligned operator config still passes and stays an explicit
// limitation. Multiplication stays where the original pip arithmetic already
// had it; both stop boundaries are DIVIDED from the declared input so
// 30/10 and 200/10 stay exactly 3.0 and 20.0.
bool Unit_Init(const double tick_size)
  {
   g_pip_price = 0.0;
   g_min_stop = 0.0;
   g_max_stop = 0.0;
   if(!Positive(InpPipsPerPriceUnit) || !Positive(tick_size))
      return false;
   const double pip = 1.0 / InpPipsPerPriceUnit;
   const double min_stop = 30.0 / InpPipsPerPriceUnit;
   const double max_stop = 200.0 / InpPipsPerPriceUnit;
   // Overflow to non-finite, underflow to subnormal/zero and a collapsed
   // band are refusals, never a silently wrong price scale.
   if(!Positive(pip) || !Positive(min_stop) || !Positive(max_stop)
      || !(min_stop < max_stop) || pip < 2.2250738585072014e-308
      || min_stop < 2.2250738585072014e-308)
      return false;
   // Tick size only VALIDATES the declaration; it never infers a unit, and a
   // pip below one real tick rounds to the ZERO grid point: refuse it first.
   if(pip < tick_size)
      return false;
   if(!OnGrid(pip, tick_size) || !OnGrid(min_stop, tick_size)
      || !OnGrid(max_stop, tick_size))
      return false;
   g_pip_price = pip;
   g_min_stop = min_stop;
   g_max_stop = max_stop;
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
   const double tp_pips = direction * (request_tp - request_entry) / g_pip_price;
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
                       sl_distance_price >= g_min_stop && sl_distance_price <= g_max_stop ? 1 : 0);
  }

// PENDING_PRICE_OBSERVER BEGIN HELPERS
// Observer-owned state only. Preterminal quotes are a lifetime SUPERSET until
// authenticated journal acceptance/removal times are joined externally.
struct PP_Row
  {
   string pp_id, pp_terminal;
   int pp_direction, pp_cross_expiry_side;
   datetime pp_placed, pp_deadline, pp_max_at, pp_min_at, pp_first_cross;
   double pp_entry, pp_placement_bid, pp_placement_ask, pp_max_ask, pp_min_bid;
   ulong pp_count, pp_uncovered, pp_invalid;
   bool pp_status_unknown;
  };
PP_Row pp_rows[66];
ulong pp_callbacks = 0, pp_valid = 0, pp_gaps = 0, pp_invalid = 0;
ulong pp_dropped = 0, pp_untracked_status = 0;
bool pp_saturated = false;
datetime pp_last_now = 0, pp_last_bar = 0;

void PP_Inc(ulong &pp_value)
  {
   if(pp_value < 9007199254740991)
      pp_value++;
   else
      pp_saturated = true;
  }

int PP_Find(const string pp_id)
  {
   for(int pp_i = 0; pp_i < 66; pp_i++)
      if(pp_rows[pp_i].pp_id == pp_id && StringLen(pp_id) > 0)
         return pp_i;
   return -1;
  }

void PP_Begin(const datetime pp_now, const datetime pp_bar)
  {
   if(!InpDiagnosticMode)
      return;
   PP_Inc(pp_callbacks);
   pp_last_now = pp_now;
   pp_last_bar = pp_bar;
  }

void PP_Start(const string pp_id, const int pp_direction, const double pp_entry,
              const datetime pp_deadline, const datetime pp_now,
              const double pp_bid, const double pp_ask)
  {
   if(!InpDiagnosticMode || PP_Find(pp_id) >= 0)
      return;
   bool pp_cached = false;
   for(int pp_i = 0; pp_i < 66; pp_i++)
      if(g_active[pp_i] == pp_id)
         pp_cached = true;
   if(pp_cached)
      for(int pp_i = 0; pp_i < 66; pp_i++)
         if(StringLen(pp_rows[pp_i].pp_id) == 0)
           {
            pp_rows[pp_i].pp_id = pp_id;
            pp_rows[pp_i].pp_direction = pp_direction;
            pp_rows[pp_i].pp_entry = pp_entry;
            pp_rows[pp_i].pp_deadline = pp_deadline;
            pp_rows[pp_i].pp_placed = pp_now;
            pp_rows[pp_i].pp_placement_bid = pp_bid;
            pp_rows[pp_i].pp_placement_ask = pp_ask;
            return;
           }
   PP_Inc(pp_dropped); // Never change strategy admission on observer exhaustion.
  }

void PP_Status(const string pp_id, const ENUM_TRADE_PENDING_STATUS pp_state)
  {
   if(!InpDiagnosticMode)
      return;
   const int pp_index = PP_Find(pp_id);
   if(pp_index < 0)
     {
      PP_Inc(pp_untracked_status); // Recovery lacks original request facts.
      return;
     }
   if(pp_state == TRADE_PENDING_UNKNOWN || pp_state == TRADE_PENDING_NEVER_RESERVED)
      pp_rows[pp_index].pp_status_unknown = true;
   else if(pp_state != TRADE_PENDING_LIVE)
      pp_rows[pp_index].pp_terminal = IntegerToString((int)pp_state);
  }

void PP_Canceled(const string pp_id)
  {
   if(!InpDiagnosticMode)
      return;
   const int pp_index = PP_Find(pp_id);
   if(pp_index >= 0)
      pp_rows[pp_index].pp_terminal = "cancel_confirmed";
  }

void PP_Emit(PP_Row &pp_row, const datetime pp_now, const bool pp_boundary_valid,
             const double pp_bid, const double pp_ask, const string pp_end)
  {
   Signal_Log(g_ctx, "bbatr_pending_price",
      StringFormat("intent_id=%s;direction=%d;entry=%.10f;requested_expiry=%I64d;"
                   "placement_at=%I64d;placement_bid=%.10f;placement_ask=%.10f;"
                   "scope=preterminal_superset;valid_quote_count=%I64u;extrema_valid=%d;"
                   "max_ask=%.10f;max_at=%I64d;min_bid=%.10f;min_at=%I64d;"
                   "first_cross=%I64d;cross_expiry_side=%d;uncovered=%I64u;invalid=%I64u;"
                   "status_unknown=%d;boundary_valid=%d;boundary_bid=%.10f;boundary_ask=%.10f;"
                   "observed_at=%I64d;disposition=%s;actual_interval_unknown=1;saturated=%d",
                   pp_row.pp_id, pp_row.pp_direction, pp_row.pp_entry, (long)pp_row.pp_deadline,
                   (long)pp_row.pp_placed, pp_row.pp_placement_bid, pp_row.pp_placement_ask,
                   pp_row.pp_count, pp_row.pp_count > 0 ? 1 : 0,
                   pp_row.pp_max_ask, (long)pp_row.pp_max_at, pp_row.pp_min_bid,
                   (long)pp_row.pp_min_at, (long)pp_row.pp_first_cross,
                   pp_row.pp_cross_expiry_side, pp_row.pp_uncovered, pp_row.pp_invalid,
                   pp_row.pp_status_unknown ? 1 : 0, pp_boundary_valid ? 1 : 0,
                   pp_bid, pp_ask, (long)pp_now, pp_end, pp_saturated ? 1 : 0));
   // Reset observer slot only, after exactly one closed/outstanding summary.
   PP_Row pp_empty = {};
   pp_row = pp_empty;
  }

void PP_NoQuote(const datetime pp_now, const bool pp_market_invalid)
  {
   if(!InpDiagnosticMode)
      return;
   PP_Inc(pp_gaps);
   if(pp_market_invalid)
      PP_Inc(pp_invalid);
   for(int pp_i = 0; pp_i < 66; pp_i++)
      if(StringLen(pp_rows[pp_i].pp_id) > 0)
        {
         PP_Inc(pp_rows[pp_i].pp_uncovered);
         if(pp_market_invalid)
            PP_Inc(pp_rows[pp_i].pp_invalid);
         if(StringLen(pp_rows[pp_i].pp_terminal) > 0)
            PP_Emit(pp_rows[pp_i], pp_now, false, 0.0, 0.0, pp_rows[pp_i].pp_terminal);
        }
  }

void PP_Sample(PP_Row &pp_row, const datetime pp_now,
               const double pp_bid, const double pp_ask)
  {
   if(pp_row.pp_count == 0 || pp_ask > pp_row.pp_max_ask)
     {
      pp_row.pp_max_ask = pp_ask;
      pp_row.pp_max_at = pp_now;
     }
   if(pp_row.pp_count == 0 || pp_bid < pp_row.pp_min_bid)
     {
      pp_row.pp_min_bid = pp_bid;
      pp_row.pp_min_at = pp_now;
     }
   if(pp_row.pp_first_cross == 0
      && (pp_row.pp_direction > 0 ? pp_ask >= pp_row.pp_entry : pp_bid <= pp_row.pp_entry))
     {
      pp_row.pp_first_cross = pp_now;
      pp_row.pp_cross_expiry_side = pp_now < pp_row.pp_deadline ? -1
                                   : (pp_now == pp_row.pp_deadline ? 0 : 1);
     }
   PP_Inc(pp_row.pp_count);
  }

void PP_Quote(const datetime pp_now, const double pp_bid, const double pp_ask)
  {
   if(!InpDiagnosticMode)
      return;
   if(!MathIsValidNumber(pp_bid) || !MathIsValidNumber(pp_ask)
      || pp_bid <= 0.0 || pp_ask < pp_bid || pp_now <= 0)
     {
      PP_NoQuote(pp_now, true);
      return;
     }
   PP_Inc(pp_valid);
   for(int pp_i = 0; pp_i < 66; pp_i++)
      if(StringLen(pp_rows[pp_i].pp_id) > 0)
        {
         // First observed terminal quote may be POST actual removal. Keep it
         // separate, including its timestamp, never in preterminal extrema.
         if(StringLen(pp_rows[pp_i].pp_terminal) > 0)
            PP_Emit(pp_rows[pp_i], pp_now, true, pp_bid, pp_ask, pp_rows[pp_i].pp_terminal);
         else
            PP_Sample(pp_rows[pp_i], pp_now, pp_bid, pp_ask);
        }
  }

void PP_End(const int pp_reason)
  {
   if(!InpDiagnosticMode)
      return;
   for(int pp_i = 0; pp_i < 66; pp_i++)
      if(StringLen(pp_rows[pp_i].pp_id) > 0)
         PP_Emit(pp_rows[pp_i], pp_last_now, false, 0.0, 0.0, "outstanding_unknown");
   Signal_Log(g_ctx, "bbatr_price_coverage",
      StringFormat("callbacks=%I64u;valid=%I64u;gaps=%I64u;invalid=%I64u;dropped=%I64u;"
                   "untracked_status=%I64u;saturated=%d;last_callback_now=%I64d;"
                   "last_callback_bar=%I64d;deinit_reason=%d;actual_end_unknown=1",
                   pp_callbacks, pp_valid, pp_gaps, pp_invalid, pp_dropped,
                   pp_untracked_status, pp_saturated ? 1 : 0,
                   (long)pp_last_now, (long)pp_last_bar, pp_reason));
  }
// PENDING_PRICE_OBSERVER END HELPERS
// OWN_CLOSE_OBSERVER BEGIN HELPERS
// Observer-local hints are not close proof. Only checked positive history is.
datetime oc_bar = 0, oc_high_now = 0;
bool oc_frame_valid = false;
bool oc_positive = false, oc_hint = false, oc_close_attempt = false;
bool oc_emit_attempted = false, oc_saturated = false;
int oc_queries = 0, oc_previous_count = 0;
ulong oc_ids[2], oc_tickets[2], oc_stage_ids[2], oc_stage_tickets[2];
double oc_volumes[2], oc_stage_volumes[2];

void OC_Begin(const datetime oc_current_bar, const datetime oc_now)
  {
   oc_frame_valid = false;
   oc_close_attempt = false;
   // Reject stale/future or regressing frames before touching retained authority.
   // Equal-time callbacks are valid; rejected frames cannot raise highwater.
   if(oc_now <= 0 || oc_current_bar <= 0 || oc_now < oc_current_bar
      || oc_now - oc_current_bar >= 3600
      || oc_current_bar < oc_bar || oc_now < oc_high_now)
      return;
   oc_frame_valid = true;
   oc_high_now = oc_now;
   if(oc_bar != oc_current_bar)
     {
      oc_bar = oc_current_bar;
      oc_positive = false;
      oc_queries = 0;
      oc_emit_attempted = false;
      oc_saturated = false;
      oc_hint = true; // One seed, never one query per otherwise unchanged tick.
     }
  }

void OC_Stage(const int oc_index, const ulong oc_id, const ulong oc_ticket,
              const double oc_volume)
  {
   if(!oc_frame_valid)
      return;
   oc_stage_ids[oc_index] = oc_id;
   oc_stage_tickets[oc_index] = oc_ticket;
   oc_stage_volumes[oc_index] = oc_volume;
  }

void OC_Commit(const int oc_count)
  {
   if(!oc_frame_valid)
      return;
   // Match identities, not enumeration order or net count. Commit only after
   // the entire existing validated snapshot loop, never from a partial pass.
   for(int oc_i = 0; oc_i < oc_previous_count; oc_i++)
     {
      bool oc_found = false;
      for(int oc_j = 0; oc_j < oc_count; oc_j++)
         if(oc_ids[oc_i] == oc_stage_ids[oc_j]
            && oc_tickets[oc_i] == oc_stage_tickets[oc_j])
           {
            oc_found = true;
            if(oc_stage_volumes[oc_j] < oc_volumes[oc_i])
               oc_hint = true;
           }
      if(!oc_found)
         oc_hint = true;
     }
   oc_previous_count = oc_count;
   for(int oc_i = 0; oc_i < oc_count; oc_i++)
     {
      oc_ids[oc_i] = oc_stage_ids[oc_i];
      oc_tickets[oc_i] = oc_stage_tickets[oc_i];
      oc_volumes[oc_i] = oc_stage_volumes[oc_i];
     }
  }

void OC_Attempt()
  {
   if(!oc_frame_valid)
      return;
   oc_close_attempt = true; // Even false/unknown ACK suppresses this callback.
   oc_hint = true;
  }

void OC_Learn(const bool oc_checked_positive)
  {
   if(!oc_frame_valid)
      return;
   if(oc_checked_positive)
      oc_positive = true; // False is never cached across a later close.
  }

void OC_Friday(const datetime oc_record_bar, const int oc_own)
  {
   // Same frequency and pre-management exit=0; omit UNKNOWN close predicate.
   Signal_Log(g_ctx, "SIGNAL_EVAL",
      StringFormat("bar_time=%s;shift=1;signal=none;own_count=%d;max_positions=%d;lot=0.00000000;"
                   "exit=0;phase=1;direction=0;eligible=0;geometry_ok=1;friday_block=1",
                   TimeToString(oc_record_bar, TIME_DATE | TIME_SECONDS), oc_own, InpMaxPositions)
      + (oc_frame_valid && oc_bar == oc_record_bar && oc_positive ? ";close_in_bar=1" : ""));
  }

void OC_Emit(const int oc_own, const bool oc_friday)
  {
   if(!oc_frame_valid)
      return;
   Signal_Log(g_ctx, "SIGNAL_EVAL",
      StringFormat("bar_time=%s;shift=1;signal=none;own_count=%d;max_positions=%d;lot=0;"
                   "exit=0;phase=1;direction=0;eligible=0;geometry_ok=1;"
                   "friday_block=%d;close_in_bar=1",
                   TimeToString(oc_bar, TIME_DATE | TIME_SECONDS), oc_own,
                   InpMaxPositions, oc_friday ? 1 : 0));
  }

void OC_NoEntry(const datetime oc_now, const bool oc_friday)
  {
   if(!oc_frame_valid)
      return;
   if(!InpDiagnosticMode)
      return;
   // Called only after original management on paths guaranteed to return.
   // Extra checked reads can reset native selection/error state: source
   // isolation is not a claim of runtime noninterference or atomic evidence.
   if(!oc_positive && oc_hint)
     {
      oc_hint = false;
      if(oc_queries < 4)
        {
         oc_queries++;
         bool oc_closed = false;
         if(Trade_ReadOwnCloseBetween(g_ctx, oc_bar, oc_now, oc_closed) && oc_closed)
            oc_positive = true;
        }
      else if(!oc_saturated)
        {
         oc_saturated = true;
         Signal_Log(g_ctx, "bbatr_own_close", "query_cap=4;unknown=1");
        }
     }
   if(!oc_positive || oc_close_attempt || oc_emit_attempted)
      return;
   oc_emit_attempted = true; // Failed book proof cannot retry on millions of ticks.
   int oc_own = 0, oc_pending = 0;
   if(!Trade_ReadOwnBook(g_ctx, oc_own, oc_pending))
      return;
   OC_Emit(oc_own, oc_friday);
  }
// OWN_CLOSE_OBSERVER END HELPERS
int OnInit()
  {
   for(int i = 0; i < ArraySize(g_active); i++)
      g_active[i] = "";
   // Freeze explicit reference inputs; only predeclared PT selection may vary.
   if(_Period != PERIOD_H1 || InpMaxPositions != 2
      || InpRiskPerTrade != 50.0 || bb_period != 195 || bb_deviation != 2.0
      || atr_period != 25 || entry_multiplier != 1.5 || sl_atr_multiplier != 3.1
      || breakeven_pips != 25 || trailing_pips != 35 || pending_valid_bars != 32
      || profit_target_pips < 30 || profit_target_pips > 200
      || (profit_target_pips - 30) % 10 != 0)
      return INIT_FAILED;
   // Fail closed BEFORE the declared unit reaches any stop, target or log.
   double tick_size = 0.0;
   if(!SymbolInfoDouble(_Symbol, SYMBOL_TRADE_TICK_SIZE, tick_size)
      || !Unit_Init(tick_size))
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
// PENDING_PRICE_OBSERVER BEGIN DEINIT
   PP_End(reason);
// PENDING_PRICE_OBSERVER END DEINIT
   if(g_bands_handle != INVALID_HANDLE)
      IndicatorRelease(g_bands_handle);
   if(g_atr_handle != INVALID_HANDLE)
      IndicatorRelease(g_atr_handle);
  }

void OnTick()
  {
   const datetime now = TimeCurrent();
   const datetime bar = iTime(_Symbol, PERIOD_H1, 0);
// PENDING_PRICE_OBSERVER BEGIN CALLBACK
   PP_Begin(now, bar);
// PENDING_PRICE_OBSERVER END CALLBACK
// OWN_CLOSE_OBSERVER BEGIN BAR
   OC_Begin(bar, now);
// OWN_CLOSE_OBSERVER END BAR
   MqlDateTime clock;
   if(now <= 0 || bar <= 0 || now < bar || !TimeToStruct(now, clock))
     {
      Diagnostic("clock_or_bar_unavailable");
// PENDING_PRICE_OBSERVER BEGIN CLOCK_GAP
      PP_NoQuote(now, false);
// PENDING_PRICE_OBSERVER END CLOCK_GAP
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
// PENDING_PRICE_OBSERVER BEGIN STATUS
      PP_Status(g_active[i], state);
// PENDING_PRICE_OBSERVER END STATUS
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
// PENDING_PRICE_OBSERVER BEGIN CANCELED
               PP_Canceled(g_active[i]);
// PENDING_PRICE_OBSERVER END CANCELED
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
// PENDING_PRICE_OBSERVER BEGIN BOOK_GAP
      PP_NoQuote(now, false);
// PENDING_PRICE_OBSERVER END BOOK_GAP
      return;
     }
   if(pending != live)
     {
      g_uncertain = true;
      Diagnostic("unresolved_own_pending");
     }

   // Emit the blocked entry decision BEFORE any position release on this tick.
   if(friday_block)
      OC_Friday(bar, own);

   // Snapshot tickets before mutations; transient enumeration indices are not IDs.
   ulong tickets[2];
   if(own > 2)
     {
      g_uncertain = true;
      Diagnostic("unexpected_owned_capacity");
// PENDING_PRICE_OBSERVER BEGIN CAPACITY_GAP
      PP_NoQuote(now, false);
// PENDING_PRICE_OBSERVER END CAPACITY_GAP
      return;
     }
   for(int i = 0; i < own; i++)
     {
      STradeStopSnapshot snapshot;
      if(!Trade_ReadOwnStopAt(g_ctx, i, snapshot))
        {
         Diagnostic("owned_snapshot_uncertain");
// PENDING_PRICE_OBSERVER BEGIN SNAPSHOT_GAP
         PP_NoQuote(now, false);
// PENDING_PRICE_OBSERVER END SNAPSHOT_GAP
         return;
        }
      tickets[i] = snapshot.ticket;
      if(i > 0 && tickets[i] == tickets[0])
        {
         Diagnostic("owned_snapshot_changed");
// PENDING_PRICE_OBSERVER BEGIN DUPLICATE_GAP
         PP_NoQuote(now, false);
// PENDING_PRICE_OBSERVER END DUPLICATE_GAP
         return;
        }
// OWN_CLOSE_OBSERVER BEGIN SNAPSHOT_ROW
      OC_Stage(i, snapshot.identifier, snapshot.ticket, snapshot.volume);
// OWN_CLOSE_OBSERVER END SNAPSHOT_ROW
     }
// OWN_CLOSE_OBSERVER BEGIN SNAPSHOT_COMMIT
   OC_Commit(own);
// OWN_CLOSE_OBSERVER END SNAPSHOT_COMMIT

   double tick_size = 0.0;
   MqlTick quote;
   const bool market_ok = SymbolInfoDouble(_Symbol, SYMBOL_TRADE_TICK_SIZE, tick_size)
                          && Positive(tick_size) && SymbolInfoTick(_Symbol, quote)
                          && Positive(quote.bid) && Positive(quote.ask) && quote.ask >= quote.bid;
// PENDING_PRICE_OBSERVER BEGIN QUOTE
   if(market_ok)
      PP_Quote(now, quote.bid, quote.ask);
   else
      PP_NoQuote(now, true);
// PENDING_PRICE_OBSERVER END QUOTE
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
// OWN_CLOSE_OBSERVER BEGIN CLOSE_ATTEMPT
         OC_Attempt();
// OWN_CLOSE_OBSERVER END CLOSE_ATTEMPT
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
      if(profit >= breakeven_pips * g_pip_price)
         target = buy ? MathMax(target, position.opened) : MathMin(target, position.opened);
      if(profit >= trailing_pips * g_pip_price)
        {
         const double trail = buy ? price - trailing_pips * g_pip_price : price + trailing_pips * g_pip_price;
         target = buy ? MathMax(target, trail) : MathMin(target, trail);
        }
      if(OnGrid(target, tick_size) && (buy ? target > position.sl : target < position.sl))
        {
         if(!Trade_TightenOwnStopByTicket(g_ctx, tickets[i], target))
            Diagnostic("stop_tighten_refused_or_unconfirmed");
        }
     }

// OWN_CLOSE_OBSERVER BEGIN NO_ENTRY
   if(friday_block || !new_bar)
      OC_NoEntry(now, friday_block);
// OWN_CLOSE_OBSERVER END NO_ENTRY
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
// OWN_CLOSE_OBSERVER BEGIN CORE_HISTORY
   OC_Learn(close_in_bar);
// OWN_CLOSE_OBSERVER END CORE_HISTORY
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
   if(geometry_ok && !(distance >= g_min_stop && distance <= g_max_stop))
     {
      // Preserve the unchanged no-entry guard; expose its checked proposed
      // geometry so an out-of-band ATR distance is testable, never clamped.
      for(int side = 0; side < 2; side++)
        {
         const int direction = side == 0 ? 1 : -1;
         const double proposed_entry = open + direction * offset;
         const double proposed_sl = proposed_entry - direction * distance;
         const double proposed_tp = proposed_entry + direction * profit_target_pips * g_pip_price;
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
      tp[side] = entry[side] + direction * profit_target_pips * g_pip_price;
      const double final_distance = direction * (entry[side] - sl[side]);
      if(!OnGrid(entry[side], tick_size) || !OnGrid(sl[side], tick_size)
         || !OnGrid(tp[side], tick_size) || !Positive(final_distance)
         || !(final_distance >= g_min_stop && final_distance <= g_max_stop))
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
// PENDING_PRICE_OBSERVER BEGIN PLACEMENT
      if(accepted && state == TRADE_PENDING_LIVE && market_ok)
         PP_Start(id, direction, entry[side], deadline, now, quote.bid, quote.ask);
// PENDING_PRICE_OBSERVER END PLACEMENT
      // A definitive refusal/NEVER_RESERVED does not fabricate acceptance.
      // Uncertain dispatch blocks even the independent next request.
      if(g_uncertain || Trade_IsBlocked())
         return;
     }
  }
