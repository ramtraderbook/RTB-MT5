"""Tests for the report index's metric sidecar (`.metrics.json`).

The index used to list four facts about a report -- stage, stamp, size,
link -- none of which say whether the run was any good. The four numbers
an operator actually sorts on live several hundred kB inside each
report's embedded payload, so they are copied out to a small sidecar at
write time and read back by the two directory scanners.

Structured around the failure modes that arrangement invites, because
each one has a precedent in this repository:

- THE TWO SCANNERS DRIFT. `rtb.api` may not import `rtb.reporting`, so
  the live listing and the embedded snapshot are assembled by different
  code. When they each parsed the filename their own way they disagreed
  within a day (`parse_report_stem`'s docstring). One renderer draws
  both, so a shape mismatch is a table that changes columns the moment
  the fetch lands.
- A DECORATION FAILS THE THING IT DECORATES. A corrupt or hand-edited
  sidecar must cost four cells, never the listing and never the report.
- A MISSING MEASUREMENT RENDERS AS A NUMBER. The package's standing rule:
  a value that is not measurable must never appear as a zero, and
  `Infinity` must never appear as a profit factor.
- A COUNTED FIELD IS NEVER DRAWN. `TestThePageAndTheTerminalAgree` pins
  the same class for the backtest page; the index needs its own, because
  its payload and its renderer are likewise separate files.
"""

from __future__ import annotations

import dataclasses
import json
import re
from datetime import datetime
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from rtb.api.app import create_app
from rtb.api.deps import ApiSettings
from rtb.api.models import ReportResponse
from rtb.reporting import ReportWriter, RunIdentity
from rtb.reporting.index_page import ReportEntry, _row
from rtb.reporting.models import GridPoint, GridSummary
from rtb.reporting.sink import scan_reports
from rtb.reports_root import (
    METRIC_FIELDS,
    METRICS_SUFFIX,
    PROVENANCE_EXPLORATORY,
    PROVENANCE_KEY,
    PROVENANCE_PIPELINE,
    SEARCH_COST_KEY,
    classify_report,
    metrics_path_for,
    read_report_metrics,
    read_report_provenance,
)
from rtb.tester.performance import summarize_backtest_report
from rtb.tester.report import BacktestMetrics, BacktestReport
from rtb.tester.report import TesterDeal as _TesterDeal
from tests.test_reporting import proof_for_session

CLOCK = datetime(2026, 8, 3, 12, 0, 0)

PAGE_JS = (
    Path(__file__).resolve().parents[2] / "frontend" / "report" / "index" / "page.js"
)


# --------------------------------------------------------------------------
# fixtures
# --------------------------------------------------------------------------


def _round_trip(number: int, *, profit: float) -> list[_TesterDeal]:
    """One entry deal and one closing deal, at a running balance."""
    balance = 10_000.0 + profit * number
    common = {
        "symbol": "EURUSD",
        "order": number,
        "commission": 0.0,
        "swap": 0.0,
        "comment": "",
        "volume": 0.1,
    }
    return [
        _TesterDeal(
            time=datetime(2024, 1, number),
            deal=number * 2,
            type="buy",
            direction="in",
            price=1.1,
            profit=0.0,
            balance=balance - profit,
            **common,
        ),
        _TesterDeal(
            time=datetime(2024, 1, number + 1),
            deal=number * 2 + 1,
            type="sell",
            direction="out",
            price=1.2,
            profit=profit,
            balance=balance,
            **common,
        ),
    ]


def _report() -> BacktestReport:
    """A report whose summary grid AGREES with its deal rows.

    `summarize_performance()` cross-checks `trade_count` against the
    closing deals, so a fixture that disagreed would fail inside the code
    under test for a reason unrelated to the sidecar.
    """
    deals = _round_trip(1, profit=120.0) + _round_trip(2, profit=-40.0)
    return BacktestReport(
        metrics=BacktestMetrics(
            total_net_profit=80.0,
            gross_profit=120.0,
            gross_loss=-40.0,
            profit_factor=3.0,
            expected_payoff=40.0,
            total_trades=2,
            max_drawdown=40.0,
            max_drawdown_percent=0.4,
            total_deals=len(deals),
        ),
        deals=tuple(deals),
        opening_balance=10_000.0,
        opening_balance_at=datetime(2024, 1, 1),
    )


def _writer(root: Path) -> ReportWriter:
    return ReportWriter(root=root, clock=lambda: CLOCK)


def _identity(**overrides: object) -> RunIdentity:
    fields: dict[str, object] = {
        "symbol": "EURUSD",
        "period": "D1",
        "candidate_id": "cand-001",
        "stage": "in-sample",
    }
    fields.update(overrides)
    return RunIdentity(**fields)  # type: ignore[arg-type]


def _client(reports_root: Path) -> TestClient:
    settings = ApiSettings(
        db_path="unused.db",
        registry_path="unused.yaml",
        reports_root=reports_root,
    )
    return TestClient(create_app(settings), base_url="http://127.0.0.1")


def _write_sidecar(report_path: Path, payload: object) -> None:
    """Put arbitrary bytes where the reader expects a sidecar.

    Takes `object` rather than a mapping on purpose: several tests here
    exist precisely to establish that a payload of the WRONG SHAPE is
    survived, and a typed helper would refuse to express them.
    """
    metrics_path_for(report_path).write_text(
        json.dumps(payload), encoding="utf-8"
    )


# --------------------------------------------------------------------------
# the reader, in the leaf both packages share
# --------------------------------------------------------------------------


