"""Serving the generated operator reports (change `reports-web`).

Read-only, like every other read route in this package: it lists a
directory and returns files. It writes nothing, creates nothing, and
deletes nothing -- `rtb.reporting.sink.ReportWriter` is the only thing
that puts a file here.

## Why this route does not import the package that produces its content

`CLAUDE.md` forbids `rtb.api` from loading `rtb.tester`, and
`rtb.reporting` reaches the tester through `rtb.tester.report`. So the
API cannot import the reporting package at all. Two consequences, both
deliberate:

- the reports ROOT comes from `rtb.reports_root`, a leaf that imports
  nothing from `rtb` and which both sides share, rather than from a
  duplicated path expression that would drift;
- the directory WALK is reimplemented here in a dozen lines rather than
  reused from `rtb.reporting.sink.scan_reports()`. That much duplication
  is the price of the import rule.

The FILENAME CONTRACT is not duplicated, and that distinction was earned:
when each side parsed `<stage>-<date>-<time>.html` with its own code they
immediately disagreed -- one read the stage of `smoke-20260803-133000` as
`smoke`, the other as `smoke-20260803`, and the operator saw the wrong
one. `rtb.reports_root.parse_report_stem()` is now the single reader, in
the same leaf both packages already share for the root path. The
`.metrics.json` sidecar follows the same rule and for the same reason:
`read_report_metrics()` lives in that leaf, so the numbers this route
lists and the numbers the generated index embeds are read by ONE
function rather than by two that agree until one is edited.

## Path traversal

The only genuinely dangerous thing in this module. `slug` and `name` are
URL path segments that name a directory and a file, so an unchecked pair
would serve any file on the host that the server process can read --
`../../../../etc/passwd`, a database, a private key.

Three gates, and NONE of them is sufficient alone -- an earlier version
of this paragraph claimed each one was, and then contradicted itself two
paragraphs later. They are complementary, each covering what the others
structurally cannot:

1. both segments must satisfy `is_servable_segment` -- ASCII word
   characters, dot and hyphen only, and never `.` or `..` themselves. This stops
   every separator, encoding trick and non-ASCII normalisation, and it
   is the ONLY gate that can: the others operate on a path that has
   already been assembled.
2. `name` must end in `.html` (case-insensitively). The reports
   directory is not a fileshare; a `.txt` sitting legitimately inside
   the tree is still not servable. Only this gate bounds WHAT is served
   as opposed to WHERE from.
3. the RESOLVED path must be inside the RESOLVED root. This is the only
   gate that can see a symlink or a Windows junction, because there the
   offending characters are in the filesystem rather than in the
   request, and gate 1 sees a perfectly ordinary name.

`os.path.realpath` on BOTH sides, and the RESOLVED path is what gets
served -- not the one that was checked. Handing `FileResponse` the
unresolved path leaves a window in which the file it opens is not the
file that was validated.
"""

from __future__ import annotations

import os
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import FileResponse, HTMLResponse, Response

from rtb.analytics.family_search_cost import read_family_search_cost_sidecar
from rtb.api.deps import get_settings
from rtb.api.final_results_report import FINAL_RESULTS_ASSETS, final_results_html, report_asset
from rtb.api.models import ReportResponse
from rtb.reports_root import (
    METRIC_FIELDS,
    classify_report,
    describe_slug,
    is_servable_segment,
    parse_report_stem,
    read_report_funnel_search_cost,
    read_report_metrics,
    read_report_monte_carlo,
    read_report_provenance,
    read_report_search_cost,
    split_stage,
)

router = APIRouter()

def _is_safe_segment(segment: str) -> bool:
    """What a path segment may contain -- now decided ONCE, in
    `rtb.reports_root.is_servable_segment`, which this module defers to.

    It used to be decided TWICE, and the two disagreed: this side was ASCII
    while `RunIdentity.slug` sanitised with `str.isalnum()`, which is
    Unicode-aware and therefore passed accented letters straight through. So
    an id like `20260804-eurusd-d1-senal-001` (with the tilde) produced a
    directory `GET /reports` listed with a clickable URL that this route then
    refused -- measured, not reasoned. The rule now lives in the leaf both
    `rtb.api` and `rtb.reporting` already share for the root path and the
    filename contract, for exactly the reason recorded there: when each
    parsed the same thing on its own they disagreed within a day.

    An ALLOW-list, never a deny-list. A deny-list for traversal has to
    enumerate `..`, both slash characters, URL-encodings of each, and
    whatever the next decoder normalises into them; an allow-list of word
    characters, dot and hyphen admits exactly the identifiers this project
    mints and nothing else.

    Matched with `fullmatch`, never `match`: `$` also matches BEFORE a final
    newline, so an anchored `match` admitted a segment ending in `\n` -- a
    character this allow-list plainly means to exclude.

    `.` is permitted because a filename needs its extension, so the bare
    segments `.` and `..` would otherwise slip through the class; both are
    rejected explicitly by `is_servable_segment()` rather than being left for
    gate 3 to catch. `.` in particular is not a traversal but it is not a
    candidate directory either, and letting it through made
    `/reports/./index.html` serve a file the route documents as living one
    directory down.
    """
    return is_servable_segment(segment)

