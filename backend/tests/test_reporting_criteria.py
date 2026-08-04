"""Tests for `rtb.reporting.criteria`.

One field in this module silently inverts a verdict, and everything here
is about it. `direction` decides which way the comparison runs, so a
margin computed without it turns a breached ceiling into a comfortable
pass -- and the page has no other source for that judgement.

The second theme is the three-way. `passed` is `True`, `False` or `None`,
and the third value is not decoration: an absent measurement and a failed
one look identical once collapsed, and this package refuses that
substitution everywhere else too.
"""

from __future__ import annotations

import pytest

from rtb.reporting.criteria import AT_LEAST, AT_MOST, criterion


class TestTheMarginMeansCompliance:
    def test_a_positive_margin_means_cleared_in_both_directions(self):
        """THE WHOLE POINT, and the reason this is not a subtraction.

        For an at-most criterion the raw difference has the opposite
        sign, so a ceiling beaten by a wide margin would read as the
        worst row on the page -- and a reader scanning a column of
        margins would act on it.
        """
        floor = criterion(
            "x", measured=0.80, threshold=0.60, direction=AT_LEAST, unit="fraction"
        )
        ceiling = criterion(
            "y", measured=0.40, threshold=0.65, direction=AT_MOST, unit="fraction"
        )
        assert floor.margin == pytest.approx(0.20)
        assert ceiling.margin == pytest.approx(0.25)
        assert floor.passed is True
        assert ceiling.passed is True

    def test_a_negative_margin_means_breached_in_both_directions(self):
        floor = criterion(
            "x", measured=0.50, threshold=0.60, direction=AT_LEAST, unit="fraction"
        )
        ceiling = criterion(
            "y", measured=0.90, threshold=0.65, direction=AT_MOST, unit="fraction"
        )
        assert floor.margin == pytest.approx(-0.10)
        assert ceiling.margin == pytest.approx(-0.25)
        assert floor.passed is False
        assert ceiling.passed is False

    def test_exactly_on_the_line_passes_by_default(self):
        """Almost every gate comparison this renders is INCLUSIVE.

        Drawing the boundary the other way would make the page report a
        failure the pipeline did not -- and a campaign declaring "at
        least 60%" against a measured 60% is the single most likely place
        for the two to disagree.

        The docstring used to say "in EVERY gate this renders", which the
        `strict` field below made false in the same change that added it.
        Two comparisons are exclusive; see the next class.
        """
        for direction in (AT_LEAST, AT_MOST):
            item = criterion(
                "x", measured=0.60, threshold=0.60, direction=direction, unit="fraction"
            )
            assert item.margin == pytest.approx(0.0)
            assert item.passed is True


class TestStrictExcludesTheBoundary:
    """`total_net_profit > 0` and `baseline_net_profit > 0` are STRICT.

    They are fixed terms of their gates' criteria and no campaign can
    configure them away, so a walk-forward netting exactly 0.00 is
    REJECTED. A panel drawing that boundary inclusively would print
    `cumple` beside a rejection -- the same page-disagrees-with-the-gate
    class as the omissions that made this field necessary.
    """

    def test_a_zero_margin_fails_when_strict(self):
        item = criterion(
            "x", measured=0.0, threshold=0.0, direction=AT_LEAST,
            unit="currency", strict=True,
        )
        assert item.margin == pytest.approx(0.0)
        assert item.passed is False

    def test_the_smallest_step_past_the_line_passes(self):
        item = criterion(
            "x", measured=0.01, threshold=0.0, direction=AT_LEAST,
            unit="currency", strict=True,
        )
        assert item.passed is True

    def test_strict_applies_to_a_ceiling_too(self):
        """Nothing this package renders needs it yet, and the field would
        be a trap if it silently did nothing in one direction."""
        item = criterion(
            "x", measured=5.0, threshold=5.0, direction=AT_MOST,
            unit="currency", strict=True,
        )
        assert item.margin == pytest.approx(0.0)
        assert item.passed is False

    def test_strict_never_turns_an_absent_measurement_into_a_failure(self):
        item = criterion(
            "x", measured=None, threshold=0.0, direction=AT_LEAST,
            unit="currency", strict=True,
        )
        assert item.passed is None

    def test_it_defaults_off(self):
        """Every OTHER criterion on every page relies on this default, so
        a change to it would silently re-draw a dozen boundaries."""
        assert criterion(
            "x", measured=1.0, threshold=1.0, direction=AT_LEAST, unit="ratio"
        ).passed is True


class TestTheThreeWay:
    def test_an_absent_measurement_is_not_a_failure(self):
        item = criterion(
            "x", measured=None, threshold=0.60, direction=AT_LEAST, unit="fraction"
        )
        assert item.margin is None
        assert item.passed is None
        assert item.passed is not False

    def test_an_absent_threshold_is_not_a_failure(self):
        """A measurement the campaign declared no line for is still worth
        showing -- the worst fold's net profit changes minds about a run
        that passed everything -- and it renders without a margin rather
        than against a fabricated zero."""
        item = criterion(
            "x", measured=-88.40, threshold=None, direction=AT_LEAST, unit="currency"
        )
        assert item.margin is None
        assert item.passed is None

    def test_a_non_finite_input_yields_no_verdict(self):
        """A non-finite value reaching the page is refused by
        `embed_json(allow_nan=False)` and costs the WHOLE report. It is
        stopped here, where it costs one row."""
        for bad in (float("nan"), float("inf")):
            item = criterion(
                "x", measured=bad, threshold=1.0, direction=AT_LEAST, unit="ratio"
            )
            assert item.margin is None
            assert item.passed is None


class TestTheShare:
    def test_it_makes_two_criteria_comparable_across_units(self):
        """Clearing a 0.60 fraction by 0.05 and a 5000 ceiling by 400 are
        both "about 8% clear", and that is the only way to rank them."""
        fraction = criterion(
            "x", measured=0.65, threshold=0.60, direction=AT_LEAST, unit="fraction"
        )
        currency = criterion(
            "y", measured=4600.0, threshold=5000.0, direction=AT_MOST, unit="currency"
        )
        assert fraction.margin_share == pytest.approx(0.0833, abs=1e-4)
        assert currency.margin_share == pytest.approx(0.08)

    def test_a_zero_threshold_has_no_share(self):
        item = criterion(
            "x", measured=5.0, threshold=0.0, direction=AT_LEAST, unit="count"
        )
        assert item.margin == pytest.approx(5.0)
        assert item.margin_share is None

    def test_the_share_uses_the_thresholds_magnitude(self):
        """A negative threshold must not flip the share's sign; the
        margin already carries the meaning."""
        item = criterion(
            "x", measured=-40.0, threshold=-50.0, direction=AT_LEAST, unit="currency"
        )
        assert item.margin == pytest.approx(10.0)
        assert item.margin_share == pytest.approx(0.2)


class TestTheDirectionIsValidated:
    def test_an_unknown_direction_is_refused_at_construction(self):
        """A typo here is not a crash, it is a page reporting a breached
        ceiling as a comfortable pass. It fails loudly instead."""
        with pytest.raises(ValueError, match="at_least"):
            criterion(
                "x", measured=1.0, threshold=1.0, direction="lower", unit="ratio"
            )
