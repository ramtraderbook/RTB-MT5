"""Tests for `GET /reports` and the report/index file routes.

The riskiest thing in that module is not the listing — it is that it
serves FILES FROM DISK by path segments taken from a URL. So the bulk of
this file is traversal: an unchecked pair of segments would serve any
file the server process can read, and "it looks fine" is not evidence.

The second concern is DRIFT. `rtb.api` may not import `rtb.reporting`
(`CLAUDE.md`, package map), so the API walks the report directory with
its own code. The filename contract they share is pinned here against
what the writer actually produces, because the first version of this
split disagreed with itself immediately: one side read the stage of
`smoke-20260803-133000` as `smoke` and the other as `smoke-20260803`.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from rtb.api.app import create_app
from rtb.api.deps import ApiSettings
from rtb.api.routes.reports import _is_safe_segment, _servable_path
from rtb.reports_root import parse_report_stem


def _client(reports_root: Path) -> TestClient:
    settings = ApiSettings(
        db_path="unused.db",
        registry_path="unused.yaml",
        reports_root=reports_root,
    )
    return TestClient(create_app(settings), base_url="http://127.0.0.1")


def _write_report(root: Path, slug: str, name: str, body: str = "<p>report</p>") -> Path:
    directory = root / slug
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / name
    path.write_text(body, encoding="utf-8")
    return path


class TestListing:
    def test_a_missing_root_is_an_empty_list_not_an_error(self, tmp_path: Path) -> None:
        # The normal state of an install where no backtest has run yet.
        # A 500 here would make a fresh checkout look broken.
        response = _client(tmp_path / "never-created").get("/reports")
        assert response.status_code == 200
        assert response.json() == []

    def test_nothing_creates_the_directory(self, tmp_path: Path) -> None:
        # Only the writer may create it. A reader that did would leave an
        # empty tree next to the operator's data.
        root = tmp_path / "never-created"
        _client(root).get("/reports")
        assert not root.exists()

    def test_every_report_is_listed_with_a_servable_url(self, tmp_path: Path) -> None:
        _write_report(tmp_path, "cand-a", "in-sample-20260803-120000.html")
        _write_report(tmp_path, "cand-b", "smoke-20260803-133000.html")
        client = _client(tmp_path)

        rows = client.get("/reports").json()
        assert {row["slug"] for row in rows} == {"cand-a", "cand-b"}
        for row in rows:
            assert client.get(row["url"]).status_code == 200

    def test_the_stage_and_stamp_match_the_writers_own_filename_contract(
        self, tmp_path: Path
    ) -> None:
        # Pinned against the shared parser rather than against a literal,
        # so a change to the naming scheme fails in ONE place instead of
        # leaving the API quietly reporting a different stage than the
        # writer meant.
        _write_report(tmp_path, "cand-a", "out-of-sample-20260803-133000.html")
        row = _client(tmp_path).get("/reports").json()[0]
        stage, generated_at = parse_report_stem("out-of-sample-20260803-133000")
        assert (row["stage"], row["generated_at"]) == (stage, generated_at)
        assert row["stage"] == "out-of-sample"

    def test_a_file_not_carrying_the_stamp_is_still_listed_and_servable(
        self, tmp_path: Path
    ) -> None:
        # Copied in by hand, or renamed. Unknown is reported as unknown;
        # the file is neither hidden nor guessed at.
        _write_report(tmp_path, "cand-a", "hand-copied.html")
        row = _client(tmp_path).get("/reports").json()[0]
        assert row["stage"] is None
        assert row["generated_at"] is None
        assert _client(tmp_path).get(row["url"]).status_code == 200

    def test_index_html_is_not_listed_as_a_report(self, tmp_path: Path) -> None:
        # It sits at the root rather than one directory down, so the
        # shape excludes it -- asserted because the exclusion is
        # structural rather than a filter anyone could forget to apply.
        tmp_path.mkdir(parents=True, exist_ok=True)
        (tmp_path / "index.html").write_text("<p>index</p>", encoding="utf-8")
        _write_report(tmp_path, "cand-a", "in-sample-20260803-120000.html")
        rows = _client(tmp_path).get("/reports").json()
        assert [row["name"] for row in rows] == ["in-sample-20260803-120000.html"]


class TestTheGatesThemselves:
    """The gates, exercised DIRECTLY.

    This class exists because the HTTP probes below prove less than they
    look like they do: `httpx` normalises literal `..` segments
    client-side and Starlette unquotes before routing, so several probes
    never reach a handler at all and would pass against a route with
    every guard deleted. Two blind judges found that independently.

    A gate is a function. Testing it as one is the only way to know it
    holds; the HTTP probes stay as integration evidence that the gates
    are actually WIRED.
    """

    # Built with `chr()` rather than escapes so the separator, newline and
    # NUL cases are unmistakable in the source and survive whatever writes
    # this file next.
    BACKSLASH = chr(92)
    NEWLINE = chr(10)
    NUL = chr(0)

    @pytest.mark.parametrize(
        "segment",
        [
            "..",
            ".",
            "a/b",
            "a" + BACKSLASH + "b",
            "a" + NEWLINE + "b",
            # `$` matches BEFORE a final newline, so an anchored `match`
            # admitted this one; `fullmatch` does not.
            "trailing" + NEWLINE,
            "a b",
            "a:b",  # NTFS alternate data stream
            "a" + NUL + "b",
            "café",  # non-ASCII, incl. anything normalising to a separator
            "",
        ],
    )
    def test_gate_one_rejects_every_unsafe_segment(self, segment: str) -> None:
        assert _is_safe_segment(segment) is False

    @pytest.mark.parametrize(
        "segment",
        ["cand-001", "in-sample-20260803-120000.html", "a_b.c-1", "ABC123"],
    )
    def test_gate_one_admits_what_the_writer_mints(self, segment: str) -> None:
        assert _is_safe_segment(segment) is True

    def test_gate_three_refuses_a_path_outside_the_root(self, tmp_path: Path) -> None:
        root = tmp_path / "reports"
        root.mkdir()
        outside = tmp_path / "secret.html"
        outside.write_text("no", encoding="utf-8")
        assert _servable_path(root / ".." / "secret.html", root) is None

    def test_gate_three_refuses_a_symlink_pointing_out(self, tmp_path: Path) -> None:
        root = tmp_path / "reports"
        (root / "cand").mkdir(parents=True)
        outside = tmp_path / "secret.html"
        outside.write_text("no", encoding="utf-8")
        link = root / "cand" / "escape.html"
        try:
            os.symlink(outside, link)
        except (OSError, NotImplementedError):
            pytest.skip("this host does not permit creating symlinks")
        assert _servable_path(link, root) is None

    def test_gate_three_refuses_a_directory(self, tmp_path: Path) -> None:
        root = tmp_path / "reports"
        (root / "cand").mkdir(parents=True)
        assert _servable_path(root / "cand", root) is None

    def test_gate_three_returns_the_resolved_path_it_validated(self, tmp_path: Path) -> None:
        # Returning the RESOLVED path is what closes the window between
        # validation and the open: a boolean would force the caller to
        # hand `FileResponse` the unresolved name, which is a different
        # file the moment a link in the tree is repointed.
        root = tmp_path / "reports"
        (root / "cand").mkdir(parents=True)
        report = root / "cand" / "in-sample-20260803-120000.html"
        report.write_text("<p>ok</p>", encoding="utf-8")
        resolved = _servable_path(report, root)
        assert resolved is not None
        assert resolved.is_file()
        assert resolved.is_relative_to(root)


class TestFilenameContract:
    @pytest.mark.parametrize(
        ("stem", "expected"),
        [
            ("in-sample-20260803-120000", ("in-sample", "2026-08-03 12:00:00")),
            # The collision suffix the writer mints for a second emission
            # inside one wall-clock second. An earlier parser returned
            # unknown for exactly the retry cases the suffix exists for.
            ("in-sample-20260803-120000-2", ("in-sample", "2026-08-03 12:00:00")),
            ("out-of-sample-20250102-090000-11", ("out-of-sample", "2025-01-02 09:00:00")),
            ("smoke-20260803-133000", ("smoke", "2026-08-03 13:30:00")),
            # A stage that genuinely ends in a digit must not be mistaken
            # for a suffix.
            ("stage2-20260803-120000", ("stage2", "2026-08-03 12:00:00")),
            ("hand-copied", (None, None)),
            ("20260803-120000", (None, None)),
        ],
    )
    def test_every_name_the_writer_can_mint_parses(
        self, stem: str, expected: tuple[str | None, str | None]
    ) -> None:
        assert parse_report_stem(stem) == expected

    def test_a_collision_suffixed_report_is_listed_with_its_real_stage(
        self, tmp_path: Path
    ) -> None:
        _write_report(tmp_path, "cand-a", "in-sample-20260803-120000-2.html")
        row = _client(tmp_path).get("/reports").json()[0]
        assert row["stage"] == "in-sample"
        assert row["generated_at"] == "2026-08-03 12:00:00"

    def test_durable_evidence_pages_keep_the_shared_timestamp_contract(
        self, tmp_path: Path
    ) -> None:
        _write_report(tmp_path, "cand-a", "true-walk-forward-20260822-120000.html")
        _write_report(tmp_path, "cand-a", "sensitivity-20260822-120001.html")

        rows = {row["name"]: row for row in _client(tmp_path).get("/reports").json()}

        assert rows["true-walk-forward-20260822-120000.html"]["stage"] == "true-walk-forward"
        assert rows["sensitivity-20260822-120001.html"]["stage"] == "sensitivity"
        assert (
            rows["true-walk-forward-20260822-120000.html"]["generated_at"]
            == "2026-08-22 12:00:00"
        )


class TestListingAgreesWithServing:
    def test_an_uppercase_extension_is_both_listed_and_servable(
        self, tmp_path: Path
    ) -> None:
        # `Path.glob` is case-insensitive on Windows, so a hand-copied
        # `FOO.HTML` was listed and then 404ed when clicked -- a dead link
        # in an index whose entire job is to be clickable.
        _write_report(tmp_path, "cand-a", "FOO.HTML")
        client = _client(tmp_path)
        rows = client.get("/reports").json()
        assert [row["name"] for row in rows] == ["FOO.HTML"]
        assert client.get(rows[0]["url"]).status_code == 200

    def test_every_listed_report_is_servable(self, tmp_path: Path) -> None:
        for name in ("in-sample-20260803-120000.html",
                     "in-sample-20260803-120000-2.html",
                     "hand-copied.html"):
            _write_report(tmp_path, "cand-a", name)
        client = _client(tmp_path)
        rows = client.get("/reports").json()
        assert len(rows) == 3
        for row in rows:
            assert client.get(row["url"]).status_code == 200, row["url"]

    def test_a_dot_slug_is_refused_by_the_gate_not_by_the_http_client(self) -> None:
        """`.` as a slug is rejected at gate 1, and only gate 1 can be
        asked.

        Asserted against the gate rather than over HTTP on purpose: an
        earlier version of this test issued `GET /reports/./index.html`
        and expected a 404, but `httpx` normalises a `.` segment away
        client-side, so the request that reaches the app is plain
        `/reports/index.html` -- which legitimately serves the index, and
        the test failed while the code was correct. The HTTP layer cannot
        express this probe, so the function is where it belongs.
        """
        assert _is_safe_segment(".") is False


class TestServingOneReport:
    def test_a_report_is_served_as_html(self, tmp_path: Path) -> None:
        _write_report(tmp_path, "cand-a", "in-sample-20260803-120000.html", "<p>hola</p>")
        response = _client(tmp_path).get("/reports/cand-a/in-sample-20260803-120000.html")
        assert response.status_code == 200
        assert response.headers["content-type"].startswith("text/html")
        assert "hola" in response.text

    def test_a_missing_report_is_404(self, tmp_path: Path) -> None:
        assert _client(tmp_path).get("/reports/cand-a/nope.html").status_code == 404


class TestPathTraversal:
    """Every one of these must be a 404, and for the same reason.

    The responses are deliberately indistinguishable from an ordinary
    miss: a 403 for "outside the root" would confirm to a prober that
    the traversal reached a real boundary.
    """

    @pytest.fixture
    def root(self, tmp_path: Path) -> Path:
        reports = tmp_path / "reports"
        _write_report(reports, "cand-a", "in-sample-20260803-120000.html")
        (tmp_path / "secret.txt").write_text("do not serve me", encoding="utf-8")
        (tmp_path / "secret.html").write_text("do not serve me either", encoding="utf-8")
        return reports

    @pytest.mark.parametrize(
        "probe",
        [
            "/reports/../secret.html",
            "/reports/cand-a/../../secret.html",
            "/reports/..%2fsecret.html",
            "/reports/cand-a/..%2f..%2fsecret.html",
            "/reports/cand-a/%2e%2e%2f%2e%2e%2fsecret.html",
            "/reports/cand-a%2f..%2f..%2fsecret.html",
            "/reports/.../secret.html",
            "/reports/cand-a/in-sample-20260803-120000.html/../../secret.html",
        ],
    )
    def test_no_traversal_reaches_outside_the_root(self, root: Path, probe: str) -> None:
        assert _client(root).get(probe).status_code == 404

    def test_a_non_html_file_inside_the_root_is_not_servable(self, root: Path) -> None:
        # Gate 2: even a file sitting legitimately in the tree is refused
        # unless it is a report. The reports directory is not a fileshare.
        (root / "cand-a" / "notes.txt").write_text("private", encoding="utf-8")
        assert _client(root).get("/reports/cand-a/notes.txt").status_code == 404

    def test_a_symlink_pointing_out_of_the_root_is_refused(self, root: Path) -> None:
        # Gate 3, and the ONLY gate that can catch this: the offending
        # characters are in the filesystem, not in the request, so the
        # segment pattern sees a perfectly ordinary name.
        target = root.parent / "secret.html"
        link = root / "cand-a" / "escape.html"
        try:
            os.symlink(target, link)
        except (OSError, NotImplementedError):
            pytest.skip("this host does not permit creating symlinks")
        assert link.exists()  # the link itself resolves; the route must still refuse
        assert _client(root).get("/reports/cand-a/escape.html").status_code == 404


class TestIndexRoute:
    def test_the_generated_index_is_served(self, tmp_path: Path) -> None:
        tmp_path.mkdir(parents=True, exist_ok=True)
        (tmp_path / "index.html").write_text("<p>index</p>", encoding="utf-8")
        response = _client(tmp_path).get("/reports/index.html")
        assert response.status_code == 200
        assert "index" in response.text

    def test_a_missing_index_explains_itself(self, tmp_path: Path) -> None:
        # Distinct from a traversal 404: this one is an operator who has
        # not run anything yet, and the message says so.
        response = _client(tmp_path).get("/reports/index.html")
        assert response.status_code == 404
        assert "backtest" in response.json()["detail"]

    def test_nothing_else_is_servable_at_the_index_depth(self, tmp_path: Path) -> None:
        tmp_path.mkdir(parents=True, exist_ok=True)
        (tmp_path / "other.html").write_text("<p>other</p>", encoding="utf-8")
        assert _client(tmp_path).get("/reports/other.html").status_code == 404


class TestTheDefaultPort:
    """8000 is not available to this project, and that must stay pinned.

    Port 8000 belongs permanently to a DIFFERENT repository on this
    operator's machine. Defaulting there did two things, and the second
    was the worse one: `python -m rtb.api` collided with a running
    program that is not this one, and every report link this project
    printed pointed at that other API, where it 404s. A wrong link reads
    as a defect in the report rather than as a server on the wrong port.

    Pinned rather than left to a comment because the API root, the singular
    report-base authority, and the Vite dev-proxy must agree. The proxy is
    the ONLY way this repository's own React shell reaches the backend.
    """

    def test_the_api_does_not_default_to_port_8000(self) -> None:
        from rtb.api.__main__ import DEFAULT_PORT, _parse_args

        assert DEFAULT_PORT != 8000
        assert _parse_args(["--db", "x", "--registry", "y"]).port == DEFAULT_PORT

    def test_every_report_url_default_tracks_the_api_port(self) -> None:
        # A base URL pointing at a port the API does not listen on is a
        # link that 404s against whatever else is there -- the exact
        # failure this default exists to avoid.
        from rtb.api.__main__ import DEFAULT_PORT
        from rtb.reports_root import DEFAULT_REPORT_BASE_URL

        assert DEFAULT_REPORT_BASE_URL.endswith(f":{DEFAULT_PORT}")

    def test_the_vite_dev_proxy_tracks_the_api_port(self) -> None:
        # The shell reaches the backend through this proxy and through
        # nothing else, so a port moved here and not there sends every
        # request to whatever happens to be listening instead.
        from rtb.api.__main__ import DEFAULT_PORT

        config = (
            Path(__file__).resolve().parents[2] / "frontend" / "vite.config.ts"
        ).read_text(encoding="utf-8")
        assert f"127.0.0.1:{DEFAULT_PORT}" in config


class TestTheListingNeverAdvertisesAnUnservableLink:
    """`slug` and the route agreed to disagree, and an operator got a 404.

    `RunIdentity.slug` sanitised with `str.isalnum()`, which is
    UNICODE-AWARE: it rewrote punctuation to `-` and passed every Unicode
    LETTER straight through. The serve route gates on an ASCII allow-list.
    So `20260804-eurusd-d1-señal-001` produced a directory that
    `GET /reports` listed with a clickable URL, and `GET /reports/<slug>/
    <name>` then refused -- the exact shape `docs/archive/roadmap-history.md` carried as a
    standing follow-up.

    Both sides now read ONE predicate from `rtb.reports_root`, so this
    pins the agreement rather than either half.
    """

    ACCENTED = "20260804-eurusd-d1-señal-001"

    def test_the_writer_can_no_longer_mint_an_unservable_directory(self) -> None:
        from rtb.reporting.models import RunIdentity
        from rtb.reports_root import is_servable_segment

        slug = RunIdentity(candidate_id=self.ACCENTED).slug
        assert is_servable_segment(slug), (
            f"{slug!r} would be listed and then refused, which is the defect"
        )

    def test_an_ascii_identifier_is_untouched(self) -> None:
        """THE NARROWING MUST COST NOTHING for what this project mints.
        `rtb.identifiers` already requires ASCII at all three creation
        surfaces, so every existing directory has to survive byte-for-byte
        -- otherwise the fix renames reports already on disk."""
        from rtb.reporting.models import RunIdentity

        for identifier in (
            "20260805-xauusd-h4-macd-rsi-c001",
            "20260804-eurusd-d1-rsi2-connors-001",
            "rsi2-connors-d1-c001",
        ):
            assert RunIdentity(candidate_id=identifier).slug == identifier

    def test_every_side_reads_the_same_predicate(self) -> None:
        """AN IDENTITY CHECK ON THE FUNCTION, not on its answers.

        A first version asserted
        `route._is_safe_segment("x") is is_servable_segment("x")`, which
        compares two `bool`s -- `True is True` holds for two independently
        duplicated regexes, so it could not detect the re-duplication it
        exists to prevent. And that failure mode was live: the report
        FILENAME's stage segment kept its own Unicode-aware copy long
        after the directory half was unified.

        So this walks the call graph instead: every sanitiser must reach
        the leaf's function object.
        """
        import ast
        import inspect
        import textwrap

        from rtb.api.routes import reports as route
        from rtb.reporting import models, sink
        from rtb.reports_root import is_servable_segment

        def code_of(function) -> str:
            """The function's CODE, with its docstring removed.

            A plain `inspect.getsource` check cannot tell code from prose,
            and these functions all EXPLAIN the old `isalnum` rule in
            their docstrings -- so the first version of the negative
            assertion below failed on the very comment that records why
            the rule changed.
            """
            tree = ast.parse(textwrap.dedent(inspect.getsource(function)))
            body = tree.body[0].body  # type: ignore[attr-defined]
            if body and isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant):
                body = body[1:]
            return chr(10).join(ast.unparse(node) for node in body)

        assert "is_servable_segment" in code_of(route._is_safe_segment)
        assert "is_servable_segment" in code_of(models.is_servable_character)
        assert "is_servable_character" in code_of(models.RunIdentity.slug.fget)
        assert "is_servable_character" in code_of(sink.ReportWriter._target)
        # THE OLD RULE IS GONE FROM EVERY SANITISER, not merely shadowed.
        assert "isalnum" not in code_of(models.RunIdentity.slug.fget)
        assert "isalnum" not in code_of(sink.ReportWriter._target)

        # And the behaviour the identity is FOR.
        assert route._is_safe_segment("..") is False
        assert route._is_safe_segment(".") is False
        assert route._is_safe_segment("señal") is False
        assert is_servable_segment("20260805-xauusd-h4-macd-rsi-c001") is True

    def test_the_report_FILENAME_is_servable_too(self, tmp_path: Path) -> None:
        """THE HALF THAT SURVIVED THE FIRST FIX. `get_report` gates BOTH
        the slug and the NAME with the ASCII predicate, while
        `_listable` filters on the `.html` suffix alone -- so an accented
        `--stage` minted a file the listing advertised and the route
        refused. Same defect, other half."""
        from rtb.reporting.models import is_servable_character
        from rtb.reports_root import is_servable_segment

        stage = "".join(c if is_servable_character(c) else "-" for c in "señal")
        assert is_servable_segment(f"{stage}-20260805-120000.html")


def test_final_results_report_import_does_not_load_reporting_or_tester() -> None:
    result = subprocess.run(
        [
            sys.executable,
            "-c",
            (
                "import sys; import rtb.api.final_results_report; "
                "assert not any(name == 'rtb.reporting' or name.startswith('rtb.reporting.') "
                "or name == 'rtb.tester' or name.startswith('rtb.tester.') "
                "for name in sys.modules)"
            ),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr


def test_api_projections_import_does_not_load_tester() -> None:
    result = subprocess.run(
        [
            sys.executable,
            "-c",
            (
                "import sys; import rtb.api.projections; "
                "assert not any(name == 'rtb.tester' or name.startswith('rtb.tester.') "
                "for name in sys.modules)"
            ),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr


# --------------------------------------------------------------------------
# T4.2: the Monte Carlo distribution reaches the catalogue in place
# --------------------------------------------------------------------------


def _monte_carlo_view(*, hostile: str = "plain", recorded: bool = True):
    import dataclasses

    from rtb.reporting.models import RunIdentity
    from rtb.reporting.robustness import monte_carlo_view
    from rtb.robustness.config import MonteCarloConfig
    from rtb.robustness.engine import run_monte_carlo
    from rtb.robustness.input import PnLSeries

    series = PnLSeries(net_pnl=tuple([-40.0, 25.0, 30.0, -10.0, 55.0] * 8),
                       starting_balance=1000.0)
    config = MonteCarloConfig(n_simulations=100, seed=3, min_trades=3, risk_policy={
        "version": 1, "max_drawdown_pct": 35.0, "drawdown_percentile": 90,
        "min_profit_p10_pct": -30.0, "ruin_enabled": False,
        "ruin_critical_loss_pct": None, "ruin_max_frequency_pct": None,
    })
    result = run_monte_carlo(series, config)
    if not recorded:
        result = dataclasses.replace(result, distribution=None)
    identity = RunIdentity(symbol="EURUSD", period="H1", candidate_id=f"cand-{hostile}-c001")
    return monte_carlo_view(result, config, identity, real_max_drawdown=50.0)


def _embedded_rows(root: Path) -> list[dict]:
    import json
    import re

    text = (root / "index.html").read_text(encoding="utf-8")
    match = re.search(r'<script id="report-data" type="application/json">(.*?)</script>',
                      text, re.S)
    assert match is not None
    return json.loads(match.group(1))["reports"]


class TestMonteCarloDistributionInTheCatalogue:
    def test_the_sidecar_reaches_the_snapshot_and_the_live_listing_identically(
        self, tmp_path: Path
    ) -> None:
        from rtb.reporting.sink import ReportWriter
        from rtb.reports_root import monte_carlo_path_for

        writer = ReportWriter(root=tmp_path)
        outcome = writer.emit_monte_carlo(_monte_carlo_view())
        assert monte_carlo_path_for(outcome.page_path).is_file()
        _write_report(tmp_path, "cand-plain-c001", "smoke-20260803-133000.html")
        live = {row["name"]: row for row in _client(tmp_path).get("/reports").json()}
        snapshot = {row["name"]: row for row in _embedded_rows(tmp_path)}
        page = outcome.page_path.name
        assert live[page]["monte_carlo"]["status"] == "recorded"
        assert live[page]["monte_carlo"] == snapshot[page]["monte_carlo"]
        recorded = live[page]["monte_carlo"]
        assert recorded["risk_policy"]["max_drawdown_pct"] == 35.0
        assert recorded["currency"] is None  # nothing evidences one: never a default
        assert [m["name"] for m in recorded["distribution"]["metrics"]][0] == "net_profit"

    def test_an_ordinary_report_keeps_its_exact_old_shape(self, tmp_path: Path) -> None:
        from rtb.reporting.sink import ReportWriter

        ReportWriter(root=tmp_path).emit_monte_carlo(_monte_carlo_view())
        _write_report(tmp_path, "cand-plain-c001", "smoke-20260803-133000.html")
        live = {row["name"]: row for row in _client(tmp_path).get("/reports").json()}
        assert "monte_carlo" not in live["smoke-20260803-133000.html"]

    def test_an_older_result_writes_no_sidecar_and_lists_without_the_key(
        self, tmp_path: Path
    ) -> None:
        from rtb.reporting.sink import ReportWriter
        from rtb.reports_root import monte_carlo_path_for

        outcome = ReportWriter(root=tmp_path).emit_monte_carlo(
            _monte_carlo_view(recorded=False))
        assert not monte_carlo_path_for(outcome.page_path).exists()
        (row,) = _client(tmp_path).get("/reports").json()
        assert "monte_carlo" not in row
        assert "monte_carlo" not in _embedded_rows(tmp_path)[0]

    @pytest.mark.parametrize("content", [
        "{not json", '{"version": 1}', b"\xff\xfe".decode("latin-1"),
    ], ids=("not-json", "incomplete", "bad-bytes"))
    def test_a_corrupted_sidecar_is_named_malformed_not_partly_shown(
        self, tmp_path: Path, content: str
    ) -> None:
        from rtb.reporting.sink import ReportWriter
        from rtb.reports_root import monte_carlo_path_for

        outcome = ReportWriter(root=tmp_path).emit_monte_carlo(_monte_carlo_view())
        sidecar = monte_carlo_path_for(outcome.page_path)
        if content.startswith("\xff"):
            sidecar.write_bytes(b"\xff\xfe{")
        else:
            sidecar.write_text(content, encoding="utf-8")
        (row,) = _client(tmp_path).get("/reports").json()
        assert row["monte_carlo"] == {"status": "malformed"}

    def test_listing_never_runs_a_simulation(self, tmp_path: Path, monkeypatch) -> None:
        from rtb.reporting.sink import ReportWriter
        from rtb.robustness import engine

        ReportWriter(root=tmp_path).emit_monte_carlo(_monte_carlo_view())

        def refuse(*_args, **_kwargs):
            raise AssertionError("a GET must never simulate")

        monkeypatch.setattr(engine, "_simulate_matrix", refuse)
        assert _client(tmp_path).get("/reports").status_code == 200
