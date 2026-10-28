//+------------------------------------------------------------------+
//| Gold Mine revision 2 -- reusable Bollinger/Stochastic mean-      |
//| reversion EA. Strategy library name: Gold Mine.                  |
//|                                                                  |
//| Authored for mission 20261021-xauusd-h1-gold-mine-r2-001 from    |
//| the explicitly approved Gold Mine revision 2 interpretation. It  |
//| derives from the preserved revision-1 dependency-corrected       |
//| artifact (config/research-gold-mine-h1-r1-dependencies/, SHA     |
//| e9a8c53249e89fd847f03ff4ac906f43793a244624f3310678be2f1d5cd2425  |
//| 0) by ONE approved change only: target normalization. No other   |
//| logic, gate or parameter differs.                                |
//|                                                                  |
//| Instrument-portable by construction: the traded symbol is the    |
//| chart symbol at runtime and the evaluation timeframe is the      |
//| chart/tester timeframe (PERIOD_CURRENT semantics, bound through  |
//| Context_Init). No symbol name, price magnitude, pip or digit     |
//| convention, or date window is declared or inferred anywhere in   |
//| this file; run windows live in the campaign configuration only.  |
//| The kernel input contract reserves the native input namespace,   |
//| so the timeframe is configured through the chart/tester binding, |
//| never through a source constant.                                 |
//|                                                                  |
//| Approved behavior (revision 2):                                  |
//|   - Bollinger(bb_period, bb_deviation, applied to CLOSE);        |
//|     Stochastic(stoch_k, stoch_d, stoch_smoothing, MODE_SMA,      |
//|     STO_LOWHIGH).                                                |
//|   - Evaluate once per bar, on the first tick that sees a new     |
//|     bar, reading only CLOSED data (shift 1 versus shift 2).      |
//|   - Long: closed bullish candle whose low touches or crosses the |
//|     shift-1 lower band; %K and %D both below 20 and both rising  |
//|     versus shift 2. Short: mirrored -- bearish candle, high      |
//|     touches the shift-1 upper band, %K and %D both above 80 and  |
//|     both falling.                                                |
//|   - Market execution only, at the executable Ask (long) or Bid   |
//|     (short), through the checked kernel wrappers consumed        |
//|     directly in OnTick. Target: the shift-1 middle band value is |
//|     NORMALIZED to a valid runtime broker tick-grid price TOWARD  |
//|     the entry (long: floor, short: ceil). An already on-grid     |
//|     middle band passes through EXACTLY (representation tolerance |
//|     tick*1e-8, never a gratuitous full-tick shift); any other    |
//|     adjustment moves the target by strictly less than one tick.  |
//|     Non-finite, non-positive or unrepresentable values refuse    |
//|     the entry. The target-ahead and reward/stop-distance ratio   |
//|     at least min_reward_risk conditions are then evaluated on    |
//|     the NORMALIZED target. Stop: one tick size beyond the signal |
//|     candle low (long) or high (short), expressed outward on the  |
//|     observed tick grid -- UNCHANGED by normalization.            |
//|   - Enter only when the normalized target is ahead of the        |
//|     executable price and the reward distance is at least         |
//|     min_reward_risk times the stop distance.                     |
//|   - At most one own position and no own pending exposure; fixed  |
//|     cash-risk sizing; refuse (never clamp up) when the minimum   |
//|     tradeable lot would exceed the declared cash risk.           |
//|   - No trailing, no early exit, no stop loosening, no OCO, no    |
//|     order retry, no later-bar indicator fetch. Positions leave   |
//|     only through their broker stop or target. This EA never      |
//|     calls a close wrapper and emits NO exit key: it makes no     |
//|     claim about whether a broker release has occurred, and the   |
//|     absence of an exit key is evidence for neither side.         |
//|                                                                  |
//| Risk disclosure: the declared cash risk bounds the PROJECTED     |
//| initial price-stop risk only. Gap, slippage and cost effects are |
//| not capped by it, and it is not a realized-loss ceiling.         |
//+------------------------------------------------------------------+
// RTB_DEPENDENCY bb_middle PERIOD_H1 g_bands_handle 0 1 32
// RTB_DEPENDENCY bb_upper PERIOD_H1 g_bands_handle 1 1 32
// RTB_DEPENDENCY bb_lower PERIOD_H1 g_bands_handle 2 1 32
// RTB_DEPENDENCY stoch_k_closed PERIOD_H1 g_stoch_handle 0 1 32
// RTB_DEPENDENCY stoch_k_prev PERIOD_H1 g_stoch_handle 0 2 32
// RTB_DEPENDENCY stoch_d_closed PERIOD_H1 g_stoch_handle 1 1 32
// RTB_DEPENDENCY stoch_d_prev PERIOD_H1 g_stoch_handle 1 2 32
#include "../Include/RTB/StrategyContext.mqh"
#include "../Include/RTB/PositionOwnership.mqh"
#include "../Include/RTB/RiskSizing.mqh"
#include "../Include/RTB/TradeManagement.mqh"
#include "../Include/RTB/SignalLogger.mqh"

