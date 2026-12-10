"""Per-run trade metrics from persisted deal primitives.

Session interpretation is intentionally fail-closed. Captured schedules consist
of sunday_open:HH:MM:SS, weekdays:HH:MM:SS-HH:MM:SS, and
friday_close:HH:MM:SS, each followed by the same IANA timezone. Deals use the
captured broker clock; bars overlapping these market intervals are counted.
Calendar-month results use broker-clock deal dates; they are not an equity series.
"""

from __future__ import annotations

import hashlib
import json
import math
import re
import statistics
from datetime import UTC, datetime, timedelta
from datetime import timezone as fixed_timezone
from decimal import Decimal
from types import SimpleNamespace
from zoneinfo import ZoneInfo

from rtb.analytics.pairing import pair_deals
from rtb.broker_clock import BrokerClock, broker_local_to_utc

FORMULA_VERSION = "trade-metrics-v4"


def _available(value, **metadata):
    return {"status": "available", "value": value, "reason": None, **metadata}


def _unavailable(reason, **metadata):
    return {"status": "unavailable", "value": None, "reason": reason, **metadata}


def _dt(value):
    if not isinstance(value, str):
        raise ValueError("timestamp unavailable")
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def _window(start_value, end_value, window_clock=None):
    try:
        start, end = _dt(start_value), _dt(end_value)
        if window_clock == 'utc':
            start = start.replace(tzinfo=UTC) if start.tzinfo is None else start.astimezone(UTC)
            end = end.replace(tzinfo=UTC) if end.tzinfo is None else end.astimezone(UTC)
        elif window_clock is not None:
            raise ValueError
        if re.fullmatch(r'\d{4}-\d{2}-\d{2}', end_value):
            end += timedelta(days=1)
            end = end.replace(tzinfo=start.tzinfo)
        if (start.tzinfo is None) != (end.tzinfo is None):
            raise ValueError
        if end <= start:
            raise ValueError
        return start, end
    except (ValueError, TypeError, OverflowError):
        raise ValueError('invalid evaluation window') from None


class _BarsUnavailable(ValueError):
    def __init__(self, reason, excluded, n_used):
        super().__init__(reason)
        self.excluded = excluded
        self.n_used = n_used


def _clock_candidates(local, clock):
    try:
        return [broker_local_to_utc(local, clock)]
    except ValueError as exc:
        if "ambiguous" not in str(exc) and "nonexistent" not in str(exc):
            raise
        if clock.kind == "iana":
            zone = ZoneInfo(clock.timezone)
            candidates = {local.replace(tzinfo=zone, fold=fold).astimezone(UTC) for fold in (0, 1)}
        else:
            candidates = {
                (local - timedelta(minutes=offset)).replace(tzinfo=UTC)
                for offset in (clock.standard_utc_offset_minutes, clock.daylight_utc_offset_minutes)
            }
        return sorted(instant for instant in candidates if (
            instant.replace(tzinfo=None) + clock.utc_offset_at(instant) == local
        ))


def _boundary_interpretations(local, clock):
    valid = _clock_candidates(local, clock)
    if len(valid) == 1:
        return valid, False
    if valid:
        return valid, True
    if clock.kind == "iana":
        zone = ZoneInfo(clock.timezone)
        candidates = {local.replace(tzinfo=zone, fold=fold).astimezone(UTC) for fold in (0, 1)}
    else:
        candidates = {(local - timedelta(minutes=offset)).replace(tzinfo=UTC) for offset in (
            clock.standard_utc_offset_minutes, clock.daylight_utc_offset_minutes
        )}
    return sorted(candidates), True


def _ambiguous_boundary_counts(trade, step, clock, is_open):
    entry, exit_ = _dt(trade.entry_time), _dt(trade.exit_time)
    entries, entry_uncertain = _boundary_interpretations(entry, clock)
    exits, exit_uncertain = _boundary_interpretations(exit_, clock)
    if not entry_uncertain and not exit_uncertain:
        return None
    combinations = [(a, b) for a in entries for b in exits if a <= b]
    if not combinations:
        raise ValueError("clock interpretations have no valid trade interval")
    counts = [0] * len(combinations)
    day = entry.replace(hour=0, minute=0, second=0, microsecond=0) - timedelta(days=1)
    last = exit_.replace(hour=0, minute=0, second=0, microsecond=0) + timedelta(days=2)
    while day < last:
        bar = day
        while bar < day + timedelta(days=1):
            for instant in _clock_candidates(bar, clock):
                if is_open(instant):
                    for i, (start, end) in enumerate(combinations):
                        counts[i] += int(start <= instant < end)
            bar += step
        day += timedelta(days=1)
    return set(counts)


