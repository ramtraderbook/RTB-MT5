"""Tests for `rtb.reporting.search_cost` and its two rendered surfaces.

The arithmetic lives in `rtb.analytics.sharpe` and is verified against an
independent hand computation in `test_analytics_sharpe.py`. What is under
test HERE is the reporting adapter: which of the five states a given
input reaches, and whether the terminal block says the same thing the
page payload does.

The state machine is the part worth pinning. THREE of the five states
produce no deflated figure and they are completely different findings --
`UNMEASURABLE` says the return series cannot support a Sharpe,
`UNCHARGED` says the Sharpe is fine and nobody supplied a search
context, and `IMPOSSIBLE_COUNT` says somebody supplied one below 1,
which cannot describe a search that contains the run being assessed.
Collapsing any two would make "we never counted the search" look exactly
like "we counted, it was fine", which is the silence the whole block
exists to break.

Every enumeration in this file is now DERIVED from `SearchCostVerdict`
rather than written out, and `_ONE_REPORT_PER_VERDICT` below is the
single place a new state has to be registered. That is not tidiness: the
counts in this docstring, the cp1252 coverage loop and this module's
class names all said "four" for two review rounds after the fifth state
landed, because each was maintained by hand and nothing failed when they
drifted. A hand-kept enumeration in a test is a claim like any other.
"""

from __future__ import annotations

import pytest

from rtb.reporting.payloads import search_cost_payload
from rtb.reporting.search_cost import (
    CONVENTIONAL_CONFIDENCE,
    SearchCostVerdict,
    search_cost_of_net_results,
)

NEWLINE = chr(10)
"""Spelled as `chr(10)` rather than an escape because these assertions
get authored through shell heredocs, where an escaped newline has
already been mangled into a real one twice."""

WINNING = [1.0, -0.5, 2.0, 0.5, -1.0]
"""The same series `test_analytics_sharpe.py` hand-computes, so a figure
here can be traced to an independently derived number rather than to
this module's own output."""


_ONE_REPORT_PER_VERDICT = {
    SearchCostVerdict.BELOW: lambda: search_cost_of_net_results(WINNING, trial_count=5),
    SearchCostVerdict.UNCHARGED: lambda: search_cost_of_net_results(WINNING, trial_count=None),
    SearchCostVerdict.CLEARS: lambda: search_cost_of_net_results(
        [1.0] * 6 + [0.9, 1.1], trial_count=1
    ),
    SearchCostVerdict.UNMEASURABLE: lambda: search_cost_of_net_results(
        [2.0, 2.0], trial_count=3
    ),
    SearchCostVerdict.IMPOSSIBLE_COUNT: lambda: search_cost_of_net_results(
        WINNING, trial_count=0
    ),
}
"""One reachable input per state, keyed by the state it must reach.

The keys are asserted against `SearchCostVerdict` itself, so a sixth
state cannot be added without either registering an input here or
failing `test_every_verdict_is_registered`. Every exhaustive check in
this file iterates this mapping instead of a written-out tuple."""


def test_every_verdict_is_registered() -> None:
    assert set(_ONE_REPORT_PER_VERDICT) == set(SearchCostVerdict)


@pytest.mark.parametrize("verdict", list(SearchCostVerdict), ids=lambda v: v.name)
def test_the_registered_input_reaches_the_state_it_is_filed_under(
    verdict: SearchCostVerdict,
) -> None:
    # Without this the mapping could satisfy the key check above while
    # every constructor returned the same state, and the coverage loops
    # would silently exercise one branch five times.
    assert _ONE_REPORT_PER_VERDICT[verdict]().verdict is verdict


