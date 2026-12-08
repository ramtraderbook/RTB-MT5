"""Where generated operator reports live on disk.

A LEAF: this module imports nothing from `rtb`, exactly like
`rtb.serialization`, and for the same reason. Two packages that may not
import each other both need this one path.

- `rtb.reporting.sink` WRITES reports here.
- `rtb.api.routes.reports` SERVES them from here.

`CLAUDE.md` forbids `rtb.api` from loading `rtb.tester`, and
`rtb.reporting` reaches the tester -- so the API cannot import the
package that produces the reports it serves. Duplicating the path
expression on both sides would be the obvious workaround and the wrong
one: the two copies drift, and the failure mode is an API that serves an
empty list while reports pile up in a directory nobody reads. One leaf
both sides import keeps them honest without inverting any dependency.

NOTHING HERE CREATES ANYTHING. It answers "where", and the writer is
the only thing that makes the directory exist -- so a `GET /reports`
before the first report was ever generated sees a missing directory and
reports zero, rather than the API quietly creating an empty tree next to
the operator's data. `read_report_metrics()` does OPEN an existing
sidecar, which is a read and cannot materialise a tree; the invariant
that matters is the creating one, and it is intact.

The metrics sidecar lives here for exactly the reason the filename
parser does: both packages need it and neither may import the other.
"""

from __future__ import annotations

import json
import math
import re
from pathlib import Path

__all__ = [
    "DEFAULT_REPORT_BASE_URL",
    "DISTRIBUTION_LEVELS",
    "DISTRIBUTION_METRICS",
    "DISTRIBUTION_UNAVAILABLE_REASONS",
    "MONTE_CARLO_DISTRIBUTION_VERSION",
    "MONTE_CARLO_KEY",
    "MONTE_CARLO_SUFFIX",
    "METRICS_SUFFIX",
    "METRIC_FIELDS",
    "SEARCH_COST_FIELDS",
    "SEARCH_COST_KEY",
    "FUNNEL_SEARCH_COST_KEY",
    "SEARCH_COST_VERDICTS",
    "PHASE_CANDIDATE",
    "PHASE_DESIGN",
    "PIPELINE_STAGES",
    "PROVENANCE_EXPLORATORY",
    "PROVENANCE_KEY",
    "PROVENANCE_PIPELINE",
    "REPORTS_DIRECTORY_NAME",
    "REPORT_STAMP_FORMAT",
    "classify_report",
    "default_reports_root",
    "describe_slug",
    "is_servable_segment",
    "metrics_path_for",
    "monte_carlo_path_for",
    "parse_report_stem",
    "read_report_metrics",
    "read_report_provenance",
    "read_report_monte_carlo",
    "read_report_search_cost",
    "read_report_funnel_search_cost",
    "split_stage",
    "validate_monte_carlo_distribution",
]
"""Completed rather than extended. Both scanners already imported
`PIPELINE_STAGES`, `classify_report`, `read_report_provenance` and the
`PROVENANCE_*` constants, none of which this list named -- so it
described a public surface narrower than the one two packages depend on.
Adding four more names to an already-wrong list would have deepened the
gap."""

DEFAULT_REPORT_BASE_URL = "http://127.0.0.1:8010"
"""The single default HTTP authority for persisted report links."""

REPORTS_DIRECTORY_NAME = "reports"


_SERVABLE_SEGMENT = re.compile(r"[A-Za-z0-9._-]+")
"""What a path segment may contain to be BOTH written and served.

THE ONE PLACE THIS IS DECIDED. It used to be decided twice, and the two
decisions disagreed: `RunIdentity.slug` sanitised with `str.isalnum()`,
which is UNICODE-AWARE and therefore passes `n~`, `e'` and every other
Unicode letter through untouched, while `rtb.api.routes.reports` gated
serving on an ASCII-only class. So a campaign named
`20260804-eurusd-d1-senal-001` (with the tilde) produced a directory the
index listed with a clickable link that then 404'd -- measured, not
reasoned: that id survived `slug` byte-for-byte and failed the route.

ASCII, because that is the side that cannot move. The route's class is a
traversal ALLOW-list, and widening it to Unicode would mean admitting
every character a decoder might normalise into a separator -- trading a
dead link for a security question. Narrowing the writer costs nothing:
`rtb.identifiers` already requires ASCII at all three creation surfaces,
so no identifier this project mints is affected, and the ten directories
already on disk are ASCII too.

An ALLOW-list, never a deny-list, for the reason the route's own
docstring gives: a deny-list for traversal has to enumerate `..`, both slash
characters, URL-encodings of each, and whatever the next decoder
normalises into them.
"""


def is_servable_segment(name: str) -> bool:
    """Whether `name` can be served as a path segment under the reports
    root.

    `.` and `..` are refused explicitly: both match the character class
    and both are traversal. The route applies further gates this cannot
    (the `.html` suffix, and containment of the RESOLVED path, which is
    the only one that can see a symlink); this is the first of the three,
    not a replacement for them.
    """
    return name not in (".", "..") and bool(_SERVABLE_SEGMENT.fullmatch(name))