// Reserved kernel inputs (exact kernel contract).
input long   InpMagicNumber    = 20261021; // Native identity, overlaid at dispatch; never a source constant.
input int    InpMaxPositions   = 1;        // Approved contract: at most one own position.
input double InpFixedLot        = 0.0;      // Unused: sizing mode is fixed_cash_risk.
input double InpRiskPerTrade    = 50.0;     // USD projected price-stop risk per operation (this run's fixed value).
input bool   InpDiagnosticMode = false;

// Design parameters: the exact six approved names. bb_period carries
// the declared 19..21 sensitivity bound; the approved base 20 stays
// the default and is never changed by a sensitivity dispatch.
input int    bb_period       = 20;   // declared 19..21, non-optimizable
input double bb_deviation    = 2.0;  // approved base
input int    stoch_k         = 5;    // approved base
input int    stoch_d         = 3;    // approved base
input int    stoch_smoothing = 3;    // approved base
input double min_reward_risk = 3.0;  // approved minimum reward/stop-distance ratio

const double KLowZone      = 20.0;
const double KHighZone     = 80.0;

SStrategyContext g_ctx;
int  g_bands_handle = INVALID_HANDLE;
int  g_stoch_handle = INVALID_HANDLE;
int  g_warmup_bars  = 0;

// The evaluation state actually observed on one closed bar. Every field
// is emitted as its own numeric SIGNAL_EVAL condition key; unavailable
// data leaves the flag false rather than inventing a reading.
struct BarEval
  {
   bool warmup_ok;
   bool data_ok;
   bool book_ok;
   bool flat_ok;
   bool candle_bull;
   bool candle_bear;
   bool low_band_touch;
   bool high_band_touch;
   bool k_low_zone;
   bool d_low_zone;
   bool k_high_zone;
   bool d_high_zone;
   bool k_rising;
   bool k_falling;
   bool d_rising;
   bool d_falling;
   bool long_setup;
   bool short_setup;
   bool geometry_ok;
   bool target_ahead;
   bool raw_target_grid_ok;
   bool target_grid_ok;
   bool reward_risk_ok;
   bool lot_positive;
   bool gate_open;
   double k1;
   double d1;
   double rr_ratio;
   double tp_raw;
   double tp_normalized;
   double target_adjustment;
  };

