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

from rtb.reports_root import PIPELINE_STAGES

_PAGE = (
    Path(__file__).resolve().parents[2] / "frontend" / "report" / "index" / "page.js"
)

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