class TestTheReaderDegradesOneFieldAtATime:
    """Every unreadable input answers "no metrics", never an exception.

    This runs inside a directory listing whose real job is to be
    clickable. A sidecar is decoration on it; an exception here would
    take out the whole page for a file nobody asked to be rendered.
    """

    def test_no_sidecar_is_none_not_empty(self, tmp_path: Path) -> None:
        # NONE and {} are different claims and the index acts on the
        # difference: None drops the metric columns for that candidate,
        # {} would draw four columns of dashes.
        report = tmp_path / "in-sample-20260803-120000.html"
        report.write_text("<p>report</p>", encoding="utf-8")
        assert read_report_metrics(report) is None

    def test_a_malformed_sidecar_is_none(self, tmp_path: Path) -> None:
        report = tmp_path / "in-sample-20260803-120000.html"
        report.write_text("<p>report</p>", encoding="utf-8")
        metrics_path_for(report).write_text("{not json", encoding="utf-8")
        assert read_report_metrics(report) is None

    def test_a_sidecar_that_is_not_utf8_is_none(self, tmp_path: Path) -> None:
        # THE ONE THAT GOT AWAY. `except OSError` looks exhaustive for a
        # file read and is not: `read_text(encoding="utf-8")` raises
        # `UnicodeDecodeError`, which is a `ValueError`. Nothing caught
        # it, so it left this function, left `list_reports`, and answered
        # the whole of `GET /reports` with a 500 -- for one hand-edited
        # file. Reached by saving a sidecar as ANSI with one accented
        # character, which is what Notepad does by default.
        report = tmp_path / "in-sample-20260803-120000.html"
        report.write_text("<p>report</p>", encoding="utf-8")
        metrics_path_for(report).write_bytes(
            b'{"trade_count": 2, "note": "caf\xe9"}'
        )
        assert read_report_metrics(report) is None

    @pytest.mark.parametrize("payload", [[], "text", 3, None])
    def test_a_payload_that_is_not_an_object_is_none(
        self, tmp_path: Path, payload: object
    ) -> None:
        report = tmp_path / "in-sample-20260803-120000.html"
        report.write_text("<p>report</p>", encoding="utf-8")
        _write_sidecar(report, payload)
        assert read_report_metrics(report) is None

    def test_one_corrupt_field_does_not_hide_three_good_ones(
        self, tmp_path: Path
    ) -> None:
        report = tmp_path / "in-sample-20260803-120000.html"
        report.write_text("<p>report</p>", encoding="utf-8")
        _write_sidecar(
            report,
            {
                "profit_factor": "three",
                "max_drawdown_percent": 0.4,
                "max_stagnation_days": 12.0,
                "trade_count": 2,
            },
        )
        metrics = read_report_metrics(report)
        assert metrics == {
            "max_drawdown_percent": 0.4,
            "max_stagnation_days": 12.0,
            "trade_count": 2,
        }

    def test_a_bool_is_not_a_number(self, tmp_path: Path) -> None:
        # `bool` is a subclass of `int` in Python, so an unguarded
        # isinstance check admits `True` and the operator reads a trade
        # count of 1 for a run that has none. A quiet wrong number on the
        # surface strategies are judged from is worse than a visible gap.
        report = tmp_path / "in-sample-20260803-120000.html"
        report.write_text("<p>report</p>", encoding="utf-8")
        _write_sidecar(report, {"trade_count": True, "profit_factor": False})
        assert read_report_metrics(report) == {}

    @pytest.mark.parametrize("token", ["NaN", "Infinity", "-Infinity"])
    def test_a_non_finite_value_is_dropped(self, tmp_path: Path, token: str) -> None:
        # Reachable, not theoretical: Python's `json` both emits and
        # accepts these bare tokens, which are not JSON at all. An
        # operator reading `Infinity` in a profit-factor column would take
        # it for a measurement rather than for an undefined ratio.
        report = tmp_path / "in-sample-20260803-120000.html"
        report.write_text("<p>report</p>", encoding="utf-8")
        metrics_path_for(report).write_text(
            '{"profit_factor": ' + token + ', "trade_count": 2}', encoding="utf-8"
        )
        assert read_report_metrics(report) == {"trade_count": 2}

    def test_a_fractional_trade_count_is_dropped_not_coerced(
        self, tmp_path: Path
    ) -> None:
        # `ReportResponse.trade_count` is `int | None`, and Pydantic raises
        # on a fractional float -- so coercing here would let one
        # hand-edited value fail the ENTIRE listing rather than one cell.
        # This is the one field whose consumer is strict, so it is the one
        # field the reader is strict about.
        report = tmp_path / "in-sample-20260803-120000.html"
        report.write_text("<p>report</p>", encoding="utf-8")
        _write_sidecar(report, {"trade_count": 30.5, "profit_factor": 1.5})
        assert read_report_metrics(report) == {"profit_factor": 1.5}

    def test_an_integral_float_trade_count_is_still_refused(
        self, tmp_path: Path
    ) -> None:
        # Pins the RULE rather than the symptom: a count arrives as an
        # integer. Admitting `2.0` because it happens to round cleanly
        # would make the field's type depend on its value.
        report = tmp_path / "in-sample-20260803-120000.html"
        report.write_text("<p>report</p>", encoding="utf-8")
        _write_sidecar(report, {"trade_count": 2.0})
        assert read_report_metrics(report) == {}

    def test_an_unknown_key_is_ignored(self, tmp_path: Path) -> None:
        report = tmp_path / "in-sample-20260803-120000.html"
        report.write_text("<p>report</p>", encoding="utf-8")
        _write_sidecar(report, {"trade_count": 2, "sharpe": 1.4})
        assert read_report_metrics(report) == {"trade_count": 2}