void ResetEval(BarEval &e)
  {
   e.warmup_ok = false;
   e.data_ok = false;
   e.book_ok = false;
   e.flat_ok = false;
   e.candle_bull = false;
   e.candle_bear = false;
   e.low_band_touch = false;
   e.high_band_touch = false;
   e.k_low_zone = false;
   e.d_low_zone = false;
   e.k_high_zone = false;
   e.d_high_zone = false;
   e.k_rising = false;
   e.k_falling = false;
   e.d_rising = false;
   e.d_falling = false;
   e.long_setup = false;
   e.short_setup = false;
   e.geometry_ok = false;
   e.target_ahead = false;
   e.raw_target_grid_ok = false;
   e.target_grid_ok = false;
   e.reward_risk_ok = false;
   e.lot_positive = false;
   e.gate_open = false;
   e.k1 = 0.0;
   e.d1 = 0.0;
   e.rr_ratio = 0.0;
   e.tp_raw = 0.0;
   e.tp_normalized = 0.0;
   e.target_adjustment = 0.0;
  }

bool Positive(const double value)
  {
   return MathIsValidNumber(value) && value > 0.0 && value != EMPTY_VALUE;
  }

// Representability only: true when the price lands on the observed tick
// grid within a tiny representation tolerance. Never a price policy and
// never a substitute for a digits or pip convention.
bool OnGrid(const double price, const double tick_size)
  {
   if(!Positive(price) || !Positive(tick_size))
      return false;
   const double scaled = price / tick_size;
   if(!MathIsValidNumber(scaled) || scaled >= 9007199254740992.0)
      return false;
   return MathAbs(price - MathRound(scaled) * tick_size) <= tick_size * 1e-8;
  }

// Outward rounding used ONLY to express the one-tick stop offset on the
// observed grid. It refuses rather than clamps when representability
// fails, and it never moves an entry or a target.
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

// Approved revision-2 target normalization. Normalizes the measured
// shift-1 middle band TOWARD the entry onto the runtime broker's own
// tick grid: a long target is floored (the normalized target can only
// be at or below the measured value), a short target is ceiled (at or
// above). A middle band that already lands on the grid -- including
// float representation noise within tick_size*1e-8 -- passes through
// EXACTLY, never shifted a gratuitous full tick. Any other adjustment
// moves the target by strictly less than one tick. Non-finite,
// non-positive or unrepresentable inputs refuse (false) instead of
// clamping; the result is rechecked against OnGrid before it is
// accepted. This is the ONLY approved change from revision 1: the stop,
// the stop distance, the risk sizing and every other gate are
// untouched.
bool NormalizeTargetTowardEntry(const double price, const double tick_size,
                                const bool is_long, double &result)
  {
   result = 0.0;
   if(!Positive(price) || !Positive(tick_size))
      return false;
   const double scaled = price / tick_size;
   if(!MathIsValidNumber(scaled) || scaled >= 9007199254740992.0)
      return false;
   const double tolerance = tick_size * 1e-8;
   const double nearest = MathRound(scaled) * tick_size;
   const bool already_on_grid = MathAbs(price - nearest) <= tolerance;
   const double candidate = already_on_grid ? nearest
                           : (is_long ? MathFloor(scaled) : MathCeil(scaled)) * tick_size;
   if(!Positive(candidate) || !OnGrid(candidate, tick_size))
      return false;
   const double movement = is_long ? price - candidate : candidate - price;
   if(!MathIsValidNumber(movement)
      || movement < -tolerance || movement > tick_size + tolerance)
      return false;
   result = candidate;
   return true;
  }

// First-occurrence-per-reason diagnostic, mirroring the audited exemplar
// discipline: bounded, honest, and never a fabricated event count.
string g_diagnostic_seen[32];

void State(const string reason)
  {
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
   Signal_Log(g_ctx, "goldmine_state", "reason=" + reason + ";first_only=1");
  }