def default_reports_root() -> Path:
    """`backend/var/reports` under the repository root.

    `backend/var/` is already this project's home for generated
    artefacts and is already in `.gitignore`, so reports land beside the
    tester jobs they came from and never enter version control.

    Resolved from this module's own location rather than from the current
    working directory: the three composition roots are launched from
    wherever the operator happens to be standing, and a relative default
    would scatter reports across directories.
    """
    # <repo>/backend/src/rtb/reports_root.py -> <repo>/backend
    return Path(__file__).resolve().parents[2] / "var" / REPORTS_DIRECTORY_NAME


REPORT_STAMP_FORMAT = "%Y%m%d-%H%M%S"
"""How `rtb.reporting.sink.ReportWriter` stamps a report's filename.

A report is named `<stage>-<YYYYmmdd>-<HHMMSS>.html`, optionally with a
`-<n>` collision suffix. That shape is a CONTRACT between the writer and
every reader, which is why it and the parser below live in this leaf
rather than in either side.
"""


METRICS_SUFFIX = ".metrics.json"
"""The sidecar a written report carries its headline metrics in.

`<stem>.metrics.json`, beside `<stem>.html`. It exists because the index
lists reports by SCANNING A DIRECTORY, and the four numbers an operator
sorts on -- profit factor, drawdown, stagnation, trade count -- live
inside each report's embedded payload, several hundred kB down. Reading
every report on every listing would make a page load scale with the
archive; a sidecar is a few dozen bytes and is read in full.

Written by `ReportWriter.emit_backtest()` from the run's own summary,
and by `emit_grid()` from the structure's SELECTED POINT when it has one.

THE SECOND CASE WAS A DEFERRAL DRESSED AS A RULE. This module used to say
a structure writes no sidecar because it "has no single profit factor,
and inventing one by picking a point would be a fabricated number". The
first clause is true; the conclusion skipped a step. A grid does produce
one thing -- the point it selected -- and that point is a real measured
backtest which advances to every later stage. What makes a number
fabricated is standing for something it did not measure, not being one
of many; the row's own stage column says `optimization`, and the index
says once what an optimization row's metrics are.

A structure that selected NOTHING still writes none, and now for the
reason rather than by convention: there is no chosen point for the
numbers to be about.

NOT SERVABLE, and that falls out of the existing gates rather than
needing a new one: `rtb.api.routes.reports` lists and serves `.html`
only, so a sidecar is invisible to every HTTP client. It is read
server-side, by the two scanners, and nowhere else.
"""

METRIC_FIELDS = (
    "profit_factor",
    "return_to_max_drawdown",
    "max_drawdown_percent",
    "max_stagnation_days",
    "trade_count",
)
"""What a sidecar carries, named exactly as `PerformanceSummary` does.

Same spelling on purpose: these values are COPIED from that dataclass and
never recomputed, so a reader tracing a number back finds one definition
rather than two that agree today. `CLAUDE.md` is explicit that hand-
computing any of them is how runs drift.

PRESENCE IS "ANY OF THE FOUR", never one nominated field. A first draft
made `trade_count` the signal, on the reasoning that it is the only one
`PerformanceSummary` types as non-optional -- true of what the WRITER
emits, and irrelevant to what a READER may find. This function drops
corrupt keys individually, so a sidecar whose `trade_count` alone is
unreadable still yields three good numbers; keying presence on that one
field then threw all three away and rendered the row as having no
sidecar at all. The narrower signal contradicted this module's own
one-field-at-a-time rule at the layer above it.
"""

SEARCH_COST_KEY = "search_cost"
FUNNEL_SEARCH_COST_KEY = "funnel_search_cost"
SEARCH_COST_FIELDS = (
    "verdict",
    "trade_count",
    "trial_count",
    "sharpe_per_trade",
    "undeflated_confidence",
    "selection_bar",
    "deflated_confidence",
    "approximate",
    "measurable",
    "charged",
    "confident",
)
SEARCH_COST_VERDICTS = frozenset(
    {"unmeasurable", "uncharged", "impossible_count", "clears", "below"}
)
_SEARCH_COST_COUNTS = frozenset({"trade_count", "trial_count"})
_SEARCH_COST_NUMBERS = frozenset(
    {
        "sharpe_per_trade",
        "undeflated_confidence",
        "selection_bar",
        "deflated_confidence",
    }
)
_SEARCH_COST_FLAGS = frozenset({"approximate", "measurable", "charged", "confident"})


PIPELINE_STAGES = frozenset(
    {
        "smoke",
        "in-sample",
        "optimization",
        "winner-revalidation",
        "out-of-sample",
        "walk-forward",
        "true-walk-forward",
        "sensitivity",
        "monte-carlo",
        "approved-for-demo",
    }
)
"""The stage names `rtb.orchestrator.driver` emits, and no others.

`approved-for-demo` is the TERMINAL one: the summary the driver writes
when a candidate reaches `APPROVED_FOR_DEMO`. It is a pipeline stage in
the sense that matters here -- nothing but the state machine can produce
it -- so the index lists it in the gated block beside the seven runs it
summarises.

RESERVED. Every one of these is written by the campaign state machine
after a gate ran; anything else in a report's stage position is a name a
HUMAN chose for a hand-driven run. That distinction is the whole reason
this set exists: on this operator's machine one candidate accumulated 66
reports of which exactly ONE was a pipeline stage, and the index drew all
66 identically -- so 65 exploratory tanteos and one gated measurement
looked like the same kind of evidence.

Lives in this leaf because BOTH scanners need it and neither package may
import the other, exactly like the filename contract above it. A second
copy would be a second contract, which `parse_report_stem` already taught
this project costs about a day.
"""

