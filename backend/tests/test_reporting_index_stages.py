"""The index page holds a copy of the pipeline-stage set. Pin it.

`rtb.reports_root.PIPELINE_STAGES` is the definition, and the index page
carries a literal copy of it because it must: the API sends `kind` per
report, but a listing served by an older API sends none, and the page
falls back to the reserved-stage rule rather than dumping every gated run
into the exploratory block.

That copy is a SECOND PLACE THE SET IS WRITTEN, so it can drift. It
already nearly did -- `approved-for-demo` was added to the Python set for
the terminal summary page, and nothing would have failed had the page's
list been left at seven. The consequence is not cosmetic: the one page
that summarises a whole approved candidate would have been filed under
"exploración", beside hand-driven sweeps.

A source-text check is the honest tool here for the same reason
`test_reporting.py` gives for the findings fields: this is a constant
list, not behaviour, and comparing the two literals is exactly the
assertion worth making. The page's own behaviour is covered by
`frontend/report/index/page.test.js`, which runs it under jsdom.
"""

from __future__ import annotations

import re
from pathlib import Path

from rtb.reports_root import (
    PIPELINE_STAGES,
    PROVENANCE_EXPLORATORY,
    PROVENANCE_PIPELINE,
    classify_report,
    parse_report_stem,
)

_PAGE = (
    Path(__file__).resolve().parents[2] / "frontend" / "report" / "index" / "page.js"
)

_REPO = Path(__file__).resolve().parents[2]

_LITERAL = re.compile(r"var PIPELINE_STAGES = \[(.*?)\];", re.DOTALL)


def _stages_named_by_the_page() -> set[str]:
    match = _LITERAL.search(_PAGE.read_text(encoding="utf-8"))
    assert match is not None, (
        "the index page no longer declares `var PIPELINE_STAGES = [...]`; "
        "this guard cannot read it, which is a failure and not a pass"
    )
    return set(re.findall(r'"([^"]+)"', match.group(1)))


def test_the_page_names_exactly_the_reserved_stages() -> None:
    page = _stages_named_by_the_page()
    assert page == set(PIPELINE_STAGES), (
        "the index page's stage list has drifted from "
        f"rtb.reports_root.PIPELINE_STAGES: only in the page {page - set(PIPELINE_STAGES)}, "
        f"only in Python {set(PIPELINE_STAGES) - page}"
    )


def test_the_terminal_stage_is_among_them() -> None:
    """Named on its own, because it is the one the drift would have
    silently mislaid and the one an operator most needs to find."""
    assert "approved-for-demo" in _stages_named_by_the_page()


def test_true_walk_forward_is_a_pipeline_stage() -> None:
    assert "true-walk-forward" in _stages_named_by_the_page()


def test_the_decisive_revalidation_stage_is_reserved() -> None:
    """`winner-revalidation` is a stage only the driver emits.

    It is the funnel's Model4 revalidation of the frozen shortlist, and
    it named no member of either copy -- so a decisive revalidation
    report fell to the name-based fallback and was drawn as a
    hand-driven tanteo, beside sweeps no gate ever saw.

    A DESCRIPTIVE reserved-run label and nothing more: it says the
    driver wrote the report. Whether the measurement behind that name is
    authenticated is decided where the native evidence is read, which is
    neither of these constants.
    """
    assert "winner-revalidation" in PIPELINE_STAGES
    assert "winner-revalidation" in _stages_named_by_the_page()


def test_the_recorded_name_classifies_the_decisive_revalidation_as_pipeline() -> None:
    """The classification rule itself, on an appropriately shaped name.

    Exercised through `parse_report_stem` + `classify_report` -- the two
    calls the scanners make -- rather than by handing `classify_report` a
    string this test chose. The name is the writer's own
    `<stage>-<yyyymmdd>-<hhmmss>` shape, so what is under test is the
    rule that reads a recorded report, not a mock of it.
    """
    stage, generated_at = parse_report_stem("winner-revalidation-20260827-101500")
    assert stage == "winner-revalidation"
    assert generated_at == "2026-08-27 10:15:00"
    assert classify_report(stage, None) == PROVENANCE_PIPELINE
    # A VARIANT IS NOT PROMOTED, which is why the reserved set is matched
    # WHOLE and never as a prefix: a name that merely begins with a
    # reserved stage is still a name a human chose, exactly as
    # `in-sample-ec50` is.
    assert (
        classify_report("winner-revalidation-legacy", None) == PROVENANCE_EXPLORATORY
    )


# --------------------------------------------------------------------------
# T4.4: the retained cost record is labelled from the same Spanish copy
# --------------------------------------------------------------------------