// The one SIGNAL_EVAL record per evaluated bar. direction/eligible name
// the ACTUAL entry decision; every condition key is a flag the record
// really observed. lot is the sized volume on an eligible decision and
// 0 otherwise. The TP fields report the normalization honestly:
// raw_target_grid_ok says whether the measured middle band was already
// on the grid, tp_raw/tp_normalized carry both price levels, and
// target_adjustment is the signed movement (normalized minus raw,
// toward the entry for the chosen direction). NO exit key is emitted:
// this EA never calls a close wrapper, so it never asserts whether a
// broker release has occurred.
void EmitEvaluation(const datetime bar, const int direction, const bool eligible,
                    const double lot, const BarEval &e, const int own)
  {
   string label = "none";
   if(eligible)
      label = direction > 0 ? "long" : "short";
   Signal_Log(g_ctx, "SIGNAL_EVAL",
      StringFormat("bar_time=%s;shift=1;signal=%s;own_count=%d;max_positions=%d;lot=%.8f;"
                   "warmup_ok=%d;data_ok=%d;book_ok=%d;flat_ok=%d;"
                   "candle_bull=%d;candle_bear=%d;low_band_touch=%d;high_band_touch=%d;"
                   "k_low_zone=%d;d_low_zone=%d;k_high_zone=%d;d_high_zone=%d;"
                   "k_rising=%d;k_falling=%d;d_rising=%d;d_falling=%d;"
                   "long_setup=%d;short_setup=%d;geometry_ok=%d;target_ahead=%d;"
                   "raw_target_grid_ok=%d;tp_raw=%.10f;tp_normalized=%.10f;"
                   "target_adjustment=%.10f;"
                   "target_grid_ok=%d;reward_risk_ok=%d;lot_positive=%d;gate_open=%d;"
                   "rr_ratio=%.8f;k1=%.8f;d1=%.8f",
                   TimeToString(bar, TIME_DATE | TIME_SECONDS), label, own,
                   InpMaxPositions, lot,
                   e.warmup_ok ? 1 : 0, e.data_ok ? 1 : 0, e.book_ok ? 1 : 0,
                   e.flat_ok ? 1 : 0, e.candle_bull ? 1 : 0, e.candle_bear ? 1 : 0,
                   e.low_band_touch ? 1 : 0, e.high_band_touch ? 1 : 0,
                   e.k_low_zone ? 1 : 0, e.d_low_zone ? 1 : 0,
                   e.k_high_zone ? 1 : 0, e.d_high_zone ? 1 : 0,
                   e.k_rising ? 1 : 0, e.k_falling ? 1 : 0,
                   e.d_rising ? 1 : 0, e.d_falling ? 1 : 0,
                   e.long_setup ? 1 : 0, e.short_setup ? 1 : 0,
                   e.geometry_ok ? 1 : 0, e.target_ahead ? 1 : 0,
                   e.raw_target_grid_ok ? 1 : 0, e.tp_raw, e.tp_normalized,
                   e.target_adjustment,
                   e.target_grid_ok ? 1 : 0, e.reward_risk_ok ? 1 : 0,
                   e.lot_positive ? 1 : 0,
                   e.gate_open ? 1 : 0, e.rr_ratio, e.k1, e.d1));
  }

// Closed-bar reads only: Bollinger middle/upper/lower and Stochastic
// %K/%D at shifts 1 and 2, plus the shift-1 candle. Each value is its
// own count-1 CopyBuffer, so no ordering convention can misalign a
// shift. Any failed read refuses the whole evaluation.
bool ReadEvaluationData(const double middle1, const double upper1, const double lower1,
                        const double open1, const double close1, const double low1,
                        const double high1, const double k1, const double k2,
                        const double d1, const double d2)
  {
   if(!Positive(middle1) || !Positive(upper1) || !Positive(lower1) || !(upper1 > lower1))
      return false;
   if(!Positive(open1) || !Positive(close1) || !Positive(low1) || !Positive(high1))
      return false;
   if(!MathIsValidNumber(k1) || !MathIsValidNumber(k2)
      || !MathIsValidNumber(d1) || !MathIsValidNumber(d2))
      return false;
   if(k1 == EMPTY_VALUE || k2 == EMPTY_VALUE || d1 == EMPTY_VALUE || d2 == EMPTY_VALUE)
      return false;
   return true;
  }

