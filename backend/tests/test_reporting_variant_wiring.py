"""The stage/variant split, from the filename to the two payloads.

WHAT THIS FEATURE IS, after review trimmed it: a RETROACTIVE READ. The
split is derived from names already on disk, so 129 existing reports gain
a readable stage and a variant column with nothing re-run and nothing
re-emitted. A declarative write half (`RunIdentity.variant`, composed
into the filename by the writer) was built and then removed: no
composition root set it, so it was a field nothing produced, and its
guard was unreachable from every existing caller. Folding a variation
into `--stage` still works and the reader still splits it.
"""

from __future__ import annotations

import json

from fastapi.testclient import TestClient

from rtb.api.app import create_app
from rtb.api.deps import ApiSettings
from rtb.api.models import ReportResponse
from rtb.reporting.index_page import ReportEntry, _row
from rtb.reports_root import PHASE_CANDIDATE, PROVENANCE_EXPLORATORY


def _client(reports_root) -> TestClient:
    """The same construction `test_api_reports.py` uses -- a second way of
    standing the app up would be a second contract."""
    settings = ApiSettings(
        db_path="unused.db", registry_path="unused.yaml", reports_root=reports_root
    )
    return TestClient(create_app(settings), base_url="http://127.0.0.1")


class TestBothSurfacesCarryTheSameKeys:
    """One renderer draws the embedded snapshot and then redraws from the
    live listing. Two shapes there mean a table that changes columns the
    instant the fetch lands."""

    def test_the_row_and_the_response_agree_field_for_field(self) -> None:
        row = _row(
            ReportEntry(
                slug="s", name="n", stage="in-sample", generated_at=None,
                size_bytes=1, url="u",
            )
        )
        # Fields the response omits when empty (`exclude_if`) are omitted by
        # the row under the same condition; derived from the model.
        omitted_when_empty = {
            name
            for name, field in ReportResponse.model_fields.items()
            if field.exclude_if is not None
        }
        assert set(row) == set(ReportResponse.model_fields) - omitted_when_empty

    def test_the_row_splits_the_stage_without_redefining_it(self) -> None:
        row = _row(
            ReportEntry(
                slug="20260805-eurusd-h4-turtle-donchian-c001",
                name="in-sample-ec50-20260805-120000.html",
                stage="in-sample-ec50",
                generated_at="2026-08-05 12:00:00",
                size_bytes=1,
                url="x",
            )
        )
        # `stage` KEEPS ITS MEANING -- the full recorded name. A first
        # version made it the base, which silently redefined a field the
        # API has always answered with and degraded every index.html
        # already on disk (they carry their own older page script).
        assert row["stage"] == "in-sample-ec50"
        assert row["stage_base"] == "in-sample"
        assert row["variant"] == "ec50"
        assert row["phase"] == PHASE_CANDIDATE
        assert row["title"] == "2026-08-05 · EURUSD H4 · turtle-donchian"


class TestTheRouteClassifiesFromTheFullStage:
    """THE CENTRAL HAZARD, asserted on BEHAVIOUR.

    A stage is `pipeline` because it IS a reserved name, so classifying
    the split BASE of `in-sample-ec50` answers `pipeline` for a run no
    gate ever saw. A first version of this test read the route's SOURCE
    and asserted `classify_report(` appeared before `split_stage(` --
    which passes on the very defect it names, because the inlined form
    `classify_report(split_stage(stage)[0], ...)` satisfies it. This
    project already learned that naming a symbol is not running it.
    """

    def _listing(self, tmp_path, filename: str):
        directory = tmp_path / "20260805-eurusd-h1-turtle-donchian-c001"
        directory.mkdir(parents=True)
        (directory / filename).write_text("<html></html>", encoding="utf-8")
        with _client(tmp_path) as client:
            response = client.get("/reports")
        assert response.status_code == 200
        return response.json()[0]

    def test_a_variant_is_served_as_exploratory(self, tmp_path) -> None:
        row = self._listing(tmp_path, "in-sample-ec50-20260805-120000.html")
        assert row["kind"] == PROVENANCE_EXPLORATORY
        assert (row["stage"], row["stage_base"], row["variant"]) == (
            "in-sample-ec50",
            "in-sample",
            "ec50",
        )

    def test_the_canonical_stage_is_served_as_pipeline(self, tmp_path) -> None:
        """The other side of the same rule: splitting must not DEMOTE
        either."""
        row = self._listing(tmp_path, "in-sample-20260805-120000.html")
        assert row["kind"] == "pipeline"
        assert (row["stage"], row["stage_base"], row["variant"]) == (
            "in-sample",
            "in-sample",
            None,
        )

    def test_a_sidecar_provenance_still_outranks_the_name(self, tmp_path) -> None:
        """The name rule is the FALLBACK. A recorded provenance must keep
        winning, or the split would have quietly taken over a decision it
        does not own."""
        directory = tmp_path / "20260805-eurusd-h1-turtle-donchian-c001"
        directory.mkdir(parents=True)
        (directory / "in-sample-20260805-120000.html").write_text("<html>", encoding="utf-8")
        (directory / "in-sample-20260805-120000.metrics.json").write_text(
            json.dumps({"provenance": "exploratory"}), encoding="utf-8"
        )
        with _client(tmp_path) as client:
            row = client.get("/reports").json()[0]
        assert row["kind"] == PROVENANCE_EXPLORATORY