def _record_boundary_counts(trade, alternatives, counts, excluded):
    if len(alternatives) == 1:
        counts.append(alternatives.pop())
    else:
        excluded.append({"entry_deal_ticket": trade.entry_deal_ticket,
                         "exit_deal_ticket": trade.exit_deal_ticket,
                         "reason": "clock interpretations disagree at trade boundary"})


def _bar_summary(counts, excluded, total):
    if len(excluded) / total > 0.05 or not counts:
        raise _BarsUnavailable(
            "too many trades with disagreeing clock interpretations", excluded, len(counts)
        )
    return {"mean": statistics.mean(counts), "n_used": len(counts), "excluded_trades": excluded}


def _session_overlap(probe, rules, clock, zone):
    start, end = probe
    if end <= start:
        return False

    def local_at(instant):
        if zone:
            return instant.astimezone(zone).replace(tzinfo=None)
        return instant.replace(tzinfo=None) + clock.utc_offset_at(instant)

    def offset_at(instant):
        return instant.astimezone(zone).utcoffset() if zone else clock.utc_offset_at(instant)

    events = {start, end}
    first = local_at(start).date() - timedelta(days=2)
    last = local_at(end).date() + timedelta(days=2)
    day = first
    while day <= last:
        for weekdays, begin, finish in rules:
            if day.weekday() not in weekdays:
                continue
            for minute in (begin, finish + (1440 if finish <= begin else 0)):
                local = datetime.combine(day, datetime.min.time()) + timedelta(minutes=minute)
                if zone:
                    candidates = {local.replace(tzinfo=zone, fold=fold).astimezone(UTC)
                                  for fold in (0, 1)}
                else:
                    candidates, _ = _boundary_interpretations(local, clock)
                events.update(instant for instant in candidates if start < instant < end)
        day += timedelta(days=1)

    # Offset jumps can change session membership without crossing a valid local boundary.
    cursor = start
    while cursor < end:
        following = min(cursor + timedelta(hours=6), end)
        if offset_at(cursor) != offset_at(following):
            lo, hi = cursor, following
            while hi - lo > timedelta(microseconds=1):
                mid = lo + (hi - lo) / 2
                if offset_at(mid) == offset_at(cursor):
                    lo = mid
                else:
                    hi = mid
            events.add(hi)
        cursor = following

    def is_open(instant):
        local = local_at(instant)
        for day_offset in (-1, 0):
            midnight = (local + timedelta(days=day_offset)).replace(
                hour=0, minute=0, second=0, microsecond=0
            )
            for weekdays, begin, finish in rules:
                if midnight.weekday() in weekdays:
                    a = midnight + timedelta(minutes=begin)
                    b = midnight + timedelta(minutes=finish + (1440 if finish <= begin else 0))
                    if a <= local < b:
                        return True
        return False

    ordered = sorted(events)
    return any(is_open(a) or is_open(a + (b - a) / 2)
               for a, b in zip(ordered, ordered[1:], strict=False) if a < b)


