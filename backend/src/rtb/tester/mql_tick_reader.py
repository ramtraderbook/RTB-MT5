"""Interpret independent MqlTick change flags before canonical encoding."""

# https://www.mql5.com/en/docs/constants/structures/mqltick
MQL_TICK_CHANGED_FIELDS = {
    "bid": 2,
    "ask": 4,
    "last": 8,
    "volume": 16,
    "volume_real": 16,
}


class MqlTickCarryForward:
    """One independent stream's last flagged values; never modify provider rows."""

    def __init__(self):
        self._last = None

    def apply(self, rows):
        from rtb.tester.attestation import (
            TickAttestationError,
            TickRecord,
            canonical_tick_record_and_field_bytes,
        )

        if getattr(getattr(rows, "dtype", None), "names", None) is not None:
            return self._numpy(rows)
        interpreted = []
        try:
            for row in rows:
                tick = TickRecord(**{name: row[name] for name in TickRecord.__dataclass_fields__})
                # Validate raw values first: carrying must not conceal malformed input.
                canonical_tick_record_and_field_bytes(tick)
                current = {name: getattr(tick, name) for name in TickRecord.__dataclass_fields__}
                if self._last is not None:
                    for name, bit in MQL_TICK_CHANGED_FIELDS.items():
                        if not tick.flags & bit:
                            current[name] = self._last[name]
                self._last = {name: current[name] for name in MQL_TICK_CHANGED_FIELDS}
                interpreted.append(current)
        except (KeyError, AttributeError, TypeError) as exc:
            raise TickAttestationError("CopyTicksRange row is incomplete") from exc
        return interpreted

    def _numpy(self, rows):
        import numpy as np

        from rtb.tester.attestation import (
            TickAttestationError,
            TickRecord,
            _first_invalid_numpy_tick,
        )

        if rows.ndim != 1 or not set(TickRecord.__dataclass_fields__) <= set(rows.dtype.names):
            raise TickAttestationError("CopyTicksRange row is incomplete")
        for offset in range(0, len(rows), 500_000):
            try:
                invalid = _first_invalid_numpy_tick(
                    rows[offset : offset + 500_000], block_offset=offset
                )
            except (TypeError, ValueError, OverflowError) as exc:
                raise TickAttestationError("CopyTicksRange row is incomplete") from exc
            if invalid is not None:
                index, category = invalid
                raise TickAttestationError(
                    "CopyTicksRange contains invalid tick values "
                    f"(row_index={index}, field={category})"
                )
        if not len(rows):
            return rows
        interpreted = rows.copy()
        positions = np.arange(1, len(rows) + 1)
        for name, bit in MQL_TICK_CHANGED_FIELDS.items():
            indices = np.maximum.accumulate(np.where(rows["flags"] & bit, positions, 0))
            values = np.empty(len(rows) + 1, dtype=rows[name].dtype)
            values[0] = rows[name][0] if self._last is None else self._last[name]
            values[1:] = rows[name]
            interpreted[name] = values[indices]
        self._last = {name: interpreted[name][-1].item() for name in MQL_TICK_CHANGED_FIELDS}
        return interpreted