# --------------------------------------------------------------------------
# the writer
# --------------------------------------------------------------------------


def _grid(*, selected: bool, sparse: bool = False) -> GridSummary:
    """One measured optimization point, optionally unselected or sparse.

    `sparse` drops the fields a grid only has when its caller kept each
    point's parsed report -- the shape `python -m rtb.reporting grid`
    produces from a serialised result, where the per-point summaries were
    never retained.
    """
    point = GridPoint(
        label="period=2",
        parameters=(("period", "2"),),
        net_profit=80.0,
        profit_factor=None if sparse else 3.0,
        trade_count=2,
        max_drawdown=40.0,
        return_to_max_drawdown=2.0,
        score=2.0,
        selected=selected,
        max_stagnation_days=None if sparse else 12.0,
        max_drawdown_percent=None if sparse else 4.0,
    )
    return GridSummary(
        identity=_identity(stage="optimization"),
        kind="optimization",
        points=(point,),
        axis_names=("period",),
        selected_label="period=2" if selected else None,
        unselectable_reason=None if selected else "all_points_unprofitable",
    )


class TestTheWriterEmitsWhatItMeasured:
    def test_a_backtest_emission_writes_a_sidecar(self, tmp_path: Path) -> None:
        outcome = _writer(tmp_path).emit_backtest(_report(), _identity())
        assert metrics_path_for(outcome.page_path).is_file()

    def test_the_sidecar_matches_the_summary_it_was_copied_from(
        self, tmp_path: Path
    ) -> None:
        # A FAITHFUL-COPY CHECK, and no more than that. Both sides come
        # from `summarize_backtest_report`, so this proves the writer
        # FORWARDED the summary rather than deriving anything of its own
        # -- which is the rule `CLAUDE.md` states. It does NOT
        # independently confirm the numbers; the hand-computed check
        # below is the test that does.
        report = _report()
        expected = summarize_backtest_report(report)
        outcome = _writer(tmp_path).emit_backtest(report, _identity())
        payload = json.loads(
            metrics_path_for(outcome.page_path).read_text(encoding="utf-8")
        )
        # Derived from `METRIC_FIELDS` rather than re-listed, so adding a
        # metric extends this assertion instead of leaving it silently
        # checking a subset. The field names are identical on both sides
        # by design -- that is what makes `getattr` the right tool here
        # and not a shortcut.
        assert {field: payload[field] for field in METRIC_FIELDS} == {
            field: getattr(expected, field) for field in METRIC_FIELDS
        }

    def test_the_arithmetic_is_verifiable_by_hand(self, tmp_path: Path) -> None:
        # A second, independent check of the numbers themselves, because
        # agreeing with `summarize_backtest_report` only proves the copy
        # was faithful. The fixture is two round trips, +120 then -40:
        # gross profit 120 over gross loss 40 is a profit factor of 3.0,
        # and there are exactly 2 closing deals.
        outcome = _writer(tmp_path).emit_backtest(_report(), _identity())
        payload = json.loads(
            metrics_path_for(outcome.page_path).read_text(encoding="utf-8")
        )
        assert payload["profit_factor"] == pytest.approx(3.0)
        assert payload["trade_count"] == 2

    def test_the_sidecar_carries_every_declared_field_and_the_provenance(
        self, tmp_path: Path
    ) -> None:
        """`METRIC_FIELDS` plus `PROVENANCE_KEY`, and the split is the
        point.

        This asserted `set(payload) == set(METRIC_FIELDS)` until the
        sidecar gained provenance. Provenance is deliberately NOT in
        `METRIC_FIELDS`: that tuple is expanded from in three places and
        means "a number copied from `PerformanceSummary`". Provenance is
        neither a number nor a measurement -- it says WHO emitted the
        report, which is what lets the index tell a gated pipeline stage
        from a hand-driven tanteo.

        Kept as an exact set comparison rather than a subset check, so a
        writer that stops emitting a field still fails here.
        """
        outcome = _writer(tmp_path).emit_backtest(_report(), _identity())
        payload = json.loads(
            metrics_path_for(outcome.page_path).read_text(encoding="utf-8")
        )
        assert set(payload) == set(METRIC_FIELDS) | {PROVENANCE_KEY, SEARCH_COST_KEY}

    def test_a_grid_emission_writes_the_selected_points_metrics(
        self, tmp_path: Path
    ) -> None:
        """DECISION CHANGED, and by whom: the operator.

        This pinned the opposite. The reasoning was "a structure of
        backtests has no single profit factor, so picking a point's would
        be a fabricated number on the surface an operator judges
        strategies from" -- and the operator, looking at a real index
        showing five dashes on the optimization row, asked why the
        results of the point that was SELECTED were not there.

        They were right and the reasoning was over-applied. The first
        clause is true; the conclusion skipped a step. A grid does
        produce one thing -- the point it chose -- that point is a real
        measured backtest, and it is what advances to every later stage
        of the pipeline. What makes a number fabricated is standing for
        something it did not measure, not being one of many.
        """
        summary = _grid(selected=True)
        outcome = _writer(tmp_path).emit_grid(summary)
        payload = json.loads(
            metrics_path_for(outcome.page_path).read_text(encoding="utf-8")
        )
        assert set(payload) == set(METRIC_FIELDS) | {PROVENANCE_KEY}
        assert payload["profit_factor"] == 3.0
        assert payload["return_to_max_drawdown"] == 2.0
        assert payload["trade_count"] == 2

    def test_a_grid_that_selected_nothing_still_writes_none(
        self, tmp_path: Path
    ) -> None:
        """THE HALF OF THE OLD RULE THAT SURVIVES, and now for its reason
        rather than as a blanket convention.

        A grid whose every point the objective rejected has no chosen
        point for any number to be about. Dashes are the honest answer
        there, and this is what keeps the new behaviour from becoming
        "always pick something".
        """
        summary = _grid(selected=False)
        outcome = _writer(tmp_path).emit_grid(summary)
        assert not metrics_path_for(outcome.page_path).exists()

    def test_a_grid_reports_only_the_fields_its_points_kept(
        self, tmp_path: Path
    ) -> None:
        """An optimization whose caller kept no per-point summary
        genuinely never measured the profit factor or the stagnation.

        Those arrive as `null` and the index renders them as dashes --
        the same field-at-a-time rule a backtest sidecar already gets.
        Filling them from anywhere else is the fabrication the original
        rule was guarding against, and this is where that guard now
        lives.
        """
        summary = _grid(selected=True, sparse=True)
        outcome = _writer(tmp_path).emit_grid(summary)
        payload = json.loads(
            metrics_path_for(outcome.page_path).read_text(encoding="utf-8")
        )
        assert payload["profit_factor"] is None
        assert payload["max_stagnation_days"] is None
        # What the point DID measure is still there.
        assert payload["return_to_max_drawdown"] == 2.0
        assert payload["trade_count"] == 2

    def test_two_reports_in_one_second_get_two_sidecars(
        self, tmp_path: Path
    ) -> None:
        # The writer appends a `-<n>` collision suffix rather than
        # overwriting. The sidecar path is derived from the report's own
        # path, so it inherits the suffix; deriving it from the stage and
        # stamp instead would make the second run overwrite the first
        # one's numbers while both reports survived.
        writer = _writer(tmp_path)
        first = writer.emit_backtest(_report(), _identity()).page_path
        second = writer.emit_backtest(_report(), _identity()).page_path
        assert first != second
        assert metrics_path_for(first) != metrics_path_for(second)
        assert metrics_path_for(first).is_file()
        assert metrics_path_for(second).is_file()

    def test_a_sidecar_failure_never_fails_the_emission(
        self, tmp_path: Path
    ) -> None:
        # The report is already on disk by the time the sidecar is
        # written. Losing a whole run's output because a decoration could
        # not be written would be a strictly worse trade.
        #
        # The failure is injected by putting a DIRECTORY where the sidecar
        # goes, rather than by patching `json.dumps`: that module is
        # shared with `rtb.reporting.document`, which serialises the
        # report's own payload, so patching it breaks the emission for a
        # reason that has nothing to do with the sidecar and the test
        # would pass while proving the opposite. The clock is fixed, so
        # the name is known in advance.
        blocked = tmp_path / "cand-001" / "in-sample-20260803-120000.metrics.json"
        blocked.mkdir(parents=True)
        outcome = _writer(tmp_path).emit_backtest(_report(), _identity())
        assert outcome.page_path.is_file()
        assert outcome.page_path.name == "in-sample-20260803-120000.html"
        assert read_report_metrics(outcome.page_path) is None


