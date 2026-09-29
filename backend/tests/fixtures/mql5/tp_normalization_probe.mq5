//+------------------------------------------------------------------+
//|                                            tp_normalization_probe |
//|                                                                    |
//| Development-only ARITHMETIC probe for kernel 1.9.0's               |
//| `Trade_NormalizeLongTpDown`. It is never a strategy and never a     |
//| measurement: it opens no position, calls no trade/order wrapper and |
//| evaluates no market. `OnInit()` runs a fixed                        |
//| case list against the PURE normalization function and prints one    |
//| `TP_FIX_PROBE|case=...` line per case; `OnTick()` is deliberately   |
//| empty. The only market input it reads is the symbol's own tick      |
//| size, which the function's caller must supply.                      |
//|                                                                    |
//| Why this exists. During the AUDCAD pivot-R2 campaign the audited    |
//| 1.8.0 acceptance bound (`tp <= raw_tp`) refused the PRE-ORDER       |
//| provisional TP derived from the ask-side quote; its input guard    |
//| returned TRADE_BRACKET_REFUSED_INPUT before any entry was sent.     |
//| The raw target was one the kernel's OWN floor snap had placed      |
//| ~3 ulp ABOVE the raw value:                                         |
//|                                                                     |
//|   ask = 0.98436999999999997   sl = 0.98201000000000005   R = 3      |
//|   raw      = ask + R * (ask - sl) = 0.99144999999999972             |
//|   raw/tick = 99144.99999999997  (tick = 0.00001)                    |
//|   snapped  = 0.99145000000000005 = 99145 ticks, i.e. +3.33e-16      |
//|                                                                     |
//| 1.8.0 floored/snapped to the correct tick and then REFUSED it       |
//| (`tp <= raw_tp` is false), so the intended entry was never sent.    |
//| The helper also normalizes the post-fill final TP through the same  |
//| function; a failure there blocks and closes with                    |
//| `reason=final_tp_invalid`, not REFUSED_INPUT. 1.9.0 accepts the     |
//| snap's own travel of at most `tick_size * 1e-8` and nothing wider:  |
//| any MATERIAL gap below the next grid point still floors DOWN,       |
//| exactly as before. This probe pins BOTH halves, plus the validity   |
//| guards and the invalid inputs neither version accepts.              |
//|                                                                    |
//| Reading the output: every number is printed with %.17f so the       |
//| binary representation is recoverable from the journal alone, and    |
//| `legacy_accepted` re-evaluates the RETIRED 1.8.0 bound on the same  |
//| values. That field is what separates "1.9.0 fixed this case" from   |
//| "1.9.0 changed nothing here" months later, from the record alone.   |
//|                                                                    |
//| The AUDCAD case is recomputed at runtime from the recorded quote    |
//| and reward multiple rather than copied as a literal, and it uses    |
//| the symbol's LIVE tick size; `live_tick_is_recorded_1e-5` states   |
//| whether that live value is the recorded one, so the evidence never  |
//| claims a reproducibility it does not have.                         |
//+------------------------------------------------------------------+
#include "../Include/RTB/StrategyContext.mqh"
#include "../Include/RTB/PositionOwnership.mqh"
#include "../Include/RTB/TradeManagement.mqh"
#include "../Include/RTB/SignalLogger.mqh"

//+------------------------------------------------------------------+
//| One case: run the audited function, print the whole reading.       |
//|                                                                    |
//| A REFUSED case prints `tp=0`, `tp_ticks=-1` and zeros for the two   |
//| derived fields. Those are placeholders, not measurements, and       |
//| `accepted=0` is the only thing that gives them meaning.             |
//+------------------------------------------------------------------+
void TpFixProbe_Case(const string id, const double raw_tp, const double tick_size)
  {
   double normalized = 0.0;
   const bool accepted = Trade_NormalizeLongTpDown(raw_tp, tick_size, normalized);
   const double tp = (accepted ? normalized : 0.0);
   int tp_ticks = -1;
   double tp_over_tick = 0.0;
   double tp_minus_raw = 0.0;
   if(accepted)
     {
      tp_ticks = (int)MathRound(tp / tick_size);
      tp_over_tick = tp / tick_size;
      tp_minus_raw = tp - raw_tp;
     }
   // The RETIRED 1.8.0 bound, re-evaluated on exactly these values.
   const bool legacy_accepted = MathIsValidNumber(raw_tp) && MathIsValidNumber(tick_size)
                                && tick_size > 0.0 && tp > 0.0 && tp <= raw_tp;
   Print(StringFormat("TP_FIX_PROBE|case=%s;raw=%.17f;tick=%.17f;accepted=%d;tp=%.17f;tp_ticks=%d;tp_over_tick=%.17f;tp_minus_raw=%.17f;legacy_accepted=%d",
                      id, raw_tp, tick_size, (accepted ? 1 : 0), tp, tp_ticks,
                      tp_over_tick, tp_minus_raw, (legacy_accepted ? 1 : 0)));
  }