_REPORT_SUFFIX = ".html"
_INDEX_NAME = "index.html"


def _resolved_root(settings: object) -> Path:
    return Path(os.path.realpath(str(settings.reports_root)))  # type: ignore[attr-defined]


@router.get("/reports", response_model=list[ReportResponse])
def list_reports(settings: object = Depends(get_settings)) -> list[ReportResponse]:
    """Every generated report, grouped by candidate, newest first.

    A MISSING ROOT IS AN EMPTY LIST, NOT AN ERROR. Before the first
    report is written the directory does not exist, and that is a
    legitimate state of a fresh install rather than a misconfiguration.
    Nothing here creates it -- only the writer does, so a `GET` can never
    leave an empty tree behind next to the operator's data.
    """
    root = _resolved_root(settings)
    if not root.is_dir():
        return []

    reports: list[ReportResponse] = []
    for directory in sorted(path for path in root.iterdir() if path.is_dir()):
        for report in _listable(directory):
            try:
                size = report.stat().st_size
            except OSError:
                # A file being written at this instant. Skipping one entry
                # beats failing the whole listing.
                continue
            stage, generated_at = parse_report_stem(report.stem)
            metrics = read_report_metrics(report) or {}
            # CLASSIFY FIRST, SPLIT SECOND, and the order is load-bearing.
            # `classify_report` must see the FULL recorded stage: it is
            # the RESERVED NAME that marks a gated run, so handing it the
            # split base would report `in-sample-ec50` as `pipeline` and
            # lend a gate's authority to a hand-driven tanteo. Measured
            # on this operator's tree: 12 exploratory reports would be
            # promoted that way.
            kind = classify_report(stage, read_report_provenance(report))
            base_stage, variant = split_stage(stage)
            title, phase = describe_slug(directory.name)
            reports.append(
                ReportResponse(
                    slug=directory.name,
                    name=report.name,
                    stage=stage,
                    stage_base=base_stage,
                    variant=variant,
                    title=title,
                    phase=phase,
                    generated_at=generated_at,
                    size_bytes=size,
                    url=f"/reports/{directory.name}/{report.name}",
                    # Expanded from `METRIC_FIELDS` rather than re-listed:
                    # one tuple defines what a sidecar carries, and both
                    # this route and the generated index build their rows
                    # from it. Re-listing the names made adding a metric a
                    # multi-file edit that failed SILENTLY -- a forgotten
                    # file just stopped carrying the value.
                    kind=kind,
                    search_cost=read_report_search_cost(report),
                    funnel_search_cost=read_report_funnel_search_cost(report),
                    family_search_cost=read_family_search_cost_sidecar(report),
                    monte_carlo=read_report_monte_carlo(report),
                    **{field: metrics.get(field) for field in METRIC_FIELDS},
                )
            )
    # Newest first WITHIN a candidate. Sorted on the PARSED stamp rather
    # than on the filename: a lexicographic sort puts the stage name
    # first, so a 09:00 `smoke-*` outranks a 10:00 `in-sample-*`, and a
    # `-2` collision file sorts older than the run it followed. Reports
    # whose name carries no stamp sort last, by name, rather than
    # colliding on a shared empty key.
    reports.sort(key=lambda row: (row.slug, row.generated_at or "", row.name), reverse=True)
    reports.sort(key=lambda row: row.slug)
    return reports


def _listable(directory: Path) -> list[Path]:
    """Every file in `directory` that `get_report` would actually serve.

    Filtered with the SAME case-insensitive suffix test the route
    applies, because `Path.glob` is case-insensitive on Windows: a
    hand-copied `FOO.HTML` was listed and then 404ed when clicked, which
    is a dead link in an index whose whole job is to be clickable.
    """
    return sorted(
        path
        for path in directory.iterdir()
        if path.is_file() and path.name.lower().endswith(_REPORT_SUFFIX)
    )