class TestTheStates:
    def test_a_supplied_trial_count_charges_the_search(self) -> None:
        report = search_cost_of_net_results(WINNING, trial_count=5)
        assert report.verdict is SearchCostVerdict.BELOW
        assert report.charged is True
        assert report.trial_count == 5

    def test_no_trial_count_is_uncharged_not_unmeasurable(self) -> None:
        """The distinction the enum exists for. The Sharpe is fine; the
        search context is missing, and the page must say so rather than
        going quiet."""
        report = search_cost_of_net_results(WINNING, trial_count=None)
        assert report.verdict is SearchCostVerdict.UNCHARGED
        assert report.measurable is True
        assert report.charged is False
        assert report.sharpe_per_trade is not None
        assert report.selection_bar is None

    def test_a_flat_series_is_unmeasurable(self) -> None:
        """Zero dispersion divides by zero; the Sharpe is undefined and
        no trial count rescues it."""
        report = search_cost_of_net_results([2.0, 2.0, 2.0], trial_count=5)
        assert report.verdict is SearchCostVerdict.UNMEASURABLE
        assert report.measurable is False
        assert report.sharpe_per_trade is None

    def test_unmeasurable_outranks_uncharged(self) -> None:
        """Ordering matters: a degenerate series with a trial count
        reports the missing MEASUREMENT, not the missing search
        context. Reporting the latter sends a reader to fix the wrong
        end."""
        assert (
            search_cost_of_net_results([2.0, 2.0], trial_count=9).verdict
            is SearchCostVerdict.UNMEASURABLE
        )

    def test_the_same_series_stops_clearing_once_the_search_is_wide(self) -> None:
        """The whole point of the block, as a state change rather than a
        number: identical evidence, opposite conclusion, because the
        maximum was taken over more draws.

        MEASURED, not invented. A first draft of this test used a series
        whose per-trade Sharpe is 6.56, which clears the bar at any
        trial count this project can reach -- the assertion would have
        been green for the wrong reason and pinned nothing. This series
        sits at 0.3043: the bar is 0.0 at one trial, 0.4508 at five and
        1.1537 at five hundred, so the verdict genuinely turns between
        the first and the second."""
        borderline = [1.0, -0.5, 1.5, -0.8, 1.2, -0.6, 0.9, -0.4]
        assert search_cost_of_net_results(borderline, trial_count=1).verdict is (
            SearchCostVerdict.CLEARS
        )
        assert search_cost_of_net_results(borderline, trial_count=5).verdict is (
            SearchCostVerdict.BELOW
        )
        assert search_cost_of_net_results(borderline, trial_count=500).verdict is (
            SearchCostVerdict.BELOW
        )


class TestZeroIsNotNone:
    def test_a_zero_trial_count_gets_its_own_verdict(self) -> None:
        """A caller supplying 0 has a bug -- there is no search of size
        zero containing the run being assessed, which is itself one draw.

        NOT `UNCHARGED`, and that distinction is the point. Both states
        produce no deflated figure, so a first version collapsed them --
        and the page then told the operator "nobody informed how many
        prior attempts there were" when the caller HAD informed, with a
        number that cannot be true. Saying "unknown" about a wrong answer
        hides the wrong answer. It is still never promoted to 1, which
        would invent a selection bar out of a defect."""
        report = search_cost_of_net_results(WINNING, trial_count=0)
        assert report.verdict is SearchCostVerdict.IMPOSSIBLE_COUNT
        assert report.trial_count == 0
        assert report.charged is False
        # A NEGATIVE count lands in the same state, and an absent one
        # does not: the three are told apart, not merged.
        assert (
            search_cost_of_net_results(WINNING, trial_count=-3).verdict
            is SearchCostVerdict.IMPOSSIBLE_COUNT
        )
        assert (
            search_cost_of_net_results(WINNING, trial_count=None).verdict
            is SearchCostVerdict.UNCHARGED
        )

    def test_a_degenerate_series_still_reports_the_missing_measurement(self) -> None:
        """Ordering survives the new state: with BOTH a broken series and
        an impossible count, the missing MEASUREMENT is what the reader
        is sent to fix."""
        assert (
            search_cost_of_net_results([2.0, 2.0], trial_count=0).verdict
            is SearchCostVerdict.UNMEASURABLE
        )


class TestTheApproximationCaveatTravels:
    def test_it_is_set_exactly_when_a_deflated_figure_exists(self) -> None:
        """A field rather than a docstring note, so no renderer can show
        the number without the caveat reaching the same template."""
        assert search_cost_of_net_results(WINNING, trial_count=5).approximate is True
        assert search_cost_of_net_results(WINNING, trial_count=None).approximate is False
        assert search_cost_of_net_results([2.0, 2.0], trial_count=5).approximate is False


class TestThePayloadMatchesTheReport:
    def test_every_field_travels(self) -> None:
        report = search_cost_of_net_results(WINNING, trial_count=5)
        payload = search_cost_payload(report)
        assert payload["verdict"] == report.verdict.value
        assert payload["trial_count"] == 5
        assert payload["sharpe_per_trade"] == report.sharpe_per_trade
        assert payload["deflated_confidence"] == report.deflated_confidence
        assert payload["measurable"] is True
        assert payload["charged"] is True

    def test_probabilities_stay_probabilities(self) -> None:
        """The page multiplies at its own render boundary, exactly as the
        terminal block does. Converting here would make the payload's
        units disagree with `rtb.analytics.sharpe`, which is where a
        reader checks the arithmetic."""
        payload = search_cost_payload(search_cost_of_net_results(WINNING, trial_count=5))
        assert 0.0 <= float(payload["undeflated_confidence"]) <= 1.0  # type: ignore[arg-type]
        assert float(payload["undeflated_confidence"]) == pytest.approx(  # type: ignore[arg-type]
            0.7514497, abs=1e-6
        )