_COST_LABEL_KEYS = (
    "mc_cost_source", "mc_cost_observed", "mc_cost_valid", "mc_cost_currency",
    "mc_cost_spread", "mc_cost_swap", "mc_cost_cutoff", "mc_cost_multipliers",
    "mc_cost_trades", "mc_cost_charged", "mc_cost_nights", "mc_cost_lot_nights",
    "mc_cost_calc_mode", "mc_cost_profit_currency", "mc_cost_profile",
    "mc_cost_limitations", "mc_cost_unit_points", "mc_cost_unit_swap",
    "mc_cost_weekdays", "mc_cost_clock", "mc_cost_version", "mc_cost_model",
    "mc_cost_unlabelled", "mc_cost_profile_currency", "mc_cost_symbol",
    "mc_cost_symbol_suffix", "mc_cost_point", "mc_cost_contract_size",
    "mc_cost_clock_reference",
)


def test_the_index_embeds_the_cost_labels_its_renderer_reads() -> None:
    import json
    from datetime import datetime

    from rtb.reporting.copy_es import MONTE_CARLO_COST_COPY
    from rtb.reporting.index_page import render_index_page

    page = render_index_page((), generated_at=datetime(2026, 1, 1), root_label="reports")
    match = re.search(r'<script id="report-data" type="application/json">(.*?)</script>',
                      page, re.S)
    assert match is not None
    copy = json.loads(match.group(1))["copy"]
    for key in _COST_LABEL_KEYS:
        assert copy[key] == MONTE_CARLO_COST_COPY[key]
    script = (_REPO / "frontend" / "report" / "index" / "page.js").read_text(encoding="utf-8")
    for key in _COST_LABEL_KEYS:
        assert key in script, key


_CAPITAL_LABEL_KEYS = (
    "mc_dist_capital", "mc_dist_capital_reference", "mc_dist_basis_note",
    "mc_dist_basis_note_reference", "mc_dist_m_net_profit_pct_reference",
    "mc_dist_m_max_drawdown_pct_reference",
)


def test_the_index_embeds_the_capital_provenance_labels_its_renderer_reads() -> None:
    """T8: the catalogue names a legacy calculation capital from the same copy."""
    import json
    from datetime import datetime

    from rtb.reporting.copy_es import MONTE_CARLO_DISTRIBUTION_COPY
    from rtb.reporting.index_page import render_index_page

    page = render_index_page((), generated_at=datetime(2026, 1, 1), root_label="reports")
    match = re.search(r'<script id="report-data" type="application/json">(.*?)</script>',
                      page, re.S)
    assert match is not None
    copy = json.loads(match.group(1))["copy"]
    script = (_REPO / "frontend" / "report" / "index" / "page.js").read_text(encoding="utf-8")
    for key in _CAPITAL_LABEL_KEYS:
        assert copy[key] == MONTE_CARLO_DISTRIBUTION_COPY[key]
    for key in ("mc_dist_capital_reference", "mc_dist_basis_note_reference"):
        assert key in script, key
    module = (_REPO / "frontend" / "report" / "final-results" / "presentation.mjs").read_text(
        encoding="utf-8")
    for key in ("mc_dist_m_net_profit_pct_reference", "mc_dist_m_max_drawdown_pct_reference"):
        assert MONTE_CARLO_DISTRIBUTION_COPY[key] in module, key


def test_the_final_results_journey_uses_the_same_cost_wording() -> None:
    from rtb.reporting.copy_es import MONTE_CARLO_COST_COPY

    module = (_REPO / "frontend" / "report" / "final-results" / "presentation.mjs").read_text(
        encoding="utf-8")
    for key in _COST_LABEL_KEYS:
        text = MONTE_CARLO_COST_COPY[key]
        if "{currency}" in text:
            text = text.split("{currency}")[1].strip()
        assert text in module, key
    for key, text in MONTE_CARLO_COST_COPY.items():
        if key.startswith("mc_cost_lim_"):
            assert text in module, key


_NEW_INDEX_COPY = {
    "index_kpi_candidates": "Candidatos",
    "index_mc_ladder_note": (
        "La posición usa el rango propio de cada fila y solo es dibujo: los valores "
        "impresos son los registrados."
    ),
}

_EXISTING_INDEX_ACCESSIBILITY_KEYS = {
    "index_metric_legend", "index_defs_title", "index_filter_label",
    "index_filter_stage", "index_filter_kind", "index_filter_all",
    "index_filter_summary", "index_filter_empty", "index_filter_clear",
}