# --------------------------------------------------------------------------
# the two scanners, and the one renderer they both feed
# --------------------------------------------------------------------------


class TestTheScannersAgree:
    """The assembly point, which is where this package's defects live.

    Two independently-written scanners produce rows for ONE renderer.
    Each half can be correct while the pair is not, and that is exactly
    the failure `parse_report_stem` was extracted to end.
    """

    def test_the_embedded_row_has_the_api_response_shape(self) -> None:
        # THE REAL ASSEMBLY-POINT ASSERTION. `frontend/report/index/page.js`
        # draws the embedded snapshot and then redraws from `GET /reports`.
        # A key present on one side and absent on the other is a table
        # whose columns change the instant the fetch lands -- and it would
        # pass every test that exercised either side alone.
        embedded = _row(
            ReportEntry(
                slug="cand-001",
                name="in-sample-20260803-120000.html",
                stage="in-sample",
                generated_at="2026-08-03 12:00:00",
                size_bytes=1024,
                url="cand-001/in-sample-20260803-120000.html",
                metrics={"trade_count": 2},
            )
        )
        # A field the response omits when empty (`exclude_if`) is omitted by
        # the row under the same condition. Derived from the model, never
        # re-listed, so a new optional field cannot be missed here.
        omitted_when_empty = {
            name
            for name, field in ReportResponse.model_fields.items()
            if field.exclude_if is not None
        }
        assert set(embedded) == set(ReportResponse.model_fields) - omitted_when_empty

    def test_an_optional_sidecar_reaches_the_row_when_present(self) -> None:
        # Optional sidecars are independent: a Monte Carlo sidecar does not
        # imply that funnel search-cost evidence is also present.
        embedded = _row(
            ReportEntry(
                slug="cand-001",
                name="monte-carlo-20260803-120000.html",
                stage="monte-carlo",
                generated_at="2026-08-03 12:00:00",
                size_bytes=1024,
                url="cand-001/monte-carlo-20260803-120000.html",
                monte_carlo={"status": "recorded"},
            )
        )
        assert set(embedded) == set(
            ReportResponse.model_validate(embedded).model_dump()
        )

    def test_every_metric_field_reaches_both_shapes(self) -> None:
        # Narrower and more specific than the shape check above: it names
        # the four fields, so adding a fifth to `METRIC_FIELDS` and wiring
        # it to only one scanner fails here with the field's own name.
        for field in METRIC_FIELDS:
            assert field in ReportResponse.model_fields

    def test_the_scan_carries_the_metrics(self, tmp_path: Path) -> None:
        _writer(tmp_path).emit_backtest(_report(), _identity())
        entries = scan_reports(tmp_path)
        assert len(entries) == 1
        assert entries[0].metrics is not None
        assert entries[0].metrics["trade_count"] == 2

    def test_the_sidecar_is_never_listed_as_a_report(self, tmp_path: Path) -> None:
        # It sits in the same directory as the reports and the scan globs
        # that directory. A sidecar listed as an entry would be a row
        # whose link 404s -- `_listable`'s own documented failure.
        _writer(tmp_path).emit_backtest(_report(), _identity())
        entries = scan_reports(tmp_path)
        assert [entry.name for entry in entries] == [
            "in-sample-20260803-120000.html"
        ]

    def test_the_api_lists_the_same_numbers_the_scan_does(
        self, tmp_path: Path
    ) -> None:
        _writer(tmp_path).emit_backtest(_report(), _identity())
        scanned = scan_reports(tmp_path)[0]
        listed = _client(tmp_path).get("/reports").json()[0]
        assert scanned.metrics is not None
        for field in METRIC_FIELDS:
            assert listed[field] == scanned.metrics.get(field)

    def test_a_partial_sidecar_still_serves_what_it_could_read(
        self, tmp_path: Path
    ) -> None:
        # The layer-above half of `one corrupt field does not hide three
        # good ones`. `trade_count: true` is the exact bool corruption
        # the reader already drops; the three real numbers beside it must
        # survive all the way to the response, and the row must still
        # count as carrying metrics.
        outcome = _writer(tmp_path).emit_backtest(_report(), _identity())
        _write_sidecar(
            outcome.page_path,
            {
                "trade_count": True,
                "profit_factor": 3.0,
                "max_drawdown_percent": 0.4,
                "max_stagnation_days": 12.0,
            },
        )
        listed = _client(tmp_path).get("/reports").json()[0]
        assert listed["trade_count"] is None
        assert listed["profit_factor"] == 3.0
        assert listed["max_drawdown_percent"] == 0.4
        assert listed["max_stagnation_days"] == 12.0

    def test_a_report_without_a_sidecar_lists_nulls_not_zeros(
        self, tmp_path: Path
    ) -> None:
        # Every report written before this existed is in this state, and
        # so is every grid page. A zero would read as a measured result.
        directory = tmp_path / "cand-001"
        directory.mkdir(parents=True)
        (directory / "in-sample-20260803-120000.html").write_text(
            "<p>report</p>", encoding="utf-8"
        )
        listed = _client(tmp_path).get("/reports").json()[0]
        for field in METRIC_FIELDS:
            assert listed[field] is None

    def test_a_corrupt_sidecar_does_not_fail_the_listing(
        self, tmp_path: Path
    ) -> None:
        outcome = _writer(tmp_path).emit_backtest(_report(), _identity())
        metrics_path_for(outcome.page_path).write_text("{{{", encoding="utf-8")
        response = _client(tmp_path).get("/reports")
        assert response.status_code == 200
        assert response.json()[0]["trade_count"] is None

    def test_a_fractional_trade_count_does_not_fail_the_listing(
        self, tmp_path: Path
    ) -> None:
        # The specific value that WOULD have 500ed the route had the
        # reader coerced instead of dropping. Pinned end to end rather
        # than only at the reader, because the strictness that makes it
        # dangerous lives in the response model, not in the reader.
        outcome = _writer(tmp_path).emit_backtest(_report(), _identity())
        _write_sidecar(outcome.page_path, {"trade_count": 30.5})
        response = _client(tmp_path).get("/reports")
        assert response.status_code == 200
        assert response.json()[0]["trade_count"] is None

    def test_a_non_utf8_sidecar_does_not_fail_the_listing(
        self, tmp_path: Path
    ) -> None:
        # END TO END, because the reader returning None is only half the
        # claim: the exception used to escape all the way to FastAPI and
        # 500 the listing, so the assertion that matters is the status
        # code of the route, not the return value of the function.
        outcome = _writer(tmp_path).emit_backtest(_report(), _identity())
        metrics_path_for(outcome.page_path).write_bytes(b"\xff\xfe\x00bad")
        response = _client(tmp_path).get("/reports")
        assert response.status_code == 200
        assert response.json()[0]["trade_count"] is None

    def test_the_sidecar_is_not_servable(self, tmp_path: Path) -> None:
        # Falls out of the existing `.html` gate rather than needing a new
        # one, but pinned: the gate is what keeps an internal file off the
        # HTTP surface, and a future relaxation of it would silently
        # publish these.
        outcome = _writer(tmp_path).emit_backtest(_report(), _identity())
        name = metrics_path_for(outcome.page_path).name
        response = _client(tmp_path).get(f"/reports/cand-001/{name}")
        assert response.status_code == 404


