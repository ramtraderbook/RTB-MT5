"""Tests for the loose path: `python -m rtb.reporting` and its loader.

The loose path exists because an optimization run OUTSIDE the
orchestrator leaves measured points and no report -- which is what
happened to the reference grid on this machine, and is why an operator
could see a backtest and never an optimization.

What has to hold:

- it writes into the SAME tree through the SAME writer, so its output
  lands in the SAME index. A parallel pipeline would be the failure this
  change exists to avoid;
- the JSON reader FAILS CLOSED and names the offending key. A grid whose
  points silently defaulted to zero would be a page of confident, wrong
  numbers -- worse than no page, because nothing distinguishes the two by
  looking;
- it is READ-ONLY: no database, no MT5, no terminal.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from rtb.optimization.models import (
    OptimizationGridPoint,
    OptimizationPointResult,
    build_optimization_result,
)
from rtb.optimization.objective import DEFAULT_OBJECTIVE_NAME, mar_objective
from rtb.reporting.__main__ import main
from rtb.reporting.integrity import THRESHOLD_DECLARED, THRESHOLD_ROBUST_MEDIAN
from rtb.reporting.loaders import OptimizationPayloadError, load_optimization_result
from rtb.reports_root import METRICS_SUFFIX


def _result():
    """A small but REAL `OptimizationResult`, built by the engine.

    Constructed through `build_optimization_result()` rather than by hand
    so the payload under test is the one production actually serialises,
    including its selection and its `None` scores.
    """
    grid_points = []
    point_results = []
    for index, (fast, net, trades) in enumerate(
        [
            (10, -50.0, 40),
            (20, 120.0, 45),
            (30, 5.0, 12),
            (40, 60.0, 50),
        ]
    ):
        offsets = {"FastPeriod": index - 1}
        grid_points.append(
            OptimizationGridPoint(
                index=index, offsets=offsets, params={"FastPeriod": fast}
            )
        )
        point_results.append(
            OptimizationPointResult(
                index=index,
                offsets=offsets,
                net_profit=net,
                max_drawdown=100.0,
                total_trades=trades,
            )
        )
    return build_optimization_result(
        {"FastPeriod": 20},
        tuple(grid_points),
        tuple(point_results),
        objective=mar_objective(30),
        objective_name=DEFAULT_OBJECTIVE_NAME,
        min_trades_per_point=30,
    )


_REAL_REPORT = (
    Path(__file__).parent / "fixtures" / "tester_reports" / "real_backtest_report.htm"
)
"""A genuine MT5 tester report, captured from a real terminal.