def test_the_index_embeds_exactly_two_new_copy_keys_and_changes_no_existing_one() -> None:
    """S45/S46: two keys, only in the index's own dict; every other value as shipped."""
    import json
    from datetime import datetime

    from rtb.reporting.copy_es import (
        COPY,
        MONTE_CARLO_COST_COPY,
        MONTE_CARLO_DISTRIBUTION_COPY,
    )
    from rtb.reporting.index_page import _INDEX_ACCESSIBILITY_COPY, render_index_page

    page = render_index_page((), generated_at=datetime(2026, 1, 1), root_label="reports")
    match = re.search(r'<script id="report-data" type="application/json">(.*?)</script>',
                      page, re.S)
    assert match is not None
    copy = json.loads(match.group(1))["copy"]
    for key, value in _NEW_INDEX_COPY.items():
        assert copy[key] == value
        assert _INDEX_ACCESSIBILITY_COPY[key] == value
        for shared in (COPY, MONTE_CARLO_DISTRIBUTION_COPY, MONTE_CARLO_COST_COPY):
            assert key not in shared
    assert set(_INDEX_ACCESSIBILITY_COPY) == (
        _EXISTING_INDEX_ACCESSIBILITY_KEYS | set(_NEW_INDEX_COPY)
    )
    shipped = {**COPY, **MONTE_CARLO_DISTRIBUTION_COPY, **MONTE_CARLO_COST_COPY}
    existing = {k: v for k, v in _INDEX_ACCESSIBILITY_COPY.items() if k not in _NEW_INDEX_COPY}
    assert {k: v for k, v in copy.items() if k not in _NEW_INDEX_COPY} == {**shipped, **existing}


def test_the_ladder_note_is_byte_identical_to_the_final_results_sentence() -> None:
    module = (_REPO / "frontend" / "report" / "final-results" / "presentation.mjs").read_text(
        encoding="utf-8")
    assert _NEW_INDEX_COPY["index_mc_ladder_note"] in module


def test_the_index_declares_a_theme_color_for_each_color_scheme() -> None:
    """The browser chrome follows the same light/dark grounds as `tokens.css`."""
    from datetime import datetime

    from rtb.reporting.index_page import render_index_page

    page = render_index_page((), generated_at=datetime(2026, 1, 1), root_label="reports")
    head = page.split("</head>", 1)[0]
    assert (
        '<meta name="theme-color" content="#eef0f2" media="(prefers-color-scheme: light)">'
        in head
    )
    assert (
        '<meta name="theme-color" content="#0e1013" media="(prefers-color-scheme: dark)">'
        in head
    )


_CONVERSION_LABEL_KEYS = (
    "mc_cost_conv_currencies", "mc_cost_conv_route", "mc_cost_conv_side_ask",
    "mc_cost_conv_side_bid_inverse", "mc_cost_conv_policy",
    "mc_cost_conv_quote_latest_at_or_before_close",
    "mc_cost_conv_fill_none_outside_evidence_window", "mc_cost_conv_evidence",
    "mc_cost_conv_trades",
)
_CONVERSION_LIMITATION_KEYS = (
    "mc_cost_lim_extra_spread_converted_at_close_quote_only",
    "mc_cost_lim_quote_freshness_limit_not_tick_completeness",
    "mc_cost_lim_net_pnl_and_account_currency_swap_not_converted",
)


def test_the_conversion_summary_uses_one_wording_on_every_surface() -> None:
    """FX5: the index embeds and reads the conversion labels; final-results repeats them."""
    import json
    from datetime import datetime

    from rtb.reporting.copy_es import MONTE_CARLO_COST_COPY
    from rtb.reporting.index_page import render_index_page
    from rtb.robustness.costs import CONVERSION_LIMITATIONS

    assert tuple(f"mc_cost_lim_{code}" for code in CONVERSION_LIMITATIONS) == (
        _CONVERSION_LIMITATION_KEYS)
    page = render_index_page((), generated_at=datetime(2026, 1, 1), root_label="reports")
    match = re.search(r'<script id="report-data" type="application/json">(.*?)</script>',
                      page, re.S)
    assert match is not None
    copy = json.loads(match.group(1))["copy"]
    script = (_REPO / "frontend" / "report" / "index" / "page.js").read_text(encoding="utf-8")
    module = (_REPO / "frontend" / "report" / "final-results" / "presentation.mjs").read_text(
        encoding="utf-8")
    for key in _CONVERSION_LABEL_KEYS + _CONVERSION_LIMITATION_KEYS:
        assert copy[key] == MONTE_CARLO_COST_COPY[key]
        assert MONTE_CARLO_COST_COPY[key].split("{seconds}")[0] in module, key
    for key in ("mc_cost_conv_currencies", "mc_cost_conv_route", "mc_cost_conv_policy",
                "mc_cost_conv_evidence", "mc_cost_conv_trades"):
        assert key in script, key
