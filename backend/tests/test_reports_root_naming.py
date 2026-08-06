"""The two readings the index heading and its stage column rest on.

`rtb.reports_root` is a LEAF both scanners import -- `rtb.reporting`
writes reports and `rtb.api` serves them, and the two may not import
each other. Every rule here therefore has exactly one home, and these
tests are what stops a second one growing.
"""

from __future__ import annotations

import pytest

from rtb.reports_root import (
    PHASE_CANDIDATE,
    PHASE_DESIGN,
    PIPELINE_STAGES,
    PROVENANCE_EXPLORATORY,
    PROVENANCE_PIPELINE,
    classify_report,
    describe_slug,
    split_stage,
)


class TestSplittingAStageNeverPromotesIt:
    """THE ORDER AGAINST `classify_report()` IS THE WHOLE RISK.

    A stage is `pipeline` because it IS a reserved name, so classifying
    the split BASE of `in-sample-ec50` answers `pipeline` for a run no
    gate ever saw. Measured on the operator's tree at the time this
    landed: 12 exploratory reports would have been promoted that way,
    which is the index lending a gate's authority to a hand-driven
    tanteo -- the exact confusion the pipeline/exploratory split exists
    to remove, inverted.
    """

    @pytest.mark.parametrize(
        "stage",
        [
            "in-sample-ec50",
            "in-sample-sl30",
            "in-sample-nofilter",
            "in-sample-long-only",
            "optimization-long-only-tp7",
        ],
    )
    def test_a_variant_is_exploratory_and_its_base_is_not(self, stage: str) -> None:
        base, variant = split_stage(stage)
        assert variant, "this fixture is meant to be a variant"
        # What the scanners must do: classify the FULL recorded stage.
        assert classify_report(stage, None) == PROVENANCE_EXPLORATORY
        # What they must NOT do, stated so the hazard is visible:
        assert classify_report(base, None) == PROVENANCE_PIPELINE

    def test_the_canonical_stage_itself_stays_pipeline(self) -> None:
        assert split_stage("in-sample") == ("in-sample", None)
        assert classify_report("in-sample", None) == PROVENANCE_PIPELINE


class TestSplitStage:
    @pytest.mark.parametrize("stage", sorted(PIPELINE_STAGES))
    def test_every_reserved_name_splits_to_itself_with_no_variant(
        self, stage: str
    ) -> None:
        assert split_stage(stage) == (stage, None)

    @pytest.mark.parametrize(
        ("stage", "expected"),
        [
            ("in-sample-ec50", ("in-sample", "ec50")),
            ("out-of-sample-tp7", ("out-of-sample", "tp7")),
            ("monte-carlo-seed3", ("monte-carlo", "seed3")),
            # A variant may itself carry dashes; only the FIRST boundary
            # after the reserved name is a boundary.
            ("in-sample-2021-2023-sma50", ("in-sample", "2021-2023-sma50")),
        ],
    )
    def test_a_reserved_prefix_splits_at_its_own_boundary(
        self, stage: str, expected: tuple[str, str]
    ) -> None:
        assert split_stage(stage) == expected

    @pytest.mark.parametrize(
        "stage",
        [
            "diagnostic",
            "mcp",
            "trendfilter-2021-2023-sma50",
            "sig-h4-2018-2020-sma50",
            "risk50-2024-2025",
        ],
    )
    def test_a_name_a_human_composed_is_left_whole(self, stage: str) -> None:
        """Chopping at the first dash would invent a structure the name
        never had, and would report `trendfilter` as a stage that does
        not exist. A name this function does not recognise is reported
        as it was written."""
        assert split_stage(stage) == (stage, None)

    def test_a_trailing_dash_is_not_a_variant(self) -> None:
        """An empty label would render as a blank cell under a column
        header promising what was varied."""
        assert split_stage("in-sample-") == ("in-sample-", None)

    def test_none_survives(self) -> None:
        assert split_stage(None) == (None, None)