def split_stage(stage: str | None) -> tuple[str | None, str | None]:
    """`(base_stage, variant)` from what a report's name records.

    `in-sample-ec50` -> `("in-sample", "ec50")`; `in-sample` ->
    `("in-sample", None)`; `trendfilter-2021-2023-sma50` ->
    `("trendfilter-2021-2023-sma50", None)`.

    ONE FIELD WAS DOING FIVE JOBS. `stage` is free text, and across 129
    reports on this operator's machine it accumulated more than ninety
    distinct values -- of which exactly eight are the reserved names
    above. The other eighty encoded, all in the same position and with no
    convention, the parameter that was varied (`sl30`, `sma200`,
    `ec100`), the window (`2018-2020`, `2026-ytd`), the direction
    (`long-only`), the risk (`risk50`), and per-session prefixes
    (`sig-`, `outperiod-`). An operator could not tell at a glance what
    any row was, and neither could the next agent.

    THE SPLIT IS RETROACTIVE, which is why it is derived from the name
    rather than stored. Every report already on disk gets a readable
    stage and variant with nothing re-run -- the same reason
    `classify_report()` keeps a name-based fallback. A stage that begins
    with a reserved name followed by `-` is that stage, varied; anything
    else is left WHOLE, because a name this function does not recognise
    is a name a human chose and chopping it at the first dash would
    invent a structure it never had.

    ORDER AGAINST `classify_report()` IS LOAD-BEARING, and getting it
    backwards silently promotes evidence. Classification must be
    computed from the FULL recorded stage, BEFORE this function runs:
    `in-sample-ec50` is exploratory precisely because it is not the
    reserved name, and handing the split base to `classify_report()`
    would return `pipeline` for a hand-driven tanteo -- lending a gate's
    authority to a run no gate ever saw. `backend/tests/test_reports_
    root_naming.py::TestSplittingAStageNeverPromotesIt` pins that a
    variant never classifies as pipeline.
    """
    if stage is None:
        return None, None
    # LONGEST MATCH FIRST. No reserved name is currently a prefix of
    # another, so the order is not observable today -- but sorting by
    # length costs nothing and stops a future name like `in-sample-oos`
    # from being shadowed by `in-sample` depending on set iteration
    # order, which is not stable across runs.
    for reserved in sorted(PIPELINE_STAGES, key=len, reverse=True):
        if stage == reserved:
            return stage, None
        prefix = f"{reserved}-"
        if stage.startswith(prefix):
            variant = stage[len(prefix) :]
            # A trailing dash leaves an empty variant, which is not a
            # variant -- report the stage whole rather than inventing an
            # empty label the page would render as a blank cell.
            return (reserved, variant) if variant else (stage, None)
    return stage, None


PHASE_CANDIDATE = "candidate"
PHASE_DESIGN = "design"

_CANDIDATE_SUFFIX = re.compile(r"-c\d+$")
"""A slug that names a CANDIDATE rather than a design or campaign.

A candidate id conventionally ends `-c001` and an id that never reached
a candidate keeps the plain `-001`. So the two differ by ONE CHARACTER,
and that is what an operator was reading when they asked why the index
listed the same thing twice.

A CONVENTION, NOT A RULE, and this docstring claimed otherwise until it
was checked: nothing mints the `c`. `freeze_and_mint` takes the
candidate id from its caller and `rtb.identifiers.IDENTIFIER_PATTERN`
does not require one, so an operator who types `...-002` for a candidate
gets a directory this reads as a design. Correct for all 17 directories
on the operator's tree; a habit the badge reports, not a fact it can
verify. Say "parece" in the copy, never "es".
"""

_TITLED_SLUG = re.compile(
    r"^(?P<day>\d{8})-(?P<symbol>[A-Za-z0-9]+)-(?P<period>[A-Za-z]{1,2}\d{1,2})-(?P<idea>.+?)-c?\d+$"
)
"""The date-first identifier convention, as much of it as a title needs.

`20260805-eurusd-h4-turtle-donchian-c001` -> EURUSD / H4 /
turtle-donchian. The period is shape-checked (`h4`, `m15`, `d1`) rather
than matched against the MT5 vocabulary, because this module is a LEAF
and may import nothing from `rtb` -- a copied timeframe list would be a
second contract, which is the failure this file exists to prevent.

A slug that does not match gets NO title, deliberately. Ten directories
here predate the convention (`eurusd-h1-rsi2-connors-001`), and a
loose parse that produced a confident wrong title would be worse than
showing the id an operator can already read.
"""


