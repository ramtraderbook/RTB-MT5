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

## Two axes: the PAGE and the THEME

A page (`backtest`, `grid`, `index`) decides WHAT is on screen: which
sections exist, which numbers go in them, how a chart is drawn. A theme
(`classic`, and whatever else is installed) decides how it LOOKS:
colour, type, spacing, the visual weight of a panel.

They are separate directories because they change for unrelated reasons
and at unrelated times. Adding a section to the backtest report should
not touch a stylesheet; restyling every page should not touch a line of
rendering logic. It is also what makes two looks comparable: the same
run, the same numbers, the same DOM, rendered twice.

    shared/     format.js, charts.js  -- logic, theme-independent
    themes/<t>/ tokens.css, base.css  -- the look
                <page>.css            -- optional per-page rules
    <page>/     page.js               -- what the page renders

`load_page_assets(page, theme)` composes exactly that, in that order.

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

An unknown THEME fails the same way rather than falling back to the
default. A silent fallback would make "I rendered with the new theme"
and "the new theme does not exist" produce identical output, which is
precisely the comparison this structure exists to support.
"""

from __future__ import annotations

from dataclasses import dataclass
from functools import cache
from pathlib import Path

__all__ = [
    "DEFAULT_THEME",
    "AssetsUnavailableError",
    "PageAssets",
    "asset_search_paths",
    "available_themes",
    "load_page_assets",
]

DEFAULT_THEME = "classic"
"""The look every report uses unless a caller asks for another.

`classic` is the design the operator approved. It stays the default
through any redesign: a new theme proves itself by being chosen, not by
being installed.
"""

_SHARED_DIRECTORY = "shared"
_THEMES_DIRECTORY = "themes"
_THEME_STYLES: tuple[str, ...] = ("tokens.css", "base.css")
_SHARED_SCRIPTS: tuple[str, ...] = ("format.js", "charts.js")
_PAGE_SCRIPT = "page.js"


class AssetsUnavailableError(RuntimeError):
    """The presentation assets could not be located or read."""


@dataclass(frozen=True, slots=True)
class PageAssets:
    """One page's inlined CSS and JavaScript, already concatenated in
    load order.

    Order is load-bearing in both: `tokens.css` must precede `base.css`
    (the latter reads the former's custom properties), and `format.js`
    must precede `charts.js` and `page.js` (both read the `RTBFormat`
    global it publishes). Concatenating here rather than at each call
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


def available_themes() -> tuple[str, ...]:
    """Every theme installed, sorted.

    Used by the failure message and by the tests, so a typo in a
    `--report-theme` names what WAS available instead of only what was
    not.
    """
    for root in asset_search_paths():
        themes = root / _THEMES_DIRECTORY
        if themes.is_dir():
            return tuple(sorted(path.name for path in themes.iterdir() if path.is_dir()))
    return ()


def _read(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8")
    except OSError as error:
        raise AssetsUnavailableError(
            f"could not read presentation asset {path}: {error}"
        ) from error


def _resolve_root(page: str, theme: str) -> Path:
    searched = asset_search_paths()
    for root in searched:
        if (
            (root / _SHARED_DIRECTORY).is_dir()
            and (root / page).is_dir()
            and (root / _THEMES_DIRECTORY / theme).is_dir()
        ):
            return root
    installed = available_themes()
    raise AssetsUnavailableError(
        f"no presentation assets for page {page!r} in theme {theme!r}: looked for a "
        f"directory containing {_SHARED_DIRECTORY!r}, {page!r} and "
        f"{_THEMES_DIRECTORY}/{theme!r} in "
        + ", ".join(str(root) for root in searched)
        + (f" -- installed themes: {', '.join(installed)}" if installed else "")
        + ". A page rendered without its stylesheet is still a valid HTML file and still "
        "contains every number, which is exactly why this refuses rather than degrading."
    )


@cache
def load_page_assets(page: str, theme: str = DEFAULT_THEME) -> PageAssets:
    """The concatenated CSS and JS for `page` rendered in `theme`.

    Cached on `(page, theme)`, because a driver run generates several
    reports in one process and the assets do not change between them. An
    edit to a stylesheet mid-process is NOT picked up, which is correct
    for a batch run and is why the regeneration workflow is "re-run the
    generator", not "hot reload".
    """
    root = _resolve_root(page, theme)
    shared = root / _SHARED_DIRECTORY
    theme_root = root / _THEMES_DIRECTORY / theme
    page_root = root / page

    css_parts = [_read(theme_root / name) for name in _THEME_STYLES]
    page_style = theme_root / f"{page}.css"
    if page_style.is_file():
        # Optional, and it belongs to the THEME rather than to the page:
        # a rule that exists only to make one page look right is a
        # styling decision, and putting it beside the page's script would
        # make it survive a theme switch that was supposed to replace it.
        css_parts.append(_read(page_style))

    js_parts = [_read(shared / name) for name in _SHARED_SCRIPTS]
    page_script = page_root / _PAGE_SCRIPT
    if not page_script.is_file():
        raise AssetsUnavailableError(
            f"page {page!r} has no {_PAGE_SCRIPT} at {page_script} -- the shared kit draws "
            "nothing on its own, so the document would render as an empty skeleton"
        )
    js_parts.append(_read(page_script))

    return PageAssets(css="\n".join(css_parts), js="\n".join(js_parts))