string RefusalReason(const BarEval &e, const bool flat_ok)
  {
   if(!flat_ok)
      return "position_or_pending_open";
   if(!e.geometry_ok)
      return "geometry_unavailable";
   if(!e.target_ahead)
      return "target_not_ahead";
   if(!e.target_grid_ok)
      return "target_not_representable";
   if(!e.reward_risk_ok)
      return "reward_risk_refused";
   if(!e.lot_positive)
      return "risk_lot_refused";
   return "trade_gate_blocked";
  }

int OnInit()
  {
   for(int i = 0; i < 32; i++)
      g_diagnostic_seen[i] = "";
   if(InpMaxPositions != 1)
      return INIT_FAILED; // approved contract: at most one own position
   if(!Positive(InpRiskPerTrade) || !Positive(min_reward_risk))
      return INIT_FAILED;
   if(bb_period < 19 || bb_period > 21)
      return INIT_FAILED; // declared sensitivity bound; base 20 stays the default
   if(bb_deviation != 2.0 || stoch_k != 5 || stoch_d != 3 || stoch_smoothing != 3)
      return INIT_FAILED; // approved base parameters, never silently retuned
   // Mechanical warmup from declared lookbacks only (31 at the approved
   // base: 20 + 5 + 3 + 3); no data-dependent choice, no holdout leak.
   g_warmup_bars = bb_period + stoch_k + stoch_d + stoch_smoothing;
   // PERIOD_CURRENT semantics: bind the concrete chart/tester timeframe.
   const ENUM_TIMEFRAMES tf = (ENUM_TIMEFRAMES)_Period;
   if(!Context_Init(g_ctx, InpMagicNumber, _Symbol, tf, InpMaxPositions, InpDiagnosticMode))
      return INIT_FAILED;
   g_bands_handle = iBands(_Symbol, tf, bb_period, 0, bb_deviation, PRICE_CLOSE);
   g_stoch_handle = iStochastic(_Symbol, tf, stoch_k, stoch_d, stoch_smoothing,
                                MODE_SMA, STO_LOWHIGH);
   if(g_bands_handle == INVALID_HANDLE || g_stoch_handle == INVALID_HANDLE)
      return INIT_FAILED;
   // Seed the closed-bar gate so the bar already open at initialization
   // is never backfilled: the first evaluation is the first genuinely
   // new bar. A history-not-ready seed simply defers to the next tick.
   Context_IsNewBar(g_ctx);
   return INIT_SUCCEEDED;
  }

void OnDeinit(const int reason)
  {
   if(g_bands_handle != INVALID_HANDLE)
      IndicatorRelease(g_bands_handle);
   if(g_stoch_handle != INVALID_HANDLE)
      IndicatorRelease(g_stoch_handle);
  }