# --------------------------------------------------------------------------
# the page
# --------------------------------------------------------------------------


_METRIC_COLUMN_PATTERN = re.compile(
    r'\{\s*field:\s*"([a-z_]+)"\s*,\s*copy:\s*"([a-z_]+)"'
)


def _declared_metric_columns() -> list[tuple[str, str]]:
    """The index page's own metric-column table, as `(field, copy_key)`.

    Read STRUCTURALLY out of the page's declaration rather than matched
    as loose literals anywhere in the file. That distinction is the point
    of this helper: a bare `"METRIC_KEYS" in page` is satisfied by a
    comment, and this project has now been bitten by exactly that -- the
    string survived a rename only inside the block comment describing the
    incident, and the test went green on it.

    An empty result is refused rather than returned. A regex that silently
    matches nothing turns every caller into a vacuous loop, which is the
    same failure one layer up.
    """
    page = PAGE_JS.read_text(encoding="utf-8")
    columns = _METRIC_COLUMN_PATTERN.findall(page)
    assert columns, (
        "no metric-column declaration found in the index page: this test "
        "reads `{ field: \"...\", copy: \"...\" }` entries, and finding none "
        "means the page was restructured and this check is now vacuous"
    )
    return columns


class TestThePageDrawsWhatThePayloadCarries:
    """A field carried and never rendered is the defect this repository
    already has a name for -- `TestThePageAndTheTerminalAgree` pins the
    same class on the backtest page. What is asserted here is that the
    renderer NAMES the field at all, which catches that whole class
    across the language boundary these two files sit either side of.

    IT DOES NOT CATCH A PAGE THAT THROWS, and this class shipped one. A
    `var` declared below the `render()` call that read it left the index
    drawing its heading, its report count and one group header before
    stopping dead -- while the source-text assertion for that very
    symbol passed, because the symbol is right there in the file. Naming
    a symbol is not running it.

    `frontend/report/index/page.test.js` now EXECUTES the page under
    jsdom and is the guard that catches that. These assertions stay
    because they are the only ones that can see the Python payload and
    the JavaScript renderer at once; they are a cross-language wiring
    check, never evidence that the page runs.
    """

    def test_every_metric_field_is_read_by_the_page(self) -> None:
        page = PAGE_JS.read_text(encoding="utf-8")
        missing = [field for field in METRIC_FIELDS if field not in page]
        assert not missing, (
            f"{missing} are carried in the index payload but the index page "
            "never reads them, so the columns would render empty for every run"
        )

    def test_every_metric_column_has_a_label_and_an_expansion(self) -> None:
        """Every copy key the page CAN ask for exists in the dictionary.

        A key the renderer asks for and the table lacks renders as
        `?index_col_...` in the heading -- `_label`'s documented
        fallback, visible to the operator.

        READ FROM THE PAGE'S DECLARATION, not from a list of literals.
        The earlier version asserted that the string
        `"index_col_profit_factor"` appeared somewhere in `page.js`, and
        it broke the moment the page started BUILDING that key from a
        declaration table -- a refactor that unified three parallel lists
        and could not have made the wiring worse. A test that fails on an
        improvement is testing the spelling, not the contract.
        """
        from rtb.reporting.copy_es import COPY

        columns = _declared_metric_columns()
        assert len(columns) == len(METRIC_FIELDS), (
            f"the index page declares {len(columns)} metric columns and the "
            f"payload carries {len(METRIC_FIELDS)} fields"
        )
        for _field, copy_key in columns:
            for key in (f"index_col_{copy_key}", f"index_col_{copy_key}_full"):
                assert key in COPY, (
                    f"the index page asks for {key!r} and rtb.reporting.copy_es "
                    "has no such key, so the operator sees a literal ?key"
                )
        assert "index_metric_legend" in COPY

    def test_presence_is_any_of_the_five_not_one_nominated_field(self) -> None:
        """The presence rule spans every metric field, not a chosen one.

        `trade_count` alone read correctly for a whole sidecar and
        wrongly for a partial one: the reader drops corrupt keys one at a
        time, so a sidecar whose trade count alone is unreadable still
        yields three real measurements -- and the narrow rule threw all
        three away, rendering the group as having no metrics while
        `GET /reports` served them. Two surfaces disagreeing about a
        number that WAS read is this project's named defect.

        THE OLD ASSERTION WAS `"METRIC_KEYS.some" in page`, AND IT ENDED
        UP PASSING OFF A COMMENT. When the declaration was renamed, the
        only remaining occurrence of that string in the file was inside
        the block comment narrating the very incident this class exists
        to prevent -- so the test went green on prose about naming a
        symbol not being running it. Checking the declared FIELD SET
        instead cannot be satisfied by a comment.
        """
        declared = [field for field, _copy in _declared_metric_columns()]
        assert declared == list(METRIC_FIELDS), (
            "the index page's metric columns and the sidecar's fields have "
            f"drifted: page declares {declared}, sidecar carries "
            f"{list(METRIC_FIELDS)}"
        )
        page = PAGE_JS.read_text(encoding="utf-8")
        assert "report.trade_count !== null" not in page

    def test_the_stage_link_keeps_the_stage_cells_left_aligned(self) -> None:
        # The stage column is the reachable link surface before every wide
        # metric/search-cost column. Its cells keep the left alignment the
        # heading already declares; the jsdom test executes the placement.
        page = PAGE_JS.read_text(encoding="utf-8")
        assert '{ text: report.stage_base || report.stage || F.DASH, className: "l" }' in page

    def test_the_link_cell_is_addressed_as_the_first_one(self) -> None:
        # The old last-cell placement sat beyond horizontally scrolling
        # detail columns. The executed jsdom test proves the anchor lands in
        # the stage cell; this guard prevents restoring either old selector.
        page = PAGE_JS.read_text(encoding="utf-8")
        assert "firstElementChild" in page
        assert "lastElementChild" not in page
        assert "children[3]" not in page