class TestTheTerminalBlock:
    def _text(self, trial_count: int | None) -> str:
        from rtb.reporting.cli import _search_cost_lines

        return "\n".join(
            _search_cost_lines(search_cost_of_net_results(WINNING, trial_count=trial_count))
        )

    def test_it_shows_both_confidences_or_neither(self) -> None:
        """The gap between them IS the search cost; printing one alone
        hides it in whichever direction flatters the run."""
        charged = self._text(5)
        assert "75,1 %" in charged
        assert "29,8 %" in charged

    def test_an_uncharged_block_still_names_the_sharpe(self) -> None:
        uncharged = self._text(None)
        assert "0,335" in uncharged
        assert "Barra de selección" not in uncharged

    def test_the_caveat_accompanies_the_deflated_figure(self) -> None:
        assert "Aproximación" in self._text(5)
        assert "Aproximación" not in self._text(None)

    def test_the_affirmative_marker_needs_the_conventional_threshold(self) -> None:
        """Clearing the selection bar is arithmetically identical to a
        deflated confidence above 0.5, so `[ok]` on a bare CLEARS would
        mark a coin flip. Both directions are asserted -- a test that
        only checks the marker's ABSENCE stays green if the marker is
        deleted."""
        from rtb.reporting.cli import _search_cost_lines

        assert "[ok]" not in self._text(5)  # BELOW
        assert "[ok]" not in self._text(None)  # UNCHARGED

        # A clear that is only a coin flip: present, but not affirmative.
        coin_flip = search_cost_of_net_results(
            [1.0, -0.5, 1.5, -0.8, 1.2, -0.6, 0.9, -0.4], trial_count=2
        )
        assert coin_flip.verdict is SearchCostVerdict.CLEARS
        assert coin_flip.confident is False
        assert "[ok]" not in NEWLINE.join(_search_cost_lines(coin_flip))

        # A confident clear earns it.
        confident = search_cost_of_net_results([1.0] * 6 + [0.9, 1.1], trial_count=1)
        assert confident.confident is True
        assert "[ok]" in NEWLINE.join(_search_cost_lines(confident))

    def test_a_near_miss_is_marked_apart_from_a_finding(self) -> None:
        """THREE markers, matching the page's three tiers. A run that
        cleared the selection bar without reaching the conventional
        confidence is a near miss; printing `[!]` for it made it read
        exactly like a search nobody counted, while the page was already
        separating the two."""
        from rtb.reporting.cli import _search_cost_lines

        near_miss = search_cost_of_net_results(
            [1.0, -0.5, 1.5, -0.8, 1.2, -0.6, 0.9, -0.4], trial_count=2
        )
        assert near_miss.verdict is SearchCostVerdict.CLEARS
        assert near_miss.confident is False
        near_miss_text = NEWLINE.join(_search_cost_lines(near_miss))
        assert "[.]" in near_miss_text
        assert "[!]" not in near_miss_text
        # A real finding against the strategy keeps the warning marker.
        assert "[!]" in self._text(5)

    def test_the_threshold_is_the_documented_convention(self) -> None:
        assert CONVENTIONAL_CONFIDENCE == 0.95

    def test_every_character_survives_cp1252(self) -> None:
        """This block is printed by `python -m rtb.orchestrator` on
        Windows, where `print()` raises `UnicodeEncodeError` on anything
        outside cp1252 -- turning a completed run into a traceback at the
        moment it reports its results. Measured rather than assumed:
        `rtb.reporting.cli`'s own module docstring records that exact
        crash."""
        from rtb.reporting.cli import _search_cost_lines

        # DERIVED FROM THE ENUM, not written out. A hand-kept tuple here
        # said "Every state" while listing four of five for two review
        # rounds -- and the one it omitted was `IMPOSSIBLE_COUNT`, the
        # only branch whose rendering code had just been added. The
        # guard was inverted with respect to the change it accompanied.
        for verdict, build in _ONE_REPORT_PER_VERDICT.items():
            report = build()
            assert report.verdict is verdict
            NEWLINE.join(_search_cost_lines(report)).encode("cp1252")

    def test_the_impossible_count_is_rendered_under_its_own_label(self) -> None:
        """The offending value reaches the terminal, and NOT under
        `sc_trials`.

        Two failures this pins, both of which shipped: rendering nothing
        at all (the state says a number is impossible without saying
        which), and rendering it under "diseños registrados con la misma
        huella estructural" -- a measured provenance the state exists to
        deny. Nothing asserted either surface until now, so deleting the
        row kept the suite green."""
        from rtb.reporting.cli import _search_cost_lines
        from rtb.reporting.copy_es import COPY

        report = _ONE_REPORT_PER_VERDICT[SearchCostVerdict.IMPOSSIBLE_COUNT]()
        block = NEWLINE.join(_search_cost_lines(report))

        assert COPY["sc_trials_received"] in block
        assert COPY["sc_trials"] not in block
        assert "0" in block