def describe_slug(slug: str) -> tuple[str | None, str | None]:
    """`(title, phase)` for a report directory, for the index heading.

    WHAT THIS FIXES: the heading was the raw slug, so one idea appeared
    as two adjacent groups whose names differed by a single `c` --
    `...-turtle-donchian-001` holding the smoke and diagnostic runs, and
    `...-turtle-donchian-c001` holding the in-sample measurements. Those
    are the two halves of this project's own central distinction (a
    VERIFICATION run is not a MEASUREMENT run), and nothing on screen
    said so; they read as a duplicate, or a typo.

    Phase is derived from the `-cNNN` suffix alone, so it answers for
    every slug shape including the pre-convention ones. Title needs the
    full date-first convention and is `None` otherwise -- the two are
    computed independently on purpose, since a directory whose title
    cannot be read still has a knowable phase.

    `design` IS THE NEGATION of that suffix and therefore a default, not
    a reading. `RunIdentity.slug` falls back to a bare symbol and finally
    to `"unidentified"`, and both land here as `design` -- a directory
    that is neither. The copy this feeds must not claim more than "no
    candidate id in the name".

    THE DATE IS IN THE TITLE because without it the title is not unique.
    Measured on the operator's tree: `20260804-xauusd-h4-macd-rsi-001`
    and `20260805-xauusd-h4-macd-rsi-002` are two DIFFERENT campaigns of
    the same idea, and dropping the date rendered both headings
    identically -- trading "unique but unreadable" for "readable but
    ambiguous", which is not a trade worth making. The date is also what
    the date-first convention exists for: an alphabetical listing that
    is also chronological.

    Returns strings the CALLER localises. This leaf owns the rule, never
    the wording: `rtb.api` and `rtb.reporting` both import it and only
    one of them has a copy deck.
    """
    phase = PHASE_CANDIDATE if _CANDIDATE_SUFFIX.search(slug) else PHASE_DESIGN
    match = _TITLED_SLUG.match(slug)
    if match is None:
        return None, phase
    day = match.group("day")
    date = f"{day[:4]}-{day[4:6]}-{day[6:]}"
    symbol = match.group("symbol").upper()
    period = match.group("period").upper()
    return f"{date} · {symbol} {period} · {match.group('idea')}", phase


PROVENANCE_PIPELINE = "pipeline"
PROVENANCE_EXPLORATORY = "exploratory"
PROVENANCE_KEY = "provenance"
"""How a sidecar records WHO emitted the report.

The name set above classifies correctly for every report already on
disk, which is why it is the fallback and not the afterthought. What it
cannot see is a hand-driven run that BORROWED a reserved name -- `python
-m rtb.reporting ... --stage in-sample` produces a report the name rule
calls a pipeline stage while no gate ever ran. Only the emitter knows,
so the emitter records it.

Deliberately NOT in `METRIC_FIELDS`: that tuple is derived from in three
places and means "a number copied from `PerformanceSummary`". Provenance
is neither a number nor a measurement.
"""


def read_report_provenance(report_path: Path) -> str | None:
    """Who emitted `report_path`, or `None` when the sidecar cannot say.

    `None` is the COMMON case and is not a failure: robustness pages
    write no sidecar at all, a grid that selected nothing writes none,
    and every report generated before this key existed has one without
    it. Each of those falls back to the name rule, which is what the name
    rule is for.

    Fail-soft in the same way and for the same reason as
    `read_report_metrics()`: an unreadable sidecar costs a badge on a
    listing, and a listing that raises is worth less than one that is
    imprecise.
    """
    try:
        raw = metrics_path_for(report_path).read_text(encoding="utf-8")
    except (OSError, ValueError):
        return None
    try:
        payload = json.loads(raw)
    except (TypeError, ValueError):
        return None
    if not isinstance(payload, dict):
        return None
    value = payload.get(PROVENANCE_KEY)
    if value in (PROVENANCE_PIPELINE, PROVENANCE_EXPLORATORY):
        return value
    return None


def classify_report(stage: str | None, provenance: str | None) -> str:
    """`pipeline` or `exploratory`, preferring what the emitter recorded.

    TWO LAYERS, IN THIS ORDER, and the order is the point. Recorded
    provenance is authoritative because only the emitter can know it. The
    reserved-name set is the fallback because it works RETROACTIVELY: it
    classifies every report already on disk without re-running anything,
    which recorded provenance by definition cannot.

    An unknown stage with no provenance is `exploratory`, which is the
    fail-safe direction: calling a hand-driven run a pipeline stage
    lends it authority it does not have, and the reverse merely
    understates a report whose name already says what it is.
    """
    if provenance in (PROVENANCE_PIPELINE, PROVENANCE_EXPLORATORY):
        return provenance
    return PROVENANCE_PIPELINE if stage in PIPELINE_STAGES else PROVENANCE_EXPLORATORY


def metrics_path_for(report_path: Path) -> Path:
    """The sidecar beside `report_path`.

    Derived from the report's own path, so the `-<n>` collision suffix
    the writer may have appended is carried along automatically and two
    reports written in the same second cannot share one sidecar.
    """
    return report_path.with_name(f"{report_path.stem}{METRICS_SUFFIX}")


