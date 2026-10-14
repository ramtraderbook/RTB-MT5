"""Loads the presentation assets a generated page inlines.

The CSS and JavaScript live in `frontend/report/`, next to the React
operator shell, because that is where everything frontend in this
repository belongs -- a 400-line stylesheet embedded as a Python string
literal is not reviewable, not editable with syntax highlighting, and
not findable by anyone looking for "the frontend". See that directory's
own README for the layout and for why it is a second frontend rather
than part of the Vite app.

They are INLINED rather than linked because the generated page must be
self-contained: a strict CSP blocks every external stylesheet, script,
font and image, and the failure is silent -- the page still renders, just
unstyled and inert. So the files are read at generation time and written
into the output document.

    shared/  tokens.css, base.css, format.js, charts.js     -- every page
    <page>/  page.js, and an optional page.css           -- one page

ONE LOOK, ON PURPOSE. A selectable-theme axis briefly lived here so a
proposed redesign could be rendered beside the approved design on
identical data -- the same run, the same numbers, the same DOM, differing
only in a stylesheet, which is the only honest way to judge two designs
against each other rather than describe them. The operator compared the
two and kept the approved one, so the axis came out along with the
rejected theme: a one-value selector is machinery that reads like a
choice and offers none, and every renderer, the writer and both
composition roots would each have carried a parameter with exactly one
legal argument. If a redesign is proposed again, reintroduce the split
for the length of the comparison and collapse it on the decision.

## Two search locations, and why

1. `frontend/report/` relative to the repository root, resolved from this
   module's own path. This is the working-tree location and the one that
   matters for every way this project is actually run (`pip install -e`,
   `pytest` from the root, the three `__main__` composition roots).
2. `rtb/reporting/_assets/`, a copy `pyproject.toml`'s
   `force-include` places inside the wheel. Without it an installed,
   non-editable copy of this package would carry no assets at all, since
   `frontend/` sits outside `[tool.hatch.build.targets.wheel] packages`.

The working tree wins when both exist, so editing a stylesheet takes
effect immediately instead of being shadowed by a stale packaged copy.

## Missing assets are a hard failure

`AssetsUnavailableError` names every directory that was searched. The
alternative -- rendering the page without its stylesheet -- produces a
file that opens, contains every number, and is unreadable. An operator
would reasonably report that as "the report is broken" without any way
to see why, and a `try`/`except` that degraded to an unstyled page would
be the code choosing to ship that.
"""

from __future__ import annotations

from dataclasses import dataclass
from functools import cache
from pathlib import Path

__all__ = [
    "AssetsUnavailableError",
    "PageAssets",
    "asset_search_paths",
    "load_page_assets",
]

_SHARED_DIRECTORY = "shared"
_SHARED_STYLES: tuple[str, ...] = ("tokens.css", "base.css")
_SHARED_SCRIPTS: tuple[str, ...] = (
    "format.js",
    "charts.js",
    "criteria.js",
    "snapshot-renderer.js",
)
"""Load order is load-bearing and this is the whole reason the tuple is
here rather than four reads at the call site.

`format.js` publishes `RTBFormat`, which `charts.js`, `criteria.js` and
`snapshot-renderer.js` all read at definition time; `criteria.js` also
calls `RTBFormat.table`, and `snapshot-renderer.js` calls `RTBFormat.html`,
`.nf` and `.DASH` while DRAWING, which is why it must precede every page
script that calls it.

`criteria.js` is loaded for EVERY page, including the two that do not
draw a criteria table. That costs them a few dozen bytes and buys one
definition of the margin rendering instead of three -- and the margin's
sign is the one thing in that table which can be subtly wrong in only
one copy. `snapshot-renderer.js` is loaded for every page for the same
reason at a different stage: it publishes `RTBSnapshot`, which the page
that renders a retained role entry reads, and a page that never renders
one carries a few hundred bytes of unused labels rather than a SECOND
diverging definition of the role/stage vocabulary the moment another page
needs it.
"""
_PAGE_STYLE = "page.css"
_PAGE_SCRIPT = "page.js"


class AssetsUnavailableError(RuntimeError):
    """The presentation assets could not be located or read."""


@dataclass(frozen=True, slots=True)
class PageAssets:
    """One page's inlined CSS and JavaScript, already concatenated in
    load order.

    Order is load-bearing in both: `tokens.css` must precede `base.css`
    (the latter reads the former's custom properties), and `format.js`
    must precede `charts.js`, `criteria.js`, `snapshot-renderer.js` and
    `page.js` (all of them read the `RTBFormat` global it publishes, the
    last one at draw time). Concatenating here rather than at each call
    site keeps that ordering in one place.
    """

    css: str
    js: str


def asset_search_paths() -> tuple[Path, ...]:
    """Every directory `load_page_assets()` will look in, most preferred
    first. Exposed so a failure message and a test can name the same
    list rather than each maintaining its own copy.
    """
    module_path = Path(__file__).resolve()
    # <repo>/backend/src/rtb/reporting/assets.py -> <repo>
    repository_root = module_path.parents[4]
    return (
        repository_root / "frontend" / "report",
        module_path.parent / "_assets",
    )


def _read(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8")
    except OSError as error:
        raise AssetsUnavailableError(
            f"could not read presentation asset {path}: {error}"
        ) from error


def _resolve_root(page: str) -> Path:
    searched = asset_search_paths()
    for root in searched:
        if (root / _SHARED_DIRECTORY).is_dir() and (root / page).is_dir():
            return root
    raise AssetsUnavailableError(
        f"no presentation assets for page {page!r}: looked for a directory containing both "
        f"{_SHARED_DIRECTORY!r} and {page!r} in "
        + ", ".join(str(root) for root in searched)
        + " -- a page rendered without its stylesheet is still a valid HTML file and still "
        "contains every number, which is exactly why this refuses rather than degrading"
    )


@cache
def load_page_assets(page: str) -> PageAssets:
    """The concatenated CSS and JS for `page` (`"backtest"`, `"grid"`,
    `"index"`).

    Cached, because a driver run generates several reports in one process
    and the assets do not change between them. An edit to a stylesheet
    mid-process is NOT picked up, which is correct for a batch run and is
    why the regeneration workflow is "re-run the generator", not "hot
    reload".
    """
    root = _resolve_root(page)
    shared = root / _SHARED_DIRECTORY
    page_root = root / page

    css_parts = [_read(shared / name) for name in _SHARED_STYLES]
    page_style = page_root / _PAGE_STYLE
    if page_style.is_file():
        # Optional by design: the three pages that exist are fully served
        # by the shared primitives. The hook is here so a page that
        # genuinely needs its own rules -- the optimization, robustness
        # and live-comparison pages that are planned -- can add them
        # without pushing single-page rules into the shared base.
        css_parts.append(_read(page_style))

    js_parts = [_read(shared / name) for name in _SHARED_SCRIPTS]
    page_script = page_root / _PAGE_SCRIPT
    if not page_script.is_file():
        raise AssetsUnavailableError(
            f"page {page!r} has no {_PAGE_SCRIPT} at {page_script} -- the shared kit draws "
            "nothing on its own, so the document would render as an empty skeleton"
        )
    if page in ("grid", "sensitivity"):
        css_parts.append(_read(shared / "profile-evidence.css"))
        js_parts.append(_read(shared / "profile-evidence.js"))
    js_parts.append(_read(page_script))

    return PageAssets(css="\n".join(css_parts), js="\n".join(js_parts))