//+------------------------------------------------------------------+
//| The recorded AUDCAD case, recomputed from the quote it came from.  |
//+------------------------------------------------------------------+
void TpFixProbe_RecordedAudcadCase(const string id, const double tick_size)
  {
   // Values as the 2026-09-29 journal recorded them, full 17 digits.
   const double recorded_ask = 0.98436999999999997;
   const double recorded_sl = 0.98201000000000005;
   const double recorded_reward_multiple = 3.0;
   const double raw_tp = recorded_ask + recorded_reward_multiple * (recorded_ask - recorded_sl);
   TpFixProbe_Case(id, raw_tp, tick_size);
  }

int OnInit()
  {
   const double live_tick = SymbolInfoDouble(_Symbol, SYMBOL_TRADE_TICK_SIZE);
   // Exact equality, deliberately: the recorded case is reproducible only on
   // the recorded 1e-5 grid, and a tolerance here would silently report a
   // different instrument's arithmetic as the recorded one.
   const bool recorded_tick = (live_tick == 0.00001);
   Print(StringFormat("TP_FIX_PROBE|env=1;symbol=%s;period_minutes=%d;live_tick=%.17f;live_tick_is_recorded_1e-5=%d;kernel_version=%s",
                      _Symbol, (int)Period(), live_tick, (recorded_tick ? 1 : 0),
                      RTB_KERNEL_VERSION));
   if(!MathIsValidNumber(live_tick) || live_tick <= 0.0)
     {
      Print("TP_FIX_PROBE|abort=live_tick_unusable");
      return INIT_FAILED;
     }

   // The case the correction exists for.
   TpFixProbe_RecordedAudcadCase("audcad_recorded_live_tick", live_tick);

   // tick = 1e-5 (AUDCAD): exact boundary, midway, and a MATERIAL 0.4-tick
   // gap below the next grid point, which must still floor DOWN.
   TpFixProbe_Case("boundary_1e-5", 0.99145, 0.00001);
   TpFixProbe_Case("between_ticks_1e-5", 0.991455, 0.00001);
   TpFixProbe_Case("material_gap_below_next_1e-5", 0.991456, 0.00001);
   // Half of the 1e-8-tick bound: the widest gap the snap itself can produce.
   TpFixProbe_Case("snap_gap_half_epsilon_1e-5", 0.99146 - 5e-14, 0.00001);

   // tick = 1e-2.
   TpFixProbe_Case("boundary_1e-2", 1.23, 0.01);
   TpFixProbe_Case("between_ticks_1e-2", 1.235, 0.01);
   TpFixProbe_Case("material_gap_below_next_1e-2", 1.231, 0.01);

   // tick = 0.1.
   TpFixProbe_Case("boundary_1e-1", 273.5, 0.1);
   TpFixProbe_Case("between_ticks_1e-1", 273.55, 0.1);
   TpFixProbe_Case("material_gap_below_next_1e-1", 273.56, 0.1);

   // Invalid tick sizes: refused by the validity guard, never by the bound.
   TpFixProbe_Case("invalid_tick_zero", 1.2345, 0.0);
   TpFixProbe_Case("invalid_tick_negative", 1.2345, -0.00001);

   // Invalid raw values: zero and negative by `tp > 0`, a positive sub-tick
   // price because its own snap lands on tick 0.
   TpFixProbe_Case("raw_zero", 0.0, 0.00001);
   TpFixProbe_Case("raw_negative", -0.5, 0.00001);
   TpFixProbe_Case("raw_subtick_below_one_tick", 0.000004, 0.00001);
   return INIT_SUCCEEDED;
  }

void OnTick()
  {
   // Deliberately empty. This probe measures a pure function; it never reads a
   // quote, never trades, and never runs anything on a tick.
  }