def read_report_metrics(report_path: Path) -> dict[str, float | int] | None:
    """The sidecar's metrics, or `None` when there is nothing readable.

    FAIL-SOFT IN EVERY DIRECTION, and that is the whole design. This is
    decoration on a listing whose real job is to be clickable: a missing,
    truncated, hand-edited or non-JSON sidecar must cost four columns on
    one row, never the listing.

    BOTH `OSError` AND `ValueError` GUARD THE READ, and the second one is
    not belt-and-braces. A first draft caught `OSError` alone, which
    looks exhaustive for a file read and is not:
    `read_text(encoding="utf-8")` raises `UnicodeDecodeError` on invalid
    bytes, and that is a `ValueError`, not an `OSError`. Nothing caught
    it, so it propagated out of `list_reports` and answered the ENTIRE
    `GET /reports` with a 500 -- and `_refresh_index` then swallowed the
    same exception on every later emission, so `index.html` silently
    stopped being rebuilt until the offending file was deleted by hand.
    Reachable without any exotic input: an operator opening a sidecar in
    Notepad and saving it as ANSI with one accented character produces
    exactly those bytes.

    Values are admitted only as real numbers. `bool` is excluded
    explicitly because it is a subclass of `int` in Python, and `True`
    reaching the page as a trade count of `1` is the kind of quiet wrong
    number this project treats as worse than a visible gap. A key whose
    value is anything else is dropped individually rather than voiding
    the whole sidecar -- one corrupt field should not hide three good
    ones.

    A key that is absent, or explicitly `null`, is simply not in the
    returned mapping. The caller renders a missing key as a dash; `None`
    here means "no sidecar", which is the stronger and different claim
    the index uses to drop the columns entirely.

    NON-FINITE VALUES ARE DROPPED, and they are reachable: Python's
    `json` emits and accepts the bare tokens `NaN` and `Infinity`, which
    are not JSON at all but are exactly what a naive round-trip of an
    undefined ratio would produce. The writer refuses to emit one, so a
    sidecar carrying it was written by something else -- and an operator
    reading `Infinity` in a profit-factor column would take it for a
    measurement rather than for the absent value it stands in for.
    """
    try:
        raw = metrics_path_for(report_path).read_text(encoding="utf-8")
    except (OSError, ValueError):
        return None
    try:
        payload = json.loads(raw)
    except ValueError:
        return None
    if not isinstance(payload, dict):
        return None
    metrics: dict[str, float | int] = {}
    for field in METRIC_FIELDS:
        value = payload.get(field)
        if isinstance(value, bool) or not isinstance(value, int | float):
            continue
        if not math.isfinite(value):
            continue
        # A COUNT MUST ARRIVE AS AN INTEGER. Dropped rather than coerced,
        # and this is not pedantry: `rtb.api.models.ReportResponse` types
        # `trade_count` as `int | None`, and Pydantic's lax mode raises on
        # a fractional float -- so a single hand-edited `30.5` would fail
        # the ENTIRE listing rather than one cell. Everything else in this
        # function degrades one field at a time; this keeps that promise
        # true at the one field whose consumer is strict.
        if field == "trade_count" and not isinstance(value, int):
            continue
        metrics[field] = value
    return metrics


def read_report_search_cost(report_path: Path) -> dict[str, object] | None:
    """Read the additive search-cost object without risking the listing.

    The outer sidecar and nested value must both be mappings.  Fields are
    admitted independently: exact booleans only, allowed verdict strings,
    integer counts, and finite numeric measurements.  A malformed sibling
    therefore cannot hide evidence that was still readable.

    Deflated confidence is a paired claim.  It survives only with a positive
    trial count, an undeflated confidence, and the explicit approximation
    caveat.  Inconsistent affirmative status flags are suppressed with it.
    """
    try:
        raw = metrics_path_for(report_path).read_text(encoding="utf-8")
        payload = json.loads(raw)
    except (OSError, TypeError, ValueError):
        return None
    if not isinstance(payload, dict):
        return None
    nested = payload.get(SEARCH_COST_KEY)
    if not isinstance(nested, dict):
        return None

    return _parse_search_cost(nested)


def _parse_search_cost(nested: dict[str, object]) -> dict[str, object]:
    """Validate shared significance fields without importing the reporting package."""
    result: dict[str, object] = {}
    verdict = nested.get("verdict")
    if isinstance(verdict, str) and verdict in SEARCH_COST_VERDICTS:
        result["verdict"] = verdict
    for field in _SEARCH_COST_COUNTS:
        value = nested.get(field)
        if isinstance(value, int) and not isinstance(value, bool):
            result[field] = value
    for field in _SEARCH_COST_NUMBERS:
        value = nested.get(field)
        if isinstance(value, int | float) and not isinstance(value, bool):
            if math.isfinite(value):
                result[field] = float(value)
    for field in _SEARCH_COST_FLAGS:
        value = nested.get(field)
        if type(value) is bool:
            result[field] = value

    paired = (
        isinstance(result.get("trial_count"), int)
        and result["trial_count"] > 0  # type: ignore[operator]
        and "undeflated_confidence" in result
        and result.get("approximate") is True
    )
    if not paired:
        result.pop("deflated_confidence", None)
        if result.get("charged") is True:
            result.pop("charged")
        if result.get("confident") is True:
            result.pop("confident")
    return result


