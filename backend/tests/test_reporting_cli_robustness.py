"""The terminal block for a robustness stage.

`format_robustness_measurement` shipped with no test at all, and a
re-judgment found what that cost: the criterion label was sliced at 36
characters, so four labels were eaten mid-word and one lost its closing
parenthesis -- in a block where a context row's threshold column is only
an em dash, so the truncated label was the ONLY in-band explanation of
why the row was unscored.

`cli.py`'s own `_rows()` states the rule that block broke, in a comment
recording the previous time this happened: "TOO LONG FOR A COLUMN GETS
ITS OWN LINE, NEVER AN ELLIPSIS ... A report that hides a number is worse
than one that wraps."

The other theme is cp1252. Every character this module emits has to
survive the default Windows console encoding, because `print()` raises on
anything outside it -- which would turn a completed pipeline run into a
traceback at the moment it reported its results.
"""

from __future__ import annotations

from types import SimpleNamespace

from rtb.reporting.cli import _CRITERION_LABEL_WIDTH, format_robustness_measurement
from rtb.reporting.copy_es import COPY
from rtb.reporting.criteria import AT_LEAST, AT_MOST, criterion
from rtb.reporting.models import RunIdentity

IDENTITY = RunIdentity(symbol="EURUSD", period="D1", candidate_id="cand-001")


def _view(*criteria):
    return SimpleNamespace(identity=IDENTITY, criteria=tuple(criteria))


def _block(*criteria, stage: str = "walk-forward") -> str:
    return format_robustness_measurement(_view(*criteria), stage=stage)


class TestNoLabelIsEverCut:
    def test_a_long_label_survives_whole(self):
        """`Concentración: mayor aporte de un fold` is 38 characters and
        was rendered as `Concentración: mayor aporte de un fo`."""
        block = _block(
            criterion(
                "wf_c_profit_share",
                measured=0.72,
                threshold=0.65,
                direction=AT_MOST,
                unit="fraction",
            )
        )
        assert COPY["wf_c_profit_share"] in block

    def test_every_criterion_label_in_the_copy_survives_whole(self):
        """Swept rather than sampled: the truncation ate FOUR labels and a
        test naming one of them would have passed on the other three."""
        keys = [key for key in COPY if key.split("_")[1:2] == ["c"]]
        assert len(keys) >= 10, "the criterion-key sweep found almost nothing"
        for key in keys:
            block = _block(
                criterion(
                    key, measured=1.0, threshold=0.5, direction=AT_LEAST, unit="ratio"
                )
            )
            assert COPY[key] in block, f"{key} was cut"

    def test_a_long_label_pushes_its_values_to_the_next_line(self):
        """The rule is its own line, not a wider column -- a row that
        stretches past the block's width breaks the alignment every other
        row depends on."""
        long_key = "wf_c_profit_share"
        assert len(COPY[long_key]) > _CRITERION_LABEL_WIDTH
        block = _block(
            criterion(
                long_key,
                measured=0.72,
                threshold=0.65,
                direction=AT_MOST,
                unit="fraction",
            )
        )
        lines = [line for line in block.splitlines() if COPY[long_key] in line]
        assert len(lines) == 1
        assert lines[0].strip().endswith(COPY[long_key])

    def test_a_short_label_keeps_its_values_on_one_line(self):
        block = _block(
            criterion(
                "mc_c_risk_of_ruin",
                measured=0.0,
                threshold=None,
                direction=AT_MOST,
                unit="fraction",
                digits=4,
            )
        )
        line = next(line for line in block.splitlines() if COPY["mc_c_risk_of_ruin"] in line)
        # A `fraction` renders as a percentage with one decimal, matching
        # `RTBCriteria.value()` on the page side -- the campaign declares
        # "70 % of points", so reading 0,70 against that costs a
        # conversion on every row. `digits` governs the other units.
        assert "0,0 %" in line