def _captured_bars(trades, sessions, minutes, broker_clock, clip_to_exit=False, probe=None):
    patterns = {
        "sunday_open": r"sunday_open:(\d\d:\d\d:\d\d) (\S+)",
        "weekdays": r"weekdays:(\d\d:\d\d:\d\d)-(\d\d:\d\d:\d\d) (\S+)",
        "friday_close": r"friday_close:(\d\d:\d\d:\d\d) (\S+)",
    }
    parsed = {}
    for item in sessions:
        name = item.split(":", 1)[0]
        match = re.fullmatch(patterns.get(name, r"(?!)"), item)
        if not match or name in parsed:
            raise ValueError("sesiones no interpretables: " + item)
        parsed[name] = match.groups()
    if set(parsed) != set(patterns):
        missing = ", ".join(sorted(set(patterns) - set(parsed)))
        raise ValueError("sesiones no interpretables: missing " + missing)
    zone_names = {value[-1] for value in parsed.values()}
    if len(zone_names) != 1:
        raise ValueError("sesiones no interpretables: " + str(sessions))
    try:
        zone = ZoneInfo(zone_names.pop())
        clock = BrokerClock.from_mapping(broker_clock)
        opening = datetime.strptime(parsed["sunday_open"][0], "%H:%M:%S").time()
        daily_start = datetime.strptime(parsed["weekdays"][0], "%H:%M:%S").time()
        daily_end = datetime.strptime(parsed["weekdays"][1], "%H:%M:%S").time()
        closing = datetime.strptime(parsed["friday_close"][0], "%H:%M:%S").time()
    except (ValueError, TypeError, KeyError) as exc:
        raise ValueError("sesiones no interpretables: " + str(sessions)) from exc
    if not trades:
        raise ValueError("no trades")
    counts = []
    excluded = []
    step = timedelta(minutes=minutes)
    for trade in trades:
        entry, exit_ = _dt(trade.entry_time), _dt(trade.exit_time)
        first = entry.date() - timedelta(days=8)
        last = exit_.date() + timedelta(days=2)
        intervals = []
        day = first
        while day <= last:
            if day.weekday() == 6:
                sunday = datetime.combine(day, opening, zone)
                daily_close = datetime.combine(day, daily_end, zone)
                restart = datetime.combine(day, daily_start, zone)
                if daily_end > daily_start:
                    if sunday < daily_close:
                        intervals.append((sunday.astimezone(UTC), daily_close.astimezone(UTC)))
                else:
                    monday_end = datetime.combine(day + timedelta(days=1), daily_end, zone)
                    if sunday < daily_close:
                        intervals.append((sunday.astimezone(UTC), daily_close.astimezone(UTC)))
                    sunday = max(sunday, restart)
                    intervals.append((sunday.astimezone(UTC), monday_end.astimezone(UTC)))
            elif day.weekday() in range(4) or (day.weekday() == 4 and daily_end > daily_start):
                begin = datetime.combine(day, daily_start, zone)
                finish_day = day + timedelta(days=1) if daily_end <= daily_start else day
                finish = datetime.combine(finish_day, daily_end, zone)
                if day.weekday() == 3 and daily_end <= daily_start:
                    finish = min(finish, datetime.combine(day + timedelta(days=1), closing, zone))
                elif day.weekday() == 4:
                    finish = min(finish, datetime.combine(day, closing, zone))
                intervals.append((begin.astimezone(UTC), finish.astimezone(UTC)))
            day += timedelta(days=1)
        if probe is not None:
            start, end = probe
            return any(start < b and end > a for a, b in intervals)
        alternatives = _ambiguous_boundary_counts(
            trade, step, clock,
            lambda instant, intervals=intervals: any(
                instant < b and instant + step > a for a, b in intervals
            ),
        )
        if alternatives is not None:
            _record_boundary_counts(trade, alternatives, counts, excluded)
            continue
        bar = entry.replace(hour=0, minute=0, second=0, microsecond=0)
        bar += step * math.ceil((entry - bar).total_seconds() / step.total_seconds())
        count = 0
        end_utc = None
        if clip_to_exit:
            endings = _clock_candidates(exit_, clock)
            if len(endings) != 1:
                raise ValueError("ambiguous calendar trade exit")
            end_utc = endings[0]
        while bar < exit_:
            candidates = _clock_candidates(bar, clock)
            count += sum(
                any(instant < b and min(instant + step, end_utc or instant + step) > a
                    for a, b in intervals)
                for instant in candidates
            )
            bar += step
        else:
            counts.append(count)
    return _bar_summary(counts, excluded, len(trades))