class TestDescribeSlug:
    """The heading defect, in one function.

    `...-turtle-donchian-001` and `...-turtle-donchian-c001` are the
    design and the candidate for ONE idea, and they differ by a single
    character. The index drew both headings as the raw slug, so an
    operator reading it asked why the same thing was listed twice.
    """

    def test_the_one_character_apart_pair_reads_as_two_phases(self) -> None:
        design = describe_slug("20260805-eurusd-h4-turtle-donchian-001")
        candidate = describe_slug("20260805-eurusd-h4-turtle-donchian-c001")
        assert design == ("2026-08-05 · EURUSD H4 · turtle-donchian", PHASE_DESIGN)
        assert candidate == ("2026-08-05 · EURUSD H4 · turtle-donchian", PHASE_CANDIDATE)
        # Same idea, different phase -- which is exactly what the two
        # directories are, and what the heading never said.
        assert design[0] == candidate[0]
        assert design[1] != candidate[1]

    @pytest.mark.parametrize(
        ("slug", "title"),
        [
            ("20260804-xauusd-m5-macd-rsi-c001", "2026-08-04 · XAUUSD M5 · macd-rsi"),
            (
                "20260805-eurusd-h1-turtle-donchian-001",
                "2026-08-05 · EURUSD H1 · turtle-donchian",
            ),
            ("20260804-eurusd-d1-rsi2-connors-002", "2026-08-04 · EURUSD D1 · rsi2-connors"),
        ],
    )
    def test_a_date_first_slug_reads_as_symbol_timeframe_and_idea(
        self, slug: str, title: str
    ) -> None:
        assert describe_slug(slug)[0] == title

    @pytest.mark.parametrize(
        "slug",
        ["eurusd-h1-rsi2-connors-001", "rsi2-connors-d1-c001", "not-an-id"],
    )
    def test_a_slug_predating_the_convention_gets_no_title(self, slug: str) -> None:
        """Ten directories here predate the date-first rule. A confident
        wrong title is worse than the id the operator can already read,
        so the caller falls back to the slug."""
        assert describe_slug(slug)[0] is None

    def test_two_campaigns_of_one_idea_do_not_share_a_title(self) -> None:
        """The date is in the title because without it the title is not
        unique. Measured on the operator's tree: these are two DIFFERENT
        campaigns of the same idea, and a title without the date rendered
        both headings identically -- trading "unique but unreadable" for
        "readable but ambiguous"."""
        first = describe_slug("20260804-xauusd-h4-macd-rsi-001")[0]
        second = describe_slug("20260805-xauusd-h4-macd-rsi-002")[0]
        assert first != second
        assert first is not None and second is not None

    def test_a_fallback_directory_name_gets_no_title_and_a_default_phase(self) -> None:
        """`RunIdentity.slug` falls back to a bare symbol and finally to
        `unidentified`. Both land on `design`, which is the NEGATION of a
        candidate suffix rather than a reading -- the copy this feeds must
        not claim more than "no candidate id in the name"."""
        for slug in ("unidentified", "EURUSD"):
            title, phase = describe_slug(slug)
            assert title is None
            assert phase == PHASE_DESIGN

    @pytest.mark.parametrize(
        ("slug", "phase"),
        [
            ("rsi2-connors-d1-c001", PHASE_CANDIDATE),
            ("eurusd-h1-rsi2-connors-001", PHASE_DESIGN),
            ("20260805-eurusd-h4-turtle-donchian-c001", PHASE_CANDIDATE),
        ],
    )
    def test_phase_is_answered_even_when_the_title_is_not(
        self, slug: str, phase: str
    ) -> None:
        """Computed from the `-cNNN` suffix alone, on purpose: a
        directory whose title cannot be read still has a knowable
        phase, and that is the half that resolves the confusion."""
        assert describe_slug(slug)[1] == phase