@router.get("/reports/final-results.html", include_in_schema=False)
def get_final_results_report() -> HTMLResponse:
    """The API-owned standalone catalogue, before the generic index route."""
    try:
        page = final_results_html()
    except (OSError, ValueError):
        raise HTTPException(
            status_code=404, detail="final results report assets unavailable"
        ) from None
    return HTMLResponse(
        page,
        headers={
            "Content-Security-Policy": (
                "default-src 'self'; script-src 'self'; style-src 'self'; "
                "connect-src 'self'; img-src 'self' data:; "
                "object-src 'none'; base-uri 'none'; frame-ancestors 'none'"
            ),
            "X-Content-Type-Options": "nosniff",
            "Referrer-Policy": "same-origin",
        },
    )


@router.get("/reports/final-results/{asset}", include_in_schema=False)
def get_final_results_asset(asset: str) -> Response:
    if asset not in FINAL_RESULTS_ASSETS:
        raise HTTPException(status_code=404, detail="not found")
    try:
        content = report_asset(asset)
    except (OSError, ValueError):
        raise HTTPException(status_code=404, detail="not found") from None
    media_type = "text/css" if asset.endswith(".css") else "text/javascript"
    return Response(
        content,
        media_type=media_type,
        headers={"X-Content-Type-Options": "nosniff", "Cache-Control": "no-store"},
    )


@router.get("/reports/{name}", include_in_schema=False)
def get_index(name: str, settings: object = Depends(get_settings)) -> Response:
    """The generated index page.

    Only `index.html` is servable at this depth: a report always lives
    one directory down, so anything else asked for here is either a typo
    or a probe.
    """
    if name != _INDEX_NAME:
        raise HTTPException(status_code=404, detail="not found")
    root = _resolved_root(settings)
    resolved = _servable_path(root / _INDEX_NAME, root)
    if resolved is None:
        raise HTTPException(
            status_code=404,
            detail=(
                "no report index has been generated yet -- run a backtest with "
                "reporting enabled"
            ),
        )
    return FileResponse(resolved, media_type="text/html")


@router.get("/reports/{slug}/{name}", include_in_schema=False)
def get_report(slug: str, name: str, settings: object = Depends(get_settings)) -> Response:
    """One generated report, as HTML.

    404 for everything that is not a servable report -- an unsafe
    segment, a non-`.html` name, a path that resolves outside the root,
    and a file that simply is not there all answer identically. The
    responses are deliberately indistinguishable: a 403 for "outside the
    root" would confirm to a prober that the traversal reached a real
    boundary, which a 404 does not.
    """
    root = _resolved_root(settings)
    if not _is_safe_segment(slug) or not _is_safe_segment(name):
        raise HTTPException(status_code=404, detail="not found")
    if not name.lower().endswith(_REPORT_SUFFIX):
        raise HTTPException(status_code=404, detail="not found")

    resolved = _servable_path(root / slug / name, root)
    if resolved is None:
        raise HTTPException(status_code=404, detail="not found")
    # The RESOLVED path, never the one that was merely checked. Handing
    # over the unresolved path leaves a window between validation and the
    # open in which the name could be repointed at a file outside the
    # root -- `FileResponse` opens it when the response streams, after
    # this handler has already returned.
    return FileResponse(resolved, media_type="text/html")


def _servable_path(candidate: Path, root: Path) -> Path | None:
    """The final gate: the RESOLVED path, when it is a real file inside
    the real root. `None` otherwise.

    Returns the resolved path rather than a boolean so the caller serves
    exactly what was validated. A boolean forces the caller to re-use the
    unresolved path, which is a different file the moment a symlink in
    the tree is repointed.

    `os.path.realpath` on BOTH sides, so a symlink or a Windows junction
    anywhere along the path is compared after resolution. Comparing the
    unresolved paths would pass a link that sits inside the root and
    points anywhere on the host -- the one traversal the segment pattern
    cannot see, because the offending characters are in the filesystem
    rather than in the request.
    """
    try:
        resolved = Path(os.path.realpath(str(candidate)))
    except OSError:
        return None
    if not resolved.is_relative_to(root):
        return None
    return resolved if resolved.is_file() else None


__all__ = ["router"]