# --------------------------------------------------------------------------
# the stage names the run, not the surface that launched it
# --------------------------------------------------------------------------


class TestTheStageNamesTheMeasurement:
    """`stage="mcp"` named the process, not the backtest.

    Every report the MCP server emitted -- a smoke run and a semantic
    verification alike -- landed as `mcp-<stamp>.html`, so the index's
    stage column could not distinguish the two things it exists to
    distinguish. The adapters always knew which had run; the value
    reached a log message and nothing else.
    """

    def test_the_adapter_stamps_the_identity_it_emits_with(self) -> None:
        from rtb.flow.adapters import _emit_operator_report

        recorded: list[RunIdentity] = []

        class _Sink:
            def emit_backtest(
                self, _report: object, identity: RunIdentity, **_kwargs: object
            ) -> None:
                recorded.append(identity)

        _emit_operator_report(
            _report(),
            _Sink(),
            _identity(stage=None),
            stage="smoke",
        )
        assert [entry.stage for entry in recorded] == ["smoke"]

    def test_the_adapter_overrides_a_stage_it_was_handed(self) -> None:
        # AUTHORITATIVE, not a fallback for an absent value. The MCP root
        # builds ONE identity and hands it to both adapters, so a stage
        # declared there is wrong for at least one of them; the adapter is
        # the only caller that knows which ran.
        from rtb.flow.adapters import _emit_operator_report

        recorded: list[RunIdentity] = []

        class _Sink:
            def emit_backtest(
                self, _report: object, identity: RunIdentity, **_kwargs: object
            ) -> None:
                recorded.append(identity)

        _emit_operator_report(
            _report(),
            _Sink(),
            _identity(stage="mcp"),
            stage="diagnostic",
        )
        assert [entry.stage for entry in recorded] == ["diagnostic"]

    def test_the_launcher_declares_no_stage(self) -> None:
        # A SOURCE-TEXT check, and the honest one: the value is a literal
        # in a composition root that needs a live MT5 terminal to
        # construct. What is asserted is that the literal is gone, which
        # is the whole of the defect.
        launcher = (
            Path(__file__).resolve().parents[1]
            / "src"
            / "rtb"
            / "mcp"
            / "__main__.py"
        ).read_text(encoding="utf-8")
        assert 'stage="mcp"' not in launcher

    def test_the_stage_reaches_the_report_filename(self, tmp_path: Path) -> None:
        # End to end, because the filename is what the index parses the
        # stage back out of -- the writer's own contract. A stage carried
        # on the identity but not into the name would leave the column
        # reading `backtest` for everything.
        outcome = _writer(tmp_path).emit_backtest(_report(), _identity(stage="smoke"))
        assert outcome.page_path.name == "smoke-20260803-120000.html"
        assert scan_reports(tmp_path)[0].stage == "smoke"