def _bars(trades, sessions, timezone, chart_period, broker_clock, clip_to_exit=False, probe=None):
    if not sessions:
        raise ValueError("sesiones no evidenciadas")
    if not isinstance(sessions, (list, tuple)) or any(
        not isinstance(item, str) for item in sessions
    ):
        raise ValueError("sesiones no interpretables: " + str(sessions))
    if chart_period in ("D1", "W1", "MN1"):
        try:
            _bars([], sessions, timezone, "H1", broker_clock)
        except ValueError as exc:
            if str(exc) != "no trades":
                raise
        counts = []
        excluded = []
        clock = BrokerClock.from_mapping(broker_clock) if broker_clock else None
        for trade in trades:
            entry, exit_ = _dt(trade.entry_time), _dt(trade.exit_time)
            bar = entry.replace(hour=0, minute=0, second=0, microsecond=0)
            if chart_period == "W1":
                bar -= timedelta(days=bar.weekday())
            elif chart_period == "MN1":
                bar = bar.replace(day=1)

            def advance(value):
                if chart_period == "MN1":
                    return value.replace(year=value.year + (value.month == 12),
                                         month=value.month % 12 + 1)
                return value + timedelta(days=7 if chart_period == "W1" else 1)

            if clock:
                entries, entry_uncertain = _boundary_interpretations(entry, clock)
                exits, exit_uncertain = _boundary_interpretations(exit_, clock)
            else:
                entry_uncertain = exit_uncertain = False
            if entry_uncertain or exit_uncertain:
                combinations = [(a, b) for a in entries for b in exits if a <= b]
                if not combinations:
                    raise ValueError("clock interpretations have no valid trade interval")
                alternatives = [0] * len(combinations)
                while bar <= exit_:
                    next_bar = advance(bar)
                    next_candidates = _clock_candidates(next_bar, clock)
                    for instant in _clock_candidates(bar, clock):
                        later = [value for value in next_candidates if value > instant]
                        if not later:
                            continue
                        end_bar = min(later)
                        for i, (start, end) in enumerate(combinations):
                            if start <= instant < end:
                                dummy = SimpleNamespace(entry_time=bar.isoformat(),
                                    exit_time=next_bar.isoformat(),
                                    entry_deal_ticket=trade.entry_deal_ticket,
                                    exit_deal_ticket=trade.exit_deal_ticket)
                                if _bars([dummy], sessions, timezone, "H1", broker_clock,
                                         probe=(instant, min(end, end_bar))):
                                    alternatives[i] += 1
                    bar = next_bar
                _record_boundary_counts(trade, set(alternatives), counts, excluded)
                continue
            if bar < entry:
                bar = advance(bar)
            count = 0
            while bar < exit_:
                next_bar = advance(bar)
                day = bar
                while day < min(next_bar, exit_):
                    day_end = min(day + timedelta(days=1), exit_)
                    daily = SimpleNamespace(entry_time=day.isoformat(),
                                            exit_time=day_end.isoformat(),
                                            entry_deal_ticket=trade.entry_deal_ticket,
                                            exit_deal_ticket=trade.exit_deal_ticket)
                    if _bars([daily], sessions, timezone, "H24", broker_clock,
                             clip_to_exit=True)["mean"]:
                        count += 1
                        break
                    day += timedelta(days=1)
                bar = next_bar
            counts.append(count)
        if not trades:
            raise ValueError("no trades")
        return _bar_summary(counts, excluded, len(trades))
    match = re.fullmatch(r"(M|H)([1-9][0-9]*)", chart_period)
    if not match:
        raise ValueError("unsupported chart period")
    minutes = int(match[2]) * (60 if match[1] == "H" else 1)
    if any(item.startswith(("sunday_open:", "weekdays:", "friday_close:")) for item in sessions):
        return _captured_bars(trades, sessions, minutes, broker_clock, clip_to_exit, probe)
    days = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]
    rules = []
    for item in sessions:
        match = re.fullmatch(r"([a-z,-]+):(\d\d):(\d\d)-(\d\d):(\d\d)", item)
        if not match:
            raise ValueError("sesiones no interpretables: " + item)
        names, h1, m1, h2, m2 = match.groups()
        if "-" in names and "," not in names:
            a, b = names.split("-")
            if a not in days or b not in days:
                raise ValueError("sesiones no interpretables: " + item)
            selected = [days[(days.index(a)+i)%7] for i in range((days.index(b)-days.index(a))%7+1)]
        else:
            selected = names.split(",")
        if any(name not in days for name in selected):
            raise ValueError("sesiones no interpretables: " + item)
        h1, m1, h2, m2 = map(int, (h1,m1,h2,m2))
        if h1 > 24 or h2 > 24 or m1 > 59 or m2 > 59 or (h1 == 24 and m1) or (h2 == 24 and m2):
            raise ValueError("sesiones no interpretables: " + item)
        rules.append((set(days.index(x) for x in selected), h1*60+m1, h2*60+m2))
    if timezone not in ("broker", "server-clock"):
        if not broker_clock:
            raise ValueError("broker clock not evidenced")
        clock = BrokerClock.from_mapping(broker_clock)
        offset = re.fullmatch(r"UTC([+-])(\d\d):(\d\d)", timezone or "")
        if offset:
            h, m = int(offset[2]), int(offset[3])
            if h > 23 or m > 59:
                raise ValueError("sesiones no interpretables: " + timezone)
            zone = fixed_timezone(timedelta(minutes=(h*60+m)*(1 if offset[1] == "+" else -1)))
        else:
            try:
                zone = ZoneInfo(timezone)
            except Exception as exc:
                raise ValueError("sesiones no interpretables: " + str(timezone)) from exc
    else:
        clock = BrokerClock.from_mapping(broker_clock) if broker_clock else None
        zone = None
    if not trades:
        raise ValueError("no trades")
    if probe is not None:
        return _session_overlap(probe, rules, clock, zone)
    counts = []
    excluded = []
    for trade in trades:
        entry, exit_ = _dt(trade.entry_time), _dt(trade.exit_time)
        if entry.tzinfo is not None or exit_.tzinfo is not None:
            raise ValueError("broker timestamps must be naive")
        bar = entry.replace(hour=0, minute=0, second=0, microsecond=0)
        step = timedelta(minutes=minutes)

        def session_open(instant, step=step):
            local = (instant.astimezone(zone).replace(tzinfo=None) if zone else
                     instant.replace(tzinfo=None) + clock.utc_offset_at(instant))
            for day_offset in (-1, 0):
                day = (local + timedelta(days=day_offset)).replace(
                    hour=0, minute=0, second=0, microsecond=0
                )
                for weekdays, begin, end in rules:
                    if day.weekday() in weekdays:
                        a = day + timedelta(minutes=begin)
                        b = day + timedelta(minutes=end + (1440 if end <= begin else 0))
                        if local < b and local + step > a:
                            return True
            return False

        alternatives = (
            _ambiguous_boundary_counts(trade, step, clock, session_open) if clock else None
        )
        if alternatives is not None:
            _record_boundary_counts(trade, alternatives, counts, excluded)
            continue
        bar += step * math.ceil((entry-bar).total_seconds()/step.total_seconds())
        count = 0
        while bar < exit_:
            if clock:
                candidates = _clock_candidates(bar, clock)
                locals_ = ([instant.astimezone(zone).replace(tzinfo=None) for instant in candidates]
                           if zone else [bar for _ in candidates])
            else:
                locals_ = [bar]
            if clip_to_exit and clock and zone:
                endings = _clock_candidates(exit_, clock)
                if len(endings) != 1:
                    raise ValueError("ambiguous calendar trade exit")
                local_exit = endings[0].astimezone(zone).replace(tzinfo=None)
            else:
                local_exit = exit_
            for local in locals_:
                overlap = False
                for day_offset in (-1, 0):
                    day = (local + timedelta(days=day_offset)).replace(
                        hour=0, minute=0, second=0, microsecond=0
                    )
                    for weekdays, begin, end in rules:
                        if day.weekday() in weekdays:
                            a = day + timedelta(minutes=begin)
                            b = day + timedelta(minutes=end + (1440 if end <= begin else 0))
                            local_end = (
                                min(local + step, local_exit) if clip_to_exit else local + step
                            )
                            if local < b and local_end > a:
                                overlap = True
                count += int(overlap)
            bar += step
        else:
            counts.append(count)
    return _bar_summary(counts, excluded, len(trades))


