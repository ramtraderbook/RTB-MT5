//+------------------------------------------------------------------+
//|                                                RiskSizing.mqh    |
//|  RTB audited kernel -- change `rtb-flow-generation-front`, Slice |
//|  1. See StrategyContext.mqh's header for the "why outside         |
//|  src/rtb" placement rationale.                                    |
//|                                                                    |
//|  Risk_LotForCashRisk() is the ONLY sanctioned cash-risk-to-volume  |
//|  conversion generated logic may use when the design contract's    |
//|  `PositionSizing.mode == fixed_cash_risk`.                        |
//|                                                                    |
//|  Versioned together with the rest of the kernel via                |
//|  StrategyContext.mqh's RTB_KERNEL_VERSION.                          |
//+------------------------------------------------------------------+
#include "StrategyContext.mqh"

//+------------------------------------------------------------------+
//| Risk_LotForCashRisk -- converts a cash risk amount into a volume  |
//| (lot size), via the symbol's own tick value, normalized to        |
//| SYMBOL_VOLUME_STEP and clamped to BOTH the broker's own            |
//| SYMBOL_VOLUME_MIN/MAX AND the caller-supplied design               |
//| `min_lot`/`max_lot` bounds (0.0 for either disables that            |
//| particular design-level clamp, broker limits always apply).        |
//|                                                                     |
//| Fail-closed: returns 0.0 -- which the caller MUST treat as "do     |
//| not trade" -- on ANY invalid/degenerate input: a non-finite        |
//| (NaN/Inf) argument or intermediate, non-positive cash_risk,        |
//| non-positive sl_distance_points, a tick value/size the terminal    |
//| cannot resolve for ctx.symbol, or a computed volume that           |
//| normalizes to <= 0 after step-rounding. ALSO fail-closed when the  |
//| cash-risk-derived volume is below effective_min (the minimum       |
//| tradeable lot would risk MORE than cash_risk) -- returns 0.0        |
//| rather than silently upsizing beyond the declared risk. When the   |
//| cash-risk-derived volume exceeds effective_max, it is clamped DOWN  |
//| and floor-normalized to the nearest step-aligned volume at or       |
//| below effective_max; that floored volume is only accepted if it    |
//| still lands at or above effective_min, so a design/broker bound    |
//| combination that admits NO step-aligned volume anywhere inside      |
//| [effective_min, effective_max] still fails closed with 0.0 (see     |
//| audit finding G5.1 -- a prior CEIL-based re-normalization here      |
//| could only produce a value >= effective_max, so any unaligned       |
//| effective_max spuriously refused a design with a perfectly valid    |
//| smaller step-aligned lot). The post-floor recheck against            |
//| effective_min/effective_max tolerates IEEE-754 representation        |
//| drift of up to one step's worth of `1e-8` (see `bound_epsilon`       |
//| below) so a perfectly step-aligned effective_max (e.g. 0.7 on a      |
//| 0.1 step) is never spuriously refused merely because its             |
//| reconstruction lands a few ULPs past the bound (audit finding F10).  |
//|                                                                     |
//| NaN NOTE (why MathIsValidNumber() and not just `<= 0.0`): under     |
//| IEEE-754 EVERY comparison against NaN is false, so a NaN argument   |
//| passes `<= 0.0`, `< effective_min` and `> effective_max` alike and  |
//| would be returned as a "valid" volume, defeating every guard in     |
//| this function at once. A NaN reaches here easily from ordinary      |
//| generated arithmetic (0.0/0.0, an uninitialised buffer read), so    |
//| the check is explicit at each boundary rather than assumed.         |
//+------------------------------------------------------------------+
double Risk_LotForCashRisk(const SStrategyContext &ctx, const double cash_risk,
                           const double sl_distance_points, const double design_min_lot = 0.0,
                           const double design_max_lot = 0.0)
  {
   if(!MathIsValidNumber(cash_risk) || !MathIsValidNumber(sl_distance_points)
      || !MathIsValidNumber(design_min_lot) || !MathIsValidNumber(design_max_lot))
      return 0.0;
   if(cash_risk <= 0.0 || sl_distance_points <= 0.0)
      return 0.0;

   const double tick_value = SymbolInfoDouble(ctx.symbol, SYMBOL_TRADE_TICK_VALUE);
   const double tick_size = SymbolInfoDouble(ctx.symbol, SYMBOL_TRADE_TICK_SIZE);
   const double point = SymbolInfoDouble(ctx.symbol, SYMBOL_POINT);
   if(!MathIsValidNumber(tick_value) || !MathIsValidNumber(tick_size)
      || !MathIsValidNumber(point))
      return 0.0;
   if(tick_value <= 0.0 || tick_size <= 0.0 || point <= 0.0)
      return 0.0;

   const double sl_distance_price = sl_distance_points * point;
   const double value_per_lot = (sl_distance_price / tick_size) * tick_value;
   if(!MathIsValidNumber(value_per_lot) || value_per_lot <= 0.0)
      return 0.0;

   double volume = cash_risk / value_per_lot;
   if(!MathIsValidNumber(volume))
      return 0.0;

   const double volume_step = SymbolInfoDouble(ctx.symbol, SYMBOL_VOLUME_STEP);
   const double volume_min = SymbolInfoDouble(ctx.symbol, SYMBOL_VOLUME_MIN);
   const double volume_max = SymbolInfoDouble(ctx.symbol, SYMBOL_VOLUME_MAX);
   if(!MathIsValidNumber(volume_step) || !MathIsValidNumber(volume_min)
      || !MathIsValidNumber(volume_max))
      return 0.0;
   if(volume_step <= 0.0 || volume_min <= 0.0 || volume_max <= 0.0)
      return 0.0;

   // Normalize to the broker's own step -- an epsilon before the floor
   // guards against float-precision drift truncating an exact multiple
   // (e.g. 0.3 / 0.1) down by one whole step.
   volume = MathFloor(volume / volume_step + 1e-8) * volume_step;
   if(!MathIsValidNumber(volume) || volume <= 0.0)
      return 0.0;

   double effective_min = volume_min;
   double effective_max = volume_max;
   if(design_min_lot > 0.0)
      effective_min = MathMax(effective_min, design_min_lot);
   if(design_max_lot > 0.0)
      effective_max = MathMin(effective_max, design_max_lot);
   if(effective_min > effective_max)
      return 0.0; // degenerate design/broker bound combination -- refuse

   // Below-budget fail-closed: the cash-risk-derived volume undershoots
   // effective_min means the minimum tradeable lot would risk MORE than
   // cash_risk -- refuse (do-not-trade) rather than silently upsize
   // beyond the declared risk.
   if(volume < effective_min)
      return 0.0;

   if(volume > effective_max)
     {
      volume = effective_max;
      // Re-normalize the downward-clamped result via FLOOR-to-step, not
      // CEIL: effective_max is not guaranteed to itself be
      // step-aligned, and CEIL can only produce a value >= effective_max
      // -- strictly greater whenever effective_max is unaligned -- which
      // the very next bound check would then always reject, refusing a
      // design even when a smaller step-aligned volume exists inside
      // [effective_min, effective_max] (audit finding G5.1). FLOOR can
      // only move the volume DOWN, so the result is always
      // <= effective_max; the below-budget-style check below then
      // refuses fail-closed ONLY when that floored volume also drops
      // below effective_min, i.e. when no step-aligned volume exists in
      // range at all. The `+ 1e-8` epsilon before the floor guards
      // against float-precision drift truncating an exact multiple down
      // by one whole step, mirroring the normalization above.
      volume = MathFloor((volume / volume_step) + 1e-8) * volume_step;
      if(!MathIsValidNumber(volume))
         return 0.0;
      // Audit finding F10: reconstructing volume as (n * volume_step)
      // for a bound that is ITSELF perfectly step-aligned (e.g.
      // effective_max = 0.7, volume_step = 0.1) can still land a few
      // ULPs to either side of that bound under IEEE-754 double
      // arithmetic -- 7 * 0.1 == 0.7000000000000001, one ULP ABOVE the
      // mathematically exact 0.7 -- even though the floored volume is
      // mathematically <= effective_max. A strict `volume > effective_max`
      // recheck then spuriously refused an ordinary, perfectly
      // step-aligned design bound, never trading at all. `bound_epsilon`
      // snaps the reconstructed volume back onto whichever bound it
      // drifted past, but ONLY when the drift is within representation
      // distance -- never a real gap -- so a genuine overshoot (no
      // step-aligned volume exists at or below effective_max, e.g.
      // effective_max = 0.055 with effective_min = 0.052) still falls
      // through to the fail-closed check below exactly as before. The
      // snap never returns a volume above effective_max by more than
      // this representation-distance epsilon, and never below
      // effective_min by more than the same -- it only ever moves the
      // volume TOWARD the bound it is already resting against.
      const double bound_epsilon = volume_step * 1e-8;
      if(volume > effective_max && volume - effective_max <= bound_epsilon)
         volume = effective_max;
      else if(volume < effective_min && effective_min - volume <= bound_epsilon)
         volume = effective_min;
      if(volume < effective_min || volume > effective_max)
         return 0.0;
     }

   if(!MathIsValidNumber(volume) || volume <= 0.0)
      return 0.0;

   return volume;
  }
