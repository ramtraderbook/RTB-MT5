"""Pure exact percentage domains; no selection, dispatch or authority is created."""
from __future__ import annotations

from fractions import Fraction

from rtb.optimization.errors import OptimizationGridError
from rtb.optimization.profile_config import EligibleParameter, PercentAxis, finite_number


def percent_domain(anchor: object, axis: PercentAxis, item: EligibleParameter) -> dict[str, object]:
    expected = int if item.numeric_type == "int" else float
    if type(anchor) is not expected or not finite_number(anchor):
        raise OptimizationGridError("percentage anchor differs from declared numeric type")
    a = Fraction(str(anchor))
    lower = max(Fraction(str(item.min_value)), Fraction(str(
        axis.min_value if axis.min_value is not None else item.min_value
    )))
    upper = min(Fraction(str(item.max_value)), Fraction(str(
        axis.max_value if axis.max_value is not None else item.max_value
    )))
    if not lower <= a <= upper:
        raise OptimizationGridError("percentage anchor is outside legal/axis bounds")
    width = (abs(a) * Fraction(str(axis.percent)) / 100 if a
             else Fraction(str(axis.zero_anchor_span or 0)))
    low, high = a - width, a + width
    step = 2 * width / (axis.requested_levels - 1)
    values, invalid, duplicates = set(), 0, 0
    for index in range(axis.requested_levels):
        exact = low + index * step
        if not lower <= exact <= upper:
            invalid += 1
            continue
        try:
            value = round(exact) if expected is int else float(exact)
        except OverflowError:
            invalid += 1
            continue
        if not finite_number(value) or not lower <= Fraction(str(value)) <= upper:
            invalid += 1
            continue
        if type(value) is float and value == 0:
            value = 0.0
        if value in values:
            duplicates += 1
        else:
            values.add(value)
    values = sorted(values)
    if anchor not in values:
        raise OptimizationGridError("percentage conversion lost the required baseline")
    return {
        "name": axis.name, "type": item.numeric_type, "mode": axis.mode, "unit": item.unit,
        "anchor": 0.0 if type(anchor) is float and anchor == 0 else anchor,
        "raw_bounds": [str(low), str(high)],
        "effective_bounds": [str(Fraction(str(values[0]))), str(Fraction(str(values[-1])))],
        "admissible_bounds": [str(max(low, lower)), str(min(high, upper))],
        "nominal_step": str(step), "lower_truncated": low < lower,
        "upper_truncated": high > upper, "requested_levels": axis.requested_levels,
        "effective_levels": len(values), "invalid_count": invalid,
        "duplicate_count": duplicates, "values": values,
        "actual_steps": [str(Fraction(str(right)) - Fraction(str(left)))
                         for left, right in zip(values[:-1], values[1:], strict=True)],
        "reason": ("zero_anchor_no_scale" if not a and axis.zero_anchor_span is None
                   else "constant_effective_domain" if len(values) == 1
                   else "conversion_collision" if duplicates else None),
    }