def read_report_funnel_search_cost(report_path: Path) -> dict[str, object] | None:
    """Read and validate the separate funnel evidence, failing closed on ambiguity."""
    try:
        payload = json.loads(metrics_path_for(report_path).read_text(encoding="utf-8"))
    except (OSError, TypeError, ValueError):
        return None
    if not isinstance(payload, dict) or not isinstance(payload.get(FUNNEL_SEARCH_COST_KEY), dict):
        return None
    nested = payload[FUNNEL_SEARCH_COST_KEY]
    if nested.get("source") != "funnel-grid":
        return None
    parsed = _parse_search_cost(nested)
    selection = nested.get("selection_counts")
    validation = nested.get("validation_counts")
    selection_keys = {"screening_model1_m1_ohlc", "winner_revalidation_model4",
                      "wfo_selection_model4"}
    validation_keys = {"wfo_validation_model4", "final_oos_model4"}

    def valid_counts(value: object, allowed: set[str]) -> bool:
        return (isinstance(value, dict) and set(value) <= allowed
                and all(type(count) is int and count >= 0 for count in value.values()))

    count = parsed.get("trial_count")
    complete = (
        nested.get("status") == "complete"
        and valid_counts(selection, selection_keys)
        and valid_counts(validation, validation_keys)
        and type(count) is int and count > 0
        and sum(selection.values()) == count
        and selection.get("screening_model1_m1_ohlc", 0) > 0
        and selection.get("winner_revalidation_model4", 0) > 0
    )
    reason = nested.get("reason")
    if not complete:
        parsed["trial_count"] = None
        parsed.pop("deflated_confidence", None)
        parsed.pop("selection_bar", None)
        parsed["charged"] = False
        parsed["confident"] = False
    return {
        "source": "funnel-grid", "status": "complete" if complete else "unavailable",
        "reason": None if complete else (
            reason if isinstance(reason, str) and reason else "funnel search evidence is incomplete"
        ),
        "selection_counts": selection if complete else {},
        "validation_counts": validation if complete else {},
        **{field: parsed.get(field) for field in SEARCH_COST_FIELDS},
    }


def parse_report_stem(stem: str) -> tuple[str | None, str | None]:
    """`(stage, generated_at)` from a report filename stem.

    `in-sample-20260803-120000` -> `("in-sample", "2026-08-03 12:00:00")`.
    Returns `(None, None)` for a stem that does not carry the shape --
    a file copied in by hand, or renamed. Such a file is still listed
    and still servable; what could not be read is reported as unknown
    rather than guessed at.

    SHARED, and that sharing is the point. `rtb.api` may not import
    `rtb.reporting`, so both sides read this filename independently --
    and when they each had their own parser they immediately disagreed:
    one reported the stage of `smoke-20260803-133000` as `smoke`, the
    other as `smoke-20260803`, and the operator saw the second one. One
    function in a leaf both may import removes the failure mode instead
    of documenting it.

    Parsed from the NAME rather than read from the file's mtime,
    deliberately: a report that was copied or restored carries a
    meaningless mtime, and the operator reads this column to tell two
    attempts of the same candidate apart.
    """
    stage, day, clock = _split_stem(stem)
    if stage is None:
        return None, None
    return (
        stage,
        f"{day[:4]}-{day[4:6]}-{day[6:]} {clock[:2]}:{clock[2:4]}:{clock[4:]}",
    )


def _split_stem(stem: str) -> tuple[str | None, str, str]:
    """`(stage, yyyymmdd, hhmmss)`, tolerating the collision suffix.

    THE SUFFIX IS PART OF THE CONTRACT, and a first draft of this parser
    forgot it: `_target()` appends `-2`, `-3`, ... when two emissions
    land in the same wall-clock second, and `in-sample-20260803-120000-2`
    split from the right yields `120000` where the date should be. The
    parser returned "unknown" for exactly the retry-and-rerun cases the
    suffix exists to preserve, so the operator saw two dashes on the one
    file whose provenance they were trying to establish.

    Handled by peeling a trailing all-digit group only when what remains
    still ends in the stamp shape, so a stage that genuinely ends in a
    number is not mistaken for a suffix.
    """
    parts = stem.rsplit("-", 2)
    if len(parts) == 3:
        stage, day, clock = parts
        if stage and _is_stamp(day, clock):
            return stage, day, clock
    # Retry once, peeling a `-<n>` collision suffix.
    head, separator, tail = stem.rpartition("-")
    if separator and tail.isdigit():
        parts = head.rsplit("-", 2)
        if len(parts) == 3:
            stage, day, clock = parts
            if stage and _is_stamp(day, clock):
                return stage, day, clock
    return None, "", ""


def _is_stamp(day: str, clock: str) -> bool:
    return len(day) == 8 and len(clock) == 6 and day.isdigit() and clock.isdigit()