void OnTick()
  {
   if(!Context_IsNewBar(g_ctx))
      return; // evaluate exactly once, on the first tick of a new bar
   const datetime bar = iTime(g_ctx.symbol, g_ctx.tf, 0);
   if(bar <= 0)
      return;

   int own = 0;
   int pending = 0;
   if(!Trade_ReadOwnBook(g_ctx, own, pending))
     {
      State("book_uncertain_no_evaluation");
      return; // a failed book read is never flat proof and never an entry
     }
   const bool flat_ok = (own == 0 && pending == 0);

   BarEval e;
   ResetEval(e);
   e.book_ok = true;
   e.flat_ok = flat_ok;

   e.warmup_ok = Bars(g_ctx.symbol, g_ctx.tf) >= g_warmup_bars + 2
                 && BarsCalculated(g_bands_handle) >= g_warmup_bars
                 && BarsCalculated(g_stoch_handle) >= g_warmup_bars;
   if(!e.warmup_ok)
     {
      EmitEvaluation(bar, 0, false, 0.0, e, own);
      State("warmup_pending");
      return;
     }

   double bands_mid[1], bands_up[1], bands_low[1];
   double k1_buf[1], k2_buf[1], d1_buf[1], d2_buf[1];
   const double middle1 = (CopyBuffer(g_bands_handle, 0, 1, 1, bands_mid) == 1) ? bands_mid[0] : 0.0;
   const double upper1  = (CopyBuffer(g_bands_handle, 1, 1, 1, bands_up) == 1) ? bands_up[0] : 0.0;
   const double lower1  = (CopyBuffer(g_bands_handle, 2, 1, 1, bands_low) == 1) ? bands_low[0] : 0.0;
   const double k1 = (CopyBuffer(g_stoch_handle, 0, 1, 1, k1_buf) == 1) ? k1_buf[0] : EMPTY_VALUE;
   const double k2 = (CopyBuffer(g_stoch_handle, 0, 2, 1, k2_buf) == 1) ? k2_buf[0] : EMPTY_VALUE;
   const double d1 = (CopyBuffer(g_stoch_handle, 1, 1, 1, d1_buf) == 1) ? d1_buf[0] : EMPTY_VALUE;
   const double d2 = (CopyBuffer(g_stoch_handle, 1, 2, 1, d2_buf) == 1) ? d2_buf[0] : EMPTY_VALUE;
   const double open1  = iOpen(g_ctx.symbol, g_ctx.tf, 1);
   const double close1 = iClose(g_ctx.symbol, g_ctx.tf, 1);
   const double low1   = iLow(g_ctx.symbol, g_ctx.tf, 1);
   const double high1  = iHigh(g_ctx.symbol, g_ctx.tf, 1);

   if(!ReadEvaluationData(middle1, upper1, lower1, open1, close1, low1, high1, k1, k2, d1, d2))
     {
      EmitEvaluation(bar, 0, false, 0.0, e, own);
      State("indicator_data_unavailable");
      return;
     }
   e.data_ok = true;
   e.k1 = k1;
   e.d1 = d1;

   e.candle_bull = close1 > open1;
   e.candle_bear = close1 < open1;
   e.low_band_touch = low1 <= lower1;
   e.high_band_touch = high1 >= upper1;
   e.k_low_zone = k1 < KLowZone;
   e.d_low_zone = d1 < KLowZone;
   e.k_high_zone = k1 > KHighZone;
   e.d_high_zone = d1 > KHighZone;
   e.k_rising = k1 > k2;
   e.k_falling = k1 < k2;
   e.d_rising = d1 > d2;
   e.d_falling = d1 < d2;
   e.long_setup = e.candle_bull && e.low_band_touch && e.k_low_zone && e.d_low_zone
                  && e.k_rising && e.d_rising;
   e.short_setup = e.candle_bear && e.high_band_touch && e.k_high_zone && e.d_high_zone
                   && e.k_falling && e.d_falling;

   int direction = 0;
   if(e.long_setup && !e.short_setup)
      direction = 1;
   else if(e.short_setup && !e.long_setup)
      direction = -1;
   else if(e.long_setup && e.short_setup)
     {
      EmitEvaluation(bar, 0, false, 0.0, e, own);
      State("contradictory_setup_no_entry");
      return;
     }
   if(direction == 0)
     {
      EmitEvaluation(bar, 0, false, 0.0, e, own);
      return;
     }

   // Entry geometry from the executable quote at this first tick.
   MqlTick quote;
   double tick_size = 0.0;
   const bool market_ok = SymbolInfoTick(g_ctx.symbol, quote)
                          && Positive(quote.bid) && Positive(quote.ask)
                          && quote.ask >= quote.bid
                          && SymbolInfoDouble(g_ctx.symbol, SYMBOL_TRADE_TICK_SIZE, tick_size)
                          && Positive(tick_size);
   if(!market_ok)
     {
      EmitEvaluation(bar, 0, false, 0.0, e, own);
      State("quote_unavailable_no_entry");
      return;
     }
   const double entry = direction > 0 ? quote.ask : quote.bid;
   const double raw_sl = direction > 0 ? low1 - tick_size : high1 + tick_size;
   double sl = 0.0;
   if(!RoundOutward(raw_sl, tick_size, direction < 0, sl))
     {
      EmitEvaluation(bar, 0, false, 0.0, e, own);
      State("stop_not_representable_no_entry");
      return;
     }
   e.geometry_ok = true;
   const double stop_distance = direction > 0 ? entry - sl : sl - entry;
   // Approved revision-2 target policy: the measured shift-1 middle band
   // is normalized TOWARD the entry onto the runtime tick grid (long:
   // floor, short: ceil; an on-grid value passes through exactly, other
   // movement is strictly less than one tick). The raw grid state and
   // both price levels are recorded for honest audit, and the
   // target-ahead and reward/stop-distance conditions below are then
   // evaluated on the NORMALIZED target. The stop and the stop distance
   // above are untouched by the normalization.
   e.raw_target_grid_ok = OnGrid(middle1, tick_size);
   e.tp_raw = middle1;
   e.tp_normalized = 0.0;
   e.target_adjustment = 0.0;
   double tp = 0.0;
   if(!NormalizeTargetTowardEntry(middle1, tick_size, direction > 0, tp))
     {
      EmitEvaluation(bar, 0, false, 0.0, e, own);
      State("target_not_representable_no_entry");
      return;
     }
   e.tp_normalized = tp;
   e.target_adjustment = tp - middle1;
   e.target_grid_ok = OnGrid(tp, tick_size);
   const double reward = direction > 0 ? tp - entry : entry - tp;
   e.target_ahead = Positive(reward);
   e.reward_risk_ok = e.target_ahead && e.target_grid_ok && Positive(stop_distance)
                      && reward >= min_reward_risk * stop_distance;
   e.rr_ratio = Positive(stop_distance) ? reward / stop_distance : 0.0;

   double lot = 0.0;
   if(e.reward_risk_ok)
     {
      const double point = SymbolInfoDouble(g_ctx.symbol, SYMBOL_POINT);
      if(Positive(point))
        {
         // Fixed cash-risk sizing at the runtime broker's OWN observed
         // volume bounds: design lot clamps stay disabled (0.0 disables
         // that clamp per the kernel contract), so SYMBOL_VOLUME_MIN,
         // SYMBOL_VOLUME_MAX and SYMBOL_VOLUME_STEP -- read and
         // fail-closed inside the helper -- govern. The helper floors
         // to the broker grid and refuses (returns 0) when even the
         // broker minimum lot would exceed the declared risk; never
         // clamped up.
         lot = Risk_LotForCashRisk(g_ctx, InpRiskPerTrade, stop_distance / point,
                                   0.0, 0.0);
         e.lot_positive = Positive(lot);
        }
     }
   e.gate_open = !Trade_IsBlocked();
   const bool eligible = flat_ok && e.geometry_ok && e.target_ahead
                         && e.reward_risk_ok && e.lot_positive && e.gate_open;
   EmitEvaluation(bar, direction, eligible, eligible ? lot : 0.0, e, own);
   if(!eligible)
     {
      State(RefusalReason(e, flat_ok));
      return;
     }

   // One checked market entry per signal, consumed directly here. The
   // boolean is the only in-band answer about what the order did; there
   // is no retry, no OCO and no compensation path. The dispatched
   // target is the NORMALIZED tp, exactly the value reported in
   // tp_normalized above.
   const bool accepted = direction > 0
                         ? Trade_OpenLong(g_ctx, lot, sl, tp)
                         : Trade_OpenShort(g_ctx, lot, sl, tp);
   Signal_Log(g_ctx, "goldmine_trade",
      StringFormat("bar_time=%s;direction=%d;entry_mode=market;entry_reference=%.10f;"
                   "sl=%.10f;tp=%.10f;lot=%.8f;accepted=%d",
                   TimeToString(bar, TIME_DATE | TIME_SECONDS), direction, entry,
                   sl, tp, lot, accepted ? 1 : 0));
   if(!accepted)
      State("entry_unconfirmed_no_retry");
  }