class TestTheMarkerCarriesTheThreeWay:
    def test_a_pass_a_failure_and_an_unjudged_row_are_distinguishable(self):
        block = _block(
            criterion("wf_c_total_net", measured=5.0, threshold=0.0,
                      direction=AT_LEAST, unit="currency", strict=True),
            criterion("wf_c_profitable_fraction", measured=0.2, threshold=0.6,
                      direction=AT_LEAST, unit="fraction"),
            criterion("wf_c_worst_fold", measured=-88.4, threshold=None,
                      direction=AT_LEAST, unit="currency"),
        )
        lines = {
            key: next(line for line in block.splitlines() if COPY[key] in line)
            for key in ("wf_c_total_net", "wf_c_profitable_fraction", "wf_c_worst_fold")
        }
        assert lines["wf_c_total_net"].lstrip().startswith("*")
        assert lines["wf_c_profitable_fraction"].lstrip().startswith("!")
        # Neither marker: the row was not judged, and "!" would read as a
        # failure the pipeline never recorded.
        assert not lines["wf_c_worst_fold"].lstrip().startswith(("*", "!"))

    def test_a_strict_criterion_exactly_on_the_line_is_marked_failed(self):
        block = _block(
            criterion("wf_c_total_net", measured=0.0, threshold=0.0,
                      direction=AT_LEAST, unit="currency", strict=True)
        )
        line = next(line for line in block.splitlines() if COPY["wf_c_total_net"] in line)
        assert line.lstrip().startswith("!")


class TestTheMarginWearsTheCriterionsUnit:
    def test_a_fraction_margin_is_a_percentage_like_its_neighbours(self):
        """The margin column ignored the unit, so a row read
        `Medido 72,7 % / Umbral 65,0 % / Margen -0,08` -- three numbers on
        two scales, where the gap is 7,7 points."""
        block = _block(
            criterion("wf_c_profitable_fraction", measured=0.727, threshold=0.65,
                      direction=AT_LEAST, unit="fraction")
        )
        assert "+7,7 %" in block
        assert "+0,08" not in block

    def test_an_unmeasurable_margin_is_a_dash(self):
        block = _block(
            criterion("wf_c_worst_fold", measured=-88.4, threshold=None,
                      direction=AT_LEAST, unit="currency")
        )
        assert "—" in block


class TestEveryCharacterSurvivesTheWindowsConsole:
    def test_the_whole_block_encodes_as_cp1252(self):
        """`print()` raises `UnicodeEncodeError` outside cp1252 on the
        Windows hosts this runs on, which would turn a completed pipeline
        run into a traceback at the moment it reported its results."""
        for stage in ("walk-forward", "true-walk-forward", "sensitivity", "monte-carlo"):
            block = format_robustness_measurement(
                _view(
                    criterion("wf_c_total_net", measured=5.0, threshold=0.0,
                              direction=AT_LEAST, unit="currency", strict=True),
                    criterion("sn_c_degradation", measured=0.6, threshold=None,
                              direction=AT_MOST, unit="fraction"),
                ),
                stage=stage,
            )
            block.encode("cp1252")

    def test_true_walk_forward_uses_its_operator_title(self):
        block = _block(stage="true-walk-forward")
        assert COPY["twf_title"] in block

    def test_an_unknown_stage_does_not_print_a_missing_copy_key(self):
        block = format_robustness_measurement(_view(), stage="who-knows")
        assert "?" not in block.replace("?La ventaja", "")


class TestTheContextNoteIsPrinted:
    def test_it_explains_why_a_row_carries_no_verdict(self):
        """The note quoted the page's «el gate no lo evalúa» marking for
        one round -- a string the terminal never renders, since an
        unjudged row here shows a blank marker and an em dash. It now
        describes what this surface actually shows."""
        block = _block(
            criterion("mc_c_risk_of_ruin", measured=0.3, threshold=None,
                      direction=AT_MOST, unit="fraction", digits=4)
        )
        assert "SIN UMBRAL" in block
        assert "el gate no lo evalúa" not in block