# --------------------------------------------------------------------------
# Monte Carlo metric distribution (T4.2): ONE contract for the engine that
# writes it, the gate/reload/recall that read it, and both report scanners.
# --------------------------------------------------------------------------

MONTE_CARLO_DISTRIBUTION_VERSION = 1
"""The only declared `MonteCarloResult.distribution` version that is read."""

DISTRIBUTION_LEVELS = (50, 60, 70, 80, 90, 92, 95, 97, 98, 99)
"""Confidence levels of the comparison table. A level L reads percentile L of
an adverse metric (upper tail) and percentile 100 - L of a favorable one
(lower tail), so every column states the same "at least this bad, L % of the
time" claim. `worst_observed` is the sampled extreme, never a 100 % bound."""

DISTRIBUTION_METRICS = (
    ("net_profit", "account_currency", "lower"),
    ("net_profit_pct", "percent_of_initial_capital", "lower"),
    ("max_drawdown", "account_currency", "upper"),
    ("max_drawdown_pct", "percent_of_initial_capital", "upper"),
    ("profit_factor", "ratio", "lower"),
    ("win_rate_pct", "percent_of_kept_trades", "lower"),
    ("return_to_drawdown", "ratio", "lower"),
    ("max_losing_streak", "kept_trades", "upper"),
    ("expectancy", "account_currency_per_kept_trade", "lower"),
    ("stagnation", "trade_slots", "upper"),
)
"""`(name, unit, tail)` in table order. Each metric is computed per simulation
before any quantile, so a ratio row is never a ratio of two quantiles, and
each row is MARGINAL: its cells come from different simulations."""

DISTRIBUTION_UNAVAILABLE_REASONS = frozenset(
    {"no_kept_trades", "no_losing_trades", "zero_drawdown"}
)
"""Why a simulation leaves a metric undefined (zero denominator or no kept
trade). Undefined samples are counted, never replaced by zero or infinity."""

_DISTRIBUTION_KEYS = frozenset({"version", "levels", "capital", "metrics"})
_DISTRIBUTION_METRIC_KEYS = frozenset(
    {
        "name",
        "unit",
        "tail",
        "original",
        "original_unavailable_reason",
        "quantiles",
        "worst_observed",
        "evaluated",
        "defined",
        "unavailable",
        "unavailable_reasons",
    }
)

MONTE_CARLO_SUFFIX = ".monte-carlo.json"
"""The Monte Carlo sidecar beside a `monte-carlo` report page. Separate from
the ordinary `.metrics.json` on purpose: simulated quantiles must never land
in the backtest scalar columns `METRIC_FIELDS` names."""

MONTE_CARLO_KEY = "monte_carlo"
_MONTE_CARLO_SIDECAR_KEYS = frozenset(
    {
        "version",
        "n_simulations",
        "currency",
        "risk_of_ruin",
        "prob_end_negative",
        "risk_policy",
        "cost_stress",
        "distribution",
    }
)