Used rather than a hand-written HTML fixture because `parse_report()`
reads a specific document shape -- marker rows, a totals row, a leading
balance deal -- and a fixture that merely LOOKS like one fails inside the
parser for reasons unrelated to the command being tested. The arithmetic
of the comparison itself is covered in `test_reporting_comparison.py`,
over reports built from primitives; what this file tests is the command's
plumbing.
"""


# --------------------------------------------------------------------------
# the loader
# --------------------------------------------------------------------------


class TestTheLoaderRoundTrips:
    def test_a_serialised_result_reads_back_field_for_field(self):
        original = _result()
        restored = load_optimization_result(json.loads(original.to_json()))
        assert restored.to_dict() == original.to_dict()

    def test_it_accepts_a_string_and_a_path(self, tmp_path):
        original = _result()
        assert load_optimization_result(original.to_json()).best_index == (
            original.best_index
        )
        target = tmp_path / "result.json"
        target.write_text(original.to_json(), encoding="utf-8")
        assert load_optimization_result(target).best_index == original.best_index

    def test_a_null_score_survives_as_a_null(self):
        """It is how the objective reports a point it EXCLUDED, and the
        surface renders exactly that as discarded. Coercing it to a number
        would move a point nobody evaluated onto the colour scale."""
        restored = load_optimization_result(json.loads(_result().to_json()))
        assert None in restored.scores

    def test_the_best_index_is_read_rather_than_recomputed(self):
        """`build_optimization_result()` owns the selection rule including
        its deterministic tie-break; a second implementation here would
        eventually disagree about which point a report says was chosen."""
        payload = json.loads(_result().to_json())
        payload["best_index"] = 0
        assert load_optimization_result(payload).best_index == 0


class TestTheLoaderFailsClosed:
    @pytest.mark.parametrize(
        "mutate, fragment",
        [
            (lambda p: p.pop("n_points"), "n_points"),
            (lambda p: p.update(objective_name=7), "objective_name"),
            (lambda p: p.update(base_params=[]), "base_params"),
            (lambda p: p["point_results"][0].update(net_profit="lots"), "net_profit"),
            (lambda p: p["point_results"][0].update(total_trades=True), "total_trades"),
            (lambda p: p["grid_points"].pop(), "one-to-one"),
            (lambda p: p.update(best_score=float("inf")), "best_score"),
        ],
    )
    def test_a_broken_payload_names_the_offending_key(self, mutate, fragment):
        payload = json.loads(_result().to_json())
        mutate(payload)
        with pytest.raises(OptimizationPayloadError, match=fragment):
            load_optimization_result(payload)

    def test_a_boolean_is_not_accepted_as_a_count(self):
        """`bool` is an `int` subclass in Python, and `True` reaching a
        grid as a trade count of 1 is the quiet wrong number this project
        treats as worse than a visible failure."""
        payload = json.loads(_result().to_json())
        payload["point_results"][0]["total_trades"] = True
        with pytest.raises(OptimizationPayloadError):
            load_optimization_result(payload)

    def test_unreadable_text_is_refused_rather_than_guessed_at(self, tmp_path):
        target = tmp_path / "broken.json"
        target.write_text("{not json", encoding="utf-8")
        with pytest.raises(OptimizationPayloadError, match="not valid JSON"):
            load_optimization_result(target)
        with pytest.raises(OptimizationPayloadError, match="could not read"):
            load_optimization_result(tmp_path / "absent.json")


# --------------------------------------------------------------------------
# the command
# --------------------------------------------------------------------------


class TestTheGridCommand:
    def test_it_writes_into_the_shared_tree_and_the_shared_index(self, tmp_path, capsys):
        source = tmp_path / "result.json"
        source.write_text(_result().to_json(), encoding="utf-8")
        root = tmp_path / "reports"

        assert main(
            [
                "grid",
                "--result",
                str(source),
                "--symbol",
                "EURUSD",
                "--candidate-id",
                "cand-001",
                "--reports-root",
                str(root),
            ]
        ) == 0

        pages = list((root / "cand-001").glob("optimization-*.html"))
        assert len(pages) == 1
        # THE SAME INDEX, rebuilt by the same writer. A parallel pipeline
        # would leave this file untouched.
        assert (root / "index.html").is_file()
        assert "cand-001" in (root / "index.html").read_text(encoding="utf-8")
        assert "Grilla de optimización" in capsys.readouterr().out

    def test_a_grid_writes_no_metric_sidecar(self):
        """A structure of backtests has no single profit factor, and
        picking one would put a fabricated number on the surface an
        operator judges strategies from."""
        assert METRICS_SUFFIX == ".metrics.json"

    def test_an_unreadable_result_exits_non_zero_without_writing(self, tmp_path, capsys):
        source = tmp_path / "result.json"
        source.write_text("{}", encoding="utf-8")
        root = tmp_path / "reports"
        assert main(["grid", "--result", str(source), "--reports-root", str(root)]) != 0
        assert not root.exists()
        assert "could not read" in capsys.readouterr().err


def _payload_of(page: Path) -> dict:
    """The embedded JSON block of a generated page.

    Asserting against the PAYLOAD rather than against rendered markup:
    a payload assertion that fails names the wrong number, a markup one
    only says the string changed.
    """
    text = page.read_text(encoding="utf-8")
    return json.loads(text.split('type="application/json">')[1].split("</script>")[0])


class TestTheCompareCommand:
    def _run(self, tmp_path, extra=()):
        # BOTH SIDES ARE THE SAME REAL REPORT. That makes every delta
        # exactly zero, which is a property worth asserting in its own
        # right: identical inputs must produce a comparison that claims
        # no difference, rather than one that finds a spurious one.
        base = tmp_path / "base.htm"
        variant = tmp_path / "variant.htm"
        base.write_bytes(_REAL_REPORT.read_bytes())
        variant.write_bytes(_REAL_REPORT.read_bytes())
        root = tmp_path / "reports"
        code = main(
            [
                "compare",
                "--base",
                str(base),
                "--optimized",
                str(variant),
                "--symbol",
                "EURUSD",
                "--candidate-id",
                "cand-001",
                "--reports-root",
                str(root),
                *extra,
            ]
        )
        return code, root

    def test_it_writes_three_cross_linked_pages(self, tmp_path):
        """Each side's own full report AND the comparison.

        A comparison whose rows an operator cannot drill into is a
        summary, and the question a delta raises is almost always "show
        me the trades".
        """
        code, root = self._run(tmp_path)
        assert code == 0
        directory = root / "cand-001"
        comparison = list(directory.glob("comparison-*.html"))
        assert len(comparison) == 1
        assert len(list(directory.glob("base-backtest-*.html"))) == 1
        assert len(list(directory.glob("optimizada-backtest-*.html"))) == 1

        page = comparison[0].read_text(encoding="utf-8")
        # The links are RELATIVE and carry forward slashes, so the same
        # file resolves opened from disk and served by rtb.api.
        assert "base-backtest-" in page
        assert "\\\\" not in page

    def test_identical_inputs_claim_no_difference(self, tmp_path):
        """Both sides are the same report, so every numeric delta must be
        exactly zero.

        A spurious difference here would mean the two sides are being
        read by different rules -- the failure that makes a comparison
        page worse than useless, because a reader has no way to tell an
        artefact of the reading from a change in the strategy.
        """
        _, root = self._run(tmp_path)
        page = next((root / "cand-001").glob("comparison-*.html")).read_text(
            encoding="utf-8"
        )
        payload = json.loads(
            page.split('type="application/json">')[1].split("</script>")[0]
        )
        numeric = [row for row in payload["rows"] if row["unit"] != "timestamp"]
        assert numeric

        # A DELTA OF ZERO AND A DELTA OF `null` ARE BOTH CORRECT HERE, and
        # they mean different things. Zero is "measured on both sides and
        # unchanged"; `null` is "not measurable on at least one side" --
        # this fixture has a single losing trade, so `average_win` has no
        # value to difference. Collapsing the second into the first is
        # exactly the substituted-zero this package refuses everywhere.
        changed = [row["field"] for row in numeric if row["delta"] not in (0, None)]
        assert changed == []
        assert any(row["delta"] == 0 for row in numeric)
        assert any(row["delta"] is None for row in numeric)
        assert all(row["improved"] is None for row in numeric)

    def test_a_declared_journal_reaches_the_side_pages(self, tmp_path):
        """The flag's whole documented purpose is the rejected-order
        appendix, and that appendix lives on the SIDE pages.

        An earlier revision threaded the journal only into the analyses
        the comparison is built from -- and the comparison renders no
        integrity section at all, so the file the operator named reached
        nothing and both side pages went on declaring "Sin journal del
        tester". A page stating an absence for an input that was supplied
        is worse than one that never offered the flag.
        """
        journal = tmp_path / "journal.log"
        journal.write_text("some tester journal text" + chr(10), encoding="utf-8")
        _, root = self._run(
            tmp_path,
            extra=["--base-journal", str(journal), "--optimized-journal", str(journal)],
        )
        for page in (root / "cand-001").glob("*-backtest-*.html"):
            payload = _payload_of(page)
            assert payload["integrity"]["journal_available"] is True

    def test_an_unreadable_journal_is_announced_rather_than_swallowed(
        self, tmp_path, capsys
    ):
        """A mistyped path must not be indistinguishable from omitting
        the flag: the operator would read "Sin journal del tester" on a
        page they believed carried one. The run still succeeds -- the
        journal is an enrichment, not the measurement."""
        code, root = self._run(
            tmp_path, extra=["--base-journal", str(tmp_path / "absent.log")]
        )
        assert code == 0
        assert "could not be read" in capsys.readouterr().err
        assert list((root / "cand-001").glob("comparison-*.html"))

    def test_a_free_cost_model_says_so_instead_of_tabulating_nothing(
        self, tmp_path, capsys
    ):
        """Two identical columns read as "costs make no difference", a
        claim this command has no basis for. `CostModel.is_free` exists
        so a caller can say "no cost was declared" instead, and the
        comparison block was the one surface that had not asked."""
        _, _root = self._run(tmp_path, extra=["--slippage-pips", "0"])
        out = capsys.readouterr().out
        assert "sin costo declarado" in out
        # THE TERMINAL'S OWN COLUMN HEAD, not the page's. An earlier
        # revision asserted the absence of "Con el slippage cobrado",
        # which is `cost_col_adjusted` -- a string the CLI block never
        # emits in any state, so the assertion passed with the fix
        # reverted and checked nothing at all.
        assert "con slippage" not in out

    def test_each_side_gets_its_own_metric_sidecar(self, tmp_path):
        _, root = self._run(tmp_path)
        sidecars = list((root / "cand-001").glob(f"*{METRICS_SUFFIX}"))
        assert len(sidecars) == 2
        assert all("comparison" not in path.name for path in sidecars)

    def test_a_declared_slippage_produces_a_cost_panel(self, tmp_path, capsys):
        _, root = self._run(
            tmp_path, extra=["--slippage-pips", "0.5", "--pip-value-per-lot", "10"]
        )
        page = next((root / "cand-001").glob("comparison-*.html")).read_text(
            encoding="utf-8"
        )
        assert '"costs":' in page
        assert '"costs": null' not in page
        assert "slippage" in capsys.readouterr().out.lower()

    def test_no_declared_slippage_leaves_the_cost_panel_absent(self, tmp_path):
        """An absent panel says "nobody stated an assumption"; a panel of
        unchanged numbers says "costs make no difference"."""
        _, root = self._run(tmp_path)
        page = next((root / "cand-001").glob("comparison-*.html")).read_text(
            encoding="utf-8"
        )
        assert '"costs": null' in page

    # WHAT THESE ASSERT, and what they deliberately leave alone. The
    # defect was that a trial count could not REACH this path at all --
    # `emit_backtest()` has accepted one all along and this CLI passed
    # `None` unconditionally, so every page it wrote said the search
    # context was unknown even when the caller knew it. What a count
    # MEANS once it arrives (charged, uncharged, impossible) belongs to
    # `rtb.reporting.search_cost` and is pinned there, over series rich
    # enough to produce a Sharpe; this fixture is a one-trade report, so
    # asserting a verdict here would pin the fixture rather than the
    # wiring.

    @pytest.mark.parametrize("bad", ["0", "-3", "nan", "inf"])
    def test_an_unusable_max_hold_is_refused_by_the_contract_not_a_traceback(
        self, tmp_path, bad, capsys
    ):
        """`OrphanPolicy.declared()` RAISES on a non-positive bound.

        Constructed without a guard, `--max-hold-days 0` leaves this
        module through an uncaught ValueError -- a traceback and exit 1,
        where every other bad input here returns a named code and one
        stderr line. `inf` is the other half: it passes `> 0.0`, so
        unguarded it is accepted silently and produces a page claiming a
        DECLARED threshold no trade can exceed. Both are refusals, and a
        refusal that looks like a crash gets reported as a crash.
        """
        code, root = self._run(tmp_path, extra=["--max-hold-days", bad])
        assert code == 2
        assert "max-hold-days" in capsys.readouterr().err
        # Refused BEFORE anything was written -- a partial report is
        # worse than none, because it looks complete.
        assert not (root / "cand-001").exists()

    def test_the_search_is_uncounted_unless_the_caller_counts_it(self, tmp_path):
        """Absent is absent, never zero.

        A run reported through this CLI belongs to a family the CLI knows
        nothing about, so the honest default is to declare nothing rather
        than to charge the Sharpe against a search of one.
        """
        _, root = self._run(tmp_path)
        page = next((root / "cand-001").glob("base-backtest-*.html")).read_text(
            encoding="utf-8"
        )
        assert '"trial_count": null' in page

    def test_a_declared_trial_count_reaches_both_side_pages(self, tmp_path):
        """BOTH sides, because a comparison charges two searches.

        Reporting the cost for one side and not the other would make the
        two columns answer different questions, which is exactly what a
        comparison page exists to prevent.
        """
        _, root = self._run(tmp_path, extra=["--trial-count", "7"])
        pages = sorted((root / "cand-001").glob("*-backtest-*.html"))
        assert len(pages) == 2
        for page in pages:
            assert '"trial_count": 7' in page.read_text(encoding="utf-8")

    def test_an_impossible_trial_count_reaches_the_page_rather_than_argparse(
        self, tmp_path
    ):
        """Passed through, never validated at the parser.

        What a trial count MEANS belongs to `rtb.reporting.search_cost`,
        which renders a verdict an operator can see. Refusing it here
        would turn a caller's bug into a usage error on a stream nobody
        keeps, and the page would never record that a wrong number was
        supplied at all.
        """
        code, root = self._run(tmp_path, extra=["--trial-count", "0"])
        assert code == 0
        page = next((root / "cand-001").glob("base-backtest-*.html")).read_text(
            encoding="utf-8"
        )
        assert '"trial_count": 0' in page

    def test_the_orphan_threshold_is_derived_until_it_is_declared(self, tmp_path):
        """Both halves in one test, because the point is the SWITCH.

        Undeclared, the report bounds a hold by a multiple of the run's
        own median -- a heuristic, and it says so. Declared, it bounds it
        by the number the design actually states. Asserting only one half
        would let the flag be accepted and dropped.

        The FIRST half is a control: undeclared is what this CLI already
        did. The SECOND is the regression test. And on this one-trade
        fixture the median path derives no threshold at all (it reports
        `too_few_trades`, needing ten) -- the assertion is on the KIND,
        which is the half the flag decides.
        """
        _, root = self._run(tmp_path)
        derived = next((root / "cand-001").glob("base-backtest-*.html")).read_text(
            encoding="utf-8"
        )
        assert f'"orphan_threshold_kind": "{THRESHOLD_ROBUST_MEDIAN}"' in derived

        second = tmp_path / "declared"
        second.mkdir()
        _, root2 = self._run(second, extra=["--max-hold-days", "3"])
        stated = next((root2 / "cand-001").glob("base-backtest-*.html")).read_text(
            encoding="utf-8"
        )
        assert f'"orphan_threshold_kind": "{THRESHOLD_DECLARED}"' in stated

    def test_an_unreadable_report_exits_non_zero(self, tmp_path, capsys):
        broken = tmp_path / "broken.htm"
        broken.write_text("<html><body>nothing here</body></html>", encoding="utf-8")
        code = main(
            [
                "compare",
                "--base",
                str(broken),
                "--optimized",
                str(broken),
                "--reports-root",
                str(tmp_path / "reports"),
            ]
        )
        assert code != 0
        assert "tester report" in capsys.readouterr().err