class TestTheSidecarSuffixIsTheOneContract:
    def test_the_suffix_is_what_the_writer_actually_appends(
        self, tmp_path: Path
    ) -> None:
        outcome = _writer(tmp_path).emit_backtest(_report(), _identity())
        assert metrics_path_for(outcome.page_path).name.endswith(METRICS_SUFFIX)

    def test_the_sidecar_sits_beside_its_report(self, tmp_path: Path) -> None:
        outcome = _writer(tmp_path).emit_backtest(_report(), _identity())
        assert metrics_path_for(outcome.page_path).parent == outcome.page_path.parent


class TestProvenanceSaysWhoEmittedTheReport:
    """The layer the STAGE NAME cannot supply.

    Seven reserved names classify every report already on disk, which is
    why they are the fallback. What they cannot see is a hand-driven run
    that BORROWED one: `python -m rtb.reporting ... --stage in-sample`
    produces a report the name rule calls a pipeline stage while no gate
    ever ran. Only the emitter knows, so the emitter records it.
    """

    def test_a_driven_identity_is_recorded_as_pipeline(self, tmp_path: Path) -> None:
        outcome = _writer(tmp_path).emit_backtest(
            _report(), dataclasses.replace(_identity(), driven=True)
        )
        assert read_report_provenance(outcome.page_path) == PROVENANCE_PIPELINE

    def test_a_hand_driven_identity_is_recorded_as_exploratory(
        self, tmp_path: Path
    ) -> None:
        """The DEFAULT, and every emitter except the driver takes it."""
        outcome = _writer(tmp_path).emit_backtest(_report(), _identity())
        assert read_report_provenance(outcome.page_path) == PROVENANCE_EXPLORATORY

    def test_a_borrowed_reserved_name_is_still_exploratory(
        self, tmp_path: Path
    ) -> None:
        """THE HOLE THE NAME RULE CANNOT CLOSE, and the whole reason this
        key exists. A loose run stamped `in-sample` has a name the
        reserved set accepts and a provenance that contradicts it; the
        recorded value wins."""
        outcome = _writer(tmp_path).emit_backtest(
            _report(), dataclasses.replace(_identity(), stage="in-sample")
        )
        assert read_report_provenance(outcome.page_path) == PROVENANCE_EXPLORATORY
        assert (
            classify_report("in-sample", read_report_provenance(outcome.page_path))
            == PROVENANCE_EXPLORATORY
        )

    def test_an_unreadable_sidecar_yields_no_provenance(self, tmp_path: Path) -> None:
        """Fail-soft, like every other read in this leaf: a badge on a
        listing is not worth raising over, and the name rule still
        classifies."""
        outcome = _writer(tmp_path).emit_backtest(_report(), _identity())
        metrics_path_for(outcome.page_path).write_text("{not json", encoding="utf-8")
        assert read_report_provenance(outcome.page_path) is None

    def test_a_report_with_no_sidecar_falls_back_to_the_name(
        self, tmp_path: Path
    ) -> None:
        """Robustness pages write no sidecar at all, and every report
        generated before this key existed has one without it. Both are
        the COMMON case, not a failure."""
        assert read_report_provenance(tmp_path / "nothing.html") is None
        assert classify_report("walk-forward", None) == PROVENANCE_PIPELINE
        assert classify_report("sig-long-only", None) == PROVENANCE_EXPLORATORY

    def test_an_unknown_stage_with_no_provenance_is_exploratory(self) -> None:
        """The fail-safe direction. Calling a hand-driven run a pipeline
        stage lends it authority it did not earn; the reverse merely
        understates a report whose own name says what it is."""
        assert classify_report(None, None) == PROVENANCE_EXPLORATORY
        assert classify_report("optimization-long-only", None) == PROVENANCE_EXPLORATORY

    def test_a_corrupt_provenance_value_is_ignored(self, tmp_path: Path) -> None:
        """Only the two declared values are accepted. Anything else falls
        back to the name rather than being rendered as a third kind."""
        outcome = _writer(tmp_path).emit_backtest(_report(), _identity())
        path = metrics_path_for(outcome.page_path)
        payload = json.loads(path.read_text(encoding="utf-8"))
        payload[PROVENANCE_KEY] = "whatever"
        path.write_text(json.dumps(payload), encoding="utf-8")
        assert read_report_provenance(outcome.page_path) is None