def _is_count(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value >= 0


def _is_finite_number(value: object) -> bool:
    return (
        isinstance(value, int | float)
        and not isinstance(value, bool)
        and math.isfinite(value)
    )


def validate_monte_carlo_distribution(value: object) -> dict[str, object]:
    """Return `value` when it is an exact version-1 distribution, else raise.

    STRICT, unlike the fail-soft scalar readers above: a declared extension
    that does not match its contract is CORRUPTED evidence, and displaying
    part of it would present a number nobody measured. Callers decide how a
    refusal surfaces (a recall `MalformedRow`, a report "malformed" state).
    """
    if not isinstance(value, dict) or set(value) != _DISTRIBUTION_KEYS:
        raise ValueError("Monte Carlo distribution must have exactly the version-1 keys")
    if value["version"] != MONTE_CARLO_DISTRIBUTION_VERSION or isinstance(
        value["version"], bool
    ):
        raise ValueError(f"unsupported Monte Carlo distribution version {value['version']!r}")
    if value["levels"] != list(DISTRIBUTION_LEVELS):
        raise ValueError("Monte Carlo distribution levels are not the declared levels")
    capital = value["capital"]
    if (
        not isinstance(capital, dict)
        or set(capital) != {"amount", "basis"}
        or capital["basis"] != "initial_capital"
        or not _is_finite_number(capital["amount"])
        or capital["amount"] <= 0
    ):
        raise ValueError("Monte Carlo distribution capital must be a positive initial capital")
    metrics = value["metrics"]
    if not isinstance(metrics, list) or len(metrics) != len(DISTRIBUTION_METRICS):
        raise ValueError("Monte Carlo distribution must list every declared metric")
    evaluated: int | None = None
    for item, (name, unit, tail) in zip(metrics, DISTRIBUTION_METRICS, strict=True):
        if not isinstance(item, dict) or set(item) != _DISTRIBUTION_METRIC_KEYS:
            raise ValueError(f"Monte Carlo metric {name!r} has unexpected keys")
        if (item["name"], item["unit"], item["tail"]) != (name, unit, tail):
            raise ValueError(f"Monte Carlo metric {name!r} has a wrong name, unit or tail")
        counts = (item["evaluated"], item["defined"], item["unavailable"])
        if not all(_is_count(count) for count in counts) or item["evaluated"] <= 0:
            raise ValueError(f"Monte Carlo metric {name!r} has malformed counts")
        if item["defined"] + item["unavailable"] != item["evaluated"]:
            raise ValueError(f"Monte Carlo metric {name!r} counts do not add up")
        if evaluated is not None and item["evaluated"] != evaluated:
            raise ValueError("Monte Carlo metrics disagree on the simulation count")
        evaluated = item["evaluated"]
        reasons = item["unavailable_reasons"]
        if (
            not isinstance(reasons, dict)
            or not set(reasons) <= DISTRIBUTION_UNAVAILABLE_REASONS
            or not all(_is_count(count) and count > 0 for count in reasons.values())
            or sum(reasons.values()) != item["unavailable"]
        ):
            raise ValueError(f"Monte Carlo metric {name!r} has malformed unavailable reasons")
        quantiles = item["quantiles"]
        if not isinstance(quantiles, list) or len(quantiles) != len(DISTRIBUTION_LEVELS):
            raise ValueError(f"Monte Carlo metric {name!r} must list one value per level")
        worst = item["worst_observed"]
        if item["defined"] == 0:
            if any(entry is not None for entry in quantiles) or worst is not None:
                raise ValueError(f"Monte Carlo metric {name!r} has values but no defined sample")
        else:
            if not all(_is_finite_number(entry) for entry in quantiles) or not _is_finite_number(
                worst
            ):
                raise ValueError(f"Monte Carlo metric {name!r} values must be finite numbers")
            ordered = [*quantiles, worst]
            pairs = zip(ordered, ordered[1:], strict=False)
            if tail == "upper" and any(later < earlier for earlier, later in pairs):
                raise ValueError(f"Monte Carlo metric {name!r} upper tail is not monotonic")
            if tail == "lower" and any(later > earlier for earlier, later in pairs):
                raise ValueError(f"Monte Carlo metric {name!r} lower tail is not monotonic")
        original = item["original"]
        reason = item["original_unavailable_reason"]
        if original is None:
            if reason not in DISTRIBUTION_UNAVAILABLE_REASONS:
                raise ValueError(f"Monte Carlo metric {name!r} original needs a reason")
        elif not _is_finite_number(original) or reason is not None:
            raise ValueError(f"Monte Carlo metric {name!r} original is malformed")
    return value


def monte_carlo_path_for(report_path: Path) -> Path:
    """The Monte Carlo sidecar beside `report_path` (same stem rule)."""
    return report_path.with_name(f"{report_path.stem}{MONTE_CARLO_SUFFIX}")


def _validate_monte_carlo_sidecar(payload: object) -> dict[str, object]:
    if not isinstance(payload, dict) or set(payload) != _MONTE_CARLO_SIDECAR_KEYS:
        raise ValueError("Monte Carlo sidecar has unexpected keys")
    if payload["version"] != MONTE_CARLO_DISTRIBUTION_VERSION:
        raise ValueError("unsupported Monte Carlo sidecar version")
    if not _is_count(payload["n_simulations"]) or payload["n_simulations"] <= 0:
        raise ValueError("Monte Carlo sidecar simulation count is malformed")
    currency = payload["currency"]
    if currency is not None and (not isinstance(currency, str) or not currency.strip()):
        raise ValueError("Monte Carlo sidecar currency is malformed")
    for key in ("risk_of_ruin", "prob_end_negative"):
        value = payload[key]
        if not _is_finite_number(value) or not 0.0 <= value <= 1.0:
            raise ValueError(f"Monte Carlo sidecar {key} is malformed")
    for key in ("risk_policy", "cost_stress"):
        if payload[key] is not None and not isinstance(payload[key], dict):
            raise ValueError(f"Monte Carlo sidecar {key} must be an object or null")
    distribution = validate_monte_carlo_distribution(payload["distribution"])
    if distribution["metrics"][0]["evaluated"] != payload["n_simulations"]:  # type: ignore[index]
        raise ValueError("Monte Carlo sidecar simulation count disagrees with its distribution")
    return payload


def read_report_monte_carlo(report_path: Path) -> dict[str, object] | None:
    """The Monte Carlo sidecar as `{"status": ...}`, or `None` when absent.

    `None` means no sidecar -- every report but a T4.2 `monte-carlo` page,
    and older Monte Carlo pages, which must read as "not recorded" rather
    than as anything computed now. A sidecar that exists but does not match
    the contract is `{"status": "malformed"}`: shown as corrupted, never
    partly rendered. A valid one is `{"status": "recorded", ...payload}`.
    """
    path = monte_carlo_path_for(report_path)
    try:
        raw = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return None
    except (OSError, ValueError):
        return {"status": "malformed"}
    try:
        payload = _validate_monte_carlo_sidecar(json.loads(raw))
    except (ValueError, TypeError, KeyError, IndexError):
        return {"status": "malformed"}
    return {"status": "recorded", **payload}