def compute_trade_metrics(*, deals, window_start, window_end, initial_capital,
                          chart_period, planned_risk=None, sessions=None, timezone=None,
                          broker_clock=None, capital_conflict=False, provenance=None,
                          native_trade_count=None, context_identity=None, window_clock=None):
    """Compute availability-tagged results from chronological deal mappings."""
    inputs = dict(deals=deals, window_start=window_start, window_end=window_end,
                  initial_capital=initial_capital, chart_period=chart_period,
                  planned_risk=planned_risk, sessions=sessions, timezone=timezone,
                  broker_clock=broker_clock, capital_conflict=capital_conflict,
                  native_trade_count=native_trade_count, context_identity=context_identity,
                  provenance=provenance, window_clock=window_clock)
    fingerprint = hashlib.sha256(json.dumps(
        {"formula_version": FORMULA_VERSION, "inputs": inputs},
        sort_keys=True, separators=(",", ":"), allow_nan=False,
    ).encode()).hexdigest()
    result = {"formula_version": FORMULA_VERSION, "input_fingerprint": fingerprint}
    if provenance is not None:
        result["provenance"] = provenance

    def window_time(value, boundary):
        parsed = _dt(value)
        if boundary.tzinfo is not None and parsed.tzinfo is None:
            if not broker_clock:
                raise ValueError("broker clock not evidenced")
            return broker_local_to_utc(parsed, BrokerClock.from_mapping(broker_clock))
        if boundary.tzinfo is None and parsed.tzinfo is not None:
            raise ValueError("incompatible timestamp clocks")
        return parsed

    if native_trade_count and native_trade_count > 0 and not deals:
        for name in ('trade_count', 'expectancy_r', 'sqn', 'runs_z',
                     'runs_probability_two_sided', 'exposure_pct', 'mean_bars_per_trade',
                     'monthly_returns'):
            result[name] = _unavailable('operaciones no retenidas')
        result['sharpe_monthly_annualized'] = _unavailable(
            'operaciones no retenidas', months_count=None)
        return result

    try:
        rows = [SimpleNamespace(**{**d, "time_value": d.get("time_utc"),
                                  "position_id": d.get("position_id")}) for d in deals]
        for d in rows:
            _dt(d.time_value)
        paired = pair_deals(rows)
        if not paired.pairing_ok:
            raise ValueError("pairing ambiguity")
        # Unclosed entries are not represented in PairingResult; compare volumes.
        for key in {(d.symbol, d.type) for d in rows if d.direction == "in"}:
            entered = sum(
                d.volume for d in rows if (d.symbol, d.type) == key and d.direction == "in"
            )
            closed = sum(t.volume for t in paired.trades if t.symbol == key[0] and
                         t.side == ("long" if key[1] == "buy" else "short"))
            if abs(entered - closed) > 1e-9:
                raise ValueError("unclosed position")
        trades = paired.trades
    except (ValueError, TypeError, AttributeError) as exc:
        for name in (
            "trade_count", "expectancy_r", "sqn", "runs_z", "runs_probability_two_sided",
            "exposure_pct", "mean_bars_per_trade",
        ):
            result[name] = _unavailable(str(exc))
        trades = None
    if trades is not None:
        entries = {d.deal_ticket: d for d in rows if d.direction == "in"}
        generations = {}
        open_volume = {}
        entry_generations = {}
        for row in sorted(rows, key=lambda item: item.seq):
            if row.position_id is None or row.type == "balance":
                continue
            side = row.type if row.direction == "in" else (
                "buy" if row.type == "sell" else "sell"
            )
            key = (row.symbol, side, row.position_id)
            if row.direction == "in":
                if open_volume.get(key, 0) <= 1e-9:
                    generations[key] = generations.get(key, 0) + 1
                entry_generations[row.deal_ticket] = generations[key]
                open_volume[key] = open_volume.get(key, 0) + row.volume
            elif row.direction == "out":
                open_volume[key] -= row.volume
        grouped = {}
        for t in trades:
            entry = entries[t.entry_deal_ticket]
            if entry.position_id is not None:
                identity = (t.symbol, t.side, "position", entry.position_id,
                            entry_generations[t.entry_deal_ticket])
            elif getattr(entry, "order_ticket", None):
                identity = (t.symbol, t.side, "order", entry.order_ticket)
            else:
                identity = (t.symbol, t.side, "entry", t.entry_deal_ticket)
            grouped.setdefault(identity, Decimal(0))
            grouped[identity] += sum(
                (Decimal(str(value)) for value in (t.profit, t.commission, t.swap)), Decimal(0)
            )
        profits = [float(value) for value in grouped.values()]
        n = len(profits)
        result["trade_count"] = _available(n)
        result["expectancy_r"] = (
            _available(statistics.mean(profits) / planned_risk, planned_risk=planned_risk)
            if n and planned_risk is not None and planned_risk > 0
            else _unavailable("planned risk or trades unavailable", planned_risk=planned_risk)
        )
        result["sqn"] = (
            _available(
                math.sqrt(min(n, 100)) * statistics.mean(profits) / statistics.stdev(profits),
                n_used=n,
            )
            if n >= 2 and statistics.stdev(profits)
            else _unavailable("insufficient trades or zero variance", n_used=n)
        )
        signs = [p > 0 for p in profits if p != 0]
        wins, losses = sum(signs), len(signs)-sum(signs)
        if wins and losses and len(signs) >= 2:
            total = len(signs)
            runs = 1 + sum(a != b for a,b in zip(signs, signs[1:], strict=False))
            mean = 1 + 2*wins*losses/total
            variance = 2*wins*losses*(2*wins*losses-total)/(total**2*(total-1))
            if variance > 0:
                z = (runs-mean)/math.sqrt(variance)
                result["runs_z"] = _available(z)
                result["runs_probability_two_sided"] = _available(math.erfc(abs(z)/math.sqrt(2)))
        if "runs_z" not in result:
            result["runs_z"] = _unavailable("insufficient win/loss variance")
            result["runs_probability_two_sided"] = _unavailable("insufficient win/loss variance")
        try:
            start, end = _window(window_start, window_end, window_clock)
            if start.tzinfo is not None and not broker_clock:
                raise ValueError('broker clock not evidenced')
            intervals = sorted(
                (max(start, window_time(t.entry_time, start)),
                 min(end, window_time(t.exit_time, end))) for t in trades
            )
            merged = []
            for a,b in intervals:
                if b <= a:
                    continue
                if merged and a <= merged[-1][1]:
                    merged[-1] = (merged[-1][0], max(b, merged[-1][1]))
                else:
                    merged.append((a,b))
            duration = sum((b - a).total_seconds() for a, b in merged)
            result["exposure_pct"] = _available(100 * duration / (end - start).total_seconds())
        except (ValueError, TypeError) as exc:
            result["exposure_pct"] = _unavailable(str(exc))
        try:
            bars = _bars(trades, sessions, timezone, chart_period, broker_clock)
            result["mean_bars_per_trade"] = _available(bars, approximate=True)
        except _BarsUnavailable as exc:
            result["mean_bars_per_trade"] = _unavailable(
                str(exc), approximate=True, excluded_trades=exc.excluded, n_used=exc.n_used
            )
        except (ValueError, TypeError) as exc:
            result["mean_bars_per_trade"] = _unavailable(str(exc), approximate=True)
    try:
        start, end = _window(window_start, window_end, window_clock)
        if start.tzinfo is not None and not broker_clock:
            raise ValueError('broker clock not evidenced')
        def broker_month_time(value):
            if value.tzinfo is None or not broker_clock:
                return value.replace(tzinfo=None)
            instant = value.astimezone(UTC)
            offset = BrokerClock.from_mapping(broker_clock).utc_offset_at(instant)
            return instant.replace(tzinfo=None) + offset

        local_start = broker_month_time(start)
        local_end = broker_month_time(end - timedelta(microseconds=1))
        current = local_start.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
        months = {}
        while current <= local_end:
            months[(current.year, current.month)] = Decimal(0)
            current = current.replace(
                year=current.year + (current.month == 12), month=current.month % 12 + 1
            )
        for d in deals:
            dt = broker_month_time(_dt(d["time_utc"]))
            comparable = window_time(d["time_utc"], start)
            if d["type"] != "balance" and start <= comparable < end:
                months.setdefault((dt.year, dt.month), Decimal(0))
                months[(dt.year, dt.month)] += sum(
                    (Decimal(str(d[k])) for k in ("profit", "commission", "swap")), Decimal(0)
                )
        months = dict(sorted(months.items()))
        values = list(months.values())
        result["monthly_returns"] = _available(
            [dict(year=y, month=m, net_change=float(v)) for (y, m), v in months.items()]
        )
        if len(values) < 3 or not initial_capital or statistics.stdev(values) == 0:
            result["sharpe_monthly_annualized"] = _unavailable(
                "insufficient months, capital or variance", months_count=len(values)
            )
        else:
            sharpe = float(statistics.mean(values) / statistics.stdev(values)) * math.sqrt(12)
            result["sharpe_monthly_annualized"] = _available(sharpe, months_count=len(values))
    except (ValueError, TypeError, KeyError) as exc:
        result["monthly_returns"] = _unavailable(str(exc))
        result["sharpe_monthly_annualized"] = _unavailable(str(exc), months_count=None)
    if capital_conflict:
        result["sharpe_monthly_annualized"] = _unavailable(
            "capital en conflicto", months_count=result["sharpe_monthly_annualized"]["months_count"]
        )
    return result