# --------------------------------------------------------------------------
# the retained-extension role entry never moves the sidecar
# --------------------------------------------------------------------------

# The ACTUAL after-reopen artifact -- the same evidence the API and the report
# boundary are checked against. A hand-built projection here could agree with the
# sidecar and disagree with what the read service actually publishes, so nothing
# is built here either: the resolution rule (an explicit `RTB_ROLE_SNAPSHOT_PROOF`
# artifact, else the harness's `RTB_U4B_REOPEN_PROOF`, else one generated per
# session from real after-reopen HTTP reads) belongs to the report boundary and
# is SHARED rather than restated, so the two consumer modules cannot drift about
# where the evidence comes from, nor about what shape counts as evidence.
_SESSION_PROOF: dict | None = None


@pytest.fixture(scope="module", autouse=True)
def _session_reopen_proof(tmp_path_factory: pytest.TempPathFactory) -> None:
    """Publish this session's after-reopen proof before any test reads it."""
    global _SESSION_PROOF
    _SESSION_PROOF = proof_for_session(tmp_path_factory)


def _role_entry() -> dict:
    """One published role entry: the initial in-sample run's own."""
    assert _SESSION_PROOF is not None, (
        "the module fixture publishes the proof before anything reads it"
    )
    return next(
        entry
        for entry in _SESSION_PROOF["role_snapshots"]["roles"]
        if entry["role"] == "initial_is"
    )


def _page_payload(page: Path) -> dict:
    match = re.search(
        r'<script id="report-data" type="application/json">(.*?)</script>',
        page.read_text(encoding="utf-8"),
        re.DOTALL,
    )
    assert match is not None, "the page carries no report-data block"
    return json.loads(match.group(1))


class TestTheRoleEntryNeverMovesTheSidecar:
    """The four index numbers are copied from `PerformanceSummary`.

    A role extension is a PAGE block about ONE execution, and the sidecar is
    about the backtest's own measurement. Letting the extension reach it
    would put either a second candidate's numbers or a differently-based
    derivation on the index row an operator sorts by.
    """

    def test_the_index_numbers_are_identical_with_and_without_the_entry(
        self, tmp_path: Path
    ) -> None:
        report = _report()
        identity = _identity(candidate_id="cand_approved")
        with_entry = _writer(tmp_path / "with").emit_backtest(
            report, identity, role_snapshot=_role_entry()
        )
        without = _writer(tmp_path / "without").emit_backtest(report, identity)

        carried = json.loads(metrics_path_for(with_entry.page_path).read_text(encoding="utf-8"))
        bare = json.loads(metrics_path_for(without.page_path).read_text(encoding="utf-8"))
        assert carried == bare
        # ...and they are still the CANONICAL numbers, not merely equal to
        # each other: two identically wrong sidecars would pass the line above.
        canonical = summarize_backtest_report(report)
        for field in METRIC_FIELDS:
            assert carried[field] == getattr(canonical, field), field

    def test_the_page_keeps_the_entry_the_sidecar_ignores(self, tmp_path: Path) -> None:
        entry = _role_entry()
        outcome = _writer(tmp_path).emit_backtest(
            _report(), _identity(candidate_id="cand_approved"), role_snapshot=entry
        )
        assert _page_payload(outcome.page_path)["role_snapshot"]["entry"] == entry
        sidecar = json.loads(metrics_path_for(outcome.page_path).read_text(encoding="utf-8"))
        assert "role_snapshot" not in sidecar
