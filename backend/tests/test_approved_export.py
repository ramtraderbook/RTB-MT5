"""`rtb.approved.export` — the last mile from an approval to runnable files.

The behaviour worth pinning is not "it copies files". It is that the
bundle disagrees with the workspace on purpose: the approved parameters
come from the frozen package manifest, never from the workspace's own
`params.json`, which was written at mint time and predates the
optimization that chose the values the candidate was actually approved
with. A bundle that shipped the workspace defaults would be a silently
wrong strategy, which is the failure this module exists to prevent.
"""

from __future__ import annotations

import json
import shutil
import sqlite3
from datetime import UTC, datetime
from pathlib import Path
from unittest import mock

import pytest

from rtb.approved.export import (
    APPROVED_STATE,
    ApprovedExportError,
    export_approved_package,
)

_MINT_DEFAULTS = {"InpSLAtrMult": 2.0, "InpTPAtrMult": 5.0, "InpTrendPeriod": 50}
_APPROVED_PARAMS = {"InpSLAtrMult": 1.75, "InpTPAtrMult": 4.5, "InpTrendPeriod": 50}

_STRATEGY_ID = "xauusd-h4-macd-rsi-v3"
_CANDIDATE_ID = "20260805-xauusd-h4-macd-rsi-c001"
_CAMPAIGN_ID = "20260805-xauusd-h4-macd-rsi-002"
_DESIGN_ID = "20260805-xauusd-h4-macd-rsi-003"

_SOURCE_TEXT = "// approved expert source\nint OnInit(){return 0;}\n"
_EX5_BYTES = b"\x00compiled-binary-bytes"
_FROZEN_EX5_SHA256 = "0" * 64  # deliberately NOT the exported binary's digest


def _sha256_of(path: Path) -> str:
    """Hash the BYTES ON DISK, never the string that was written. On
    Windows `write_text` translates "\\n" to "\\r\\n", so hashing the
    source literal would disagree with the file the module reads."""
    import hashlib

    return hashlib.sha256(path.read_bytes()).hexdigest()


@pytest.fixture
def workspace(tmp_path: Path) -> Path:
    """A generation workspace shaped like a real one, including the
    stale `params.json` that makes this module necessary."""
    root = tmp_path / "generation" / _DESIGN_ID
    (root / "Experts").mkdir(parents=True)
    (root / "Include" / "RTB").mkdir(parents=True)
    (root / ".rtb-verification").mkdir()

    mq5 = root / "Experts" / f"{_STRATEGY_ID}.mq5"
    mq5.write_text(_SOURCE_TEXT, "utf-8")
    (root / "Experts" / f"{_STRATEGY_ID}.ex5").write_bytes(_EX5_BYTES)
    for header in ("StrategyContext", "RiskSizing", "TradeManagement"):
        (root / "Include" / "RTB" / f"{header}.mqh").write_text(f"// {header}\n", "utf-8")

    (root / ".rtb-verification" / "compile-receipt.json").write_text(
        json.dumps({
            "design_id": _DESIGN_ID,
            "strategy_id": _STRATEGY_ID,
            "schema_version": 1,
            "source_sha256": _sha256_of(mq5),
            "ex5_sha256": _FROZEN_EX5_SHA256,
        }),
        "utf-8",
    )
    # The trap: mint-time defaults, superseded by the optimization.
    (root / "params.json").write_text(json.dumps(_MINT_DEFAULTS), "utf-8")
    return root.parent


_MANIFEST = {
    "manifest_version": 1,
    "identity": {"symbol": "XAUUSD", "timeframe": "H4"},
    "candidate": {"candidate_id": _CANDIDATE_ID, "params_json": json.dumps(_APPROVED_PARAMS)},
}

# The four SELECTs `export.py` issues, as (table, columns it reads).
# `test_the_queried_columns_exist_in_the_real_schema` checks these against
# a fully migrated database, which is what protects this module from
# schema drift. The fixture below deliberately does NOT replay the
# candidate state machine to build them: reaching APPROVED_FOR_DEMO
# legitimately requires an optimization row, an OOS row, walk-forward,
# sensitivity and Monte Carlo evidence and a strategies/backtests pair,
# all enforced by triggers that belong to the storage layer and are
# tested there. This module only READS, so its tests own the read
# surface and nothing else.
_READ_SURFACE = {
    "candidates": ("id", "state", "campaign_id", "params_json", "candidate_id"),
    "approved_packages": ("manifest_json", "code_sha256", "candidate_id"),
    "campaigns": ("campaign_id", "id"),
    "strategy_designs": ("design_id", "candidate_id"),
}

_MINIMAL_SCHEMA = """
CREATE TABLE campaigns (id INTEGER PRIMARY KEY, campaign_id TEXT NOT NULL);
CREATE TABLE candidates (
    id INTEGER PRIMARY KEY, campaign_id INTEGER NOT NULL, candidate_id TEXT NOT NULL,
    state TEXT NOT NULL, params_json TEXT NOT NULL);
CREATE TABLE strategy_designs (
    id INTEGER PRIMARY KEY, design_id TEXT NOT NULL, candidate_id INTEGER);
CREATE TABLE approved_packages (
    id INTEGER PRIMARY KEY, candidate_id INTEGER NOT NULL, manifest_json TEXT NOT NULL,
    code_sha256 TEXT NOT NULL);
"""


@pytest.fixture
def conn() -> sqlite3.Connection:
    connection = sqlite3.connect(":memory:")
    connection.executescript(_MINIMAL_SCHEMA)
    connection.execute("INSERT INTO campaigns (id, campaign_id) VALUES (1, ?)", (_CAMPAIGN_ID,))
    connection.execute(
        "INSERT INTO candidates (id, campaign_id, candidate_id, state, params_json) "
        "VALUES (1, 1, ?, ?, ?)",
        (_CANDIDATE_ID, APPROVED_STATE, json.dumps(_APPROVED_PARAMS)),
    )
    connection.execute(
        "INSERT INTO strategy_designs (id, design_id, candidate_id) VALUES (1, ?, 1)",
        (_DESIGN_ID,),
    )
    connection.execute(
        "INSERT INTO approved_packages (id, candidate_id, manifest_json, code_sha256) "
        "VALUES (1, 1, ?, ?)",
        (json.dumps(_MANIFEST), _FROZEN_EX5_SHA256),
    )
    connection.commit()
    return connection


def test_the_queried_columns_exist_in_the_real_schema(tmp_path: Path) -> None:
    """Schema-drift guard. The unit fixture above runs on a minimal
    trigger-free schema so the tests stay about THIS module; this is what
    keeps that shortcut honest against the migrated database."""
    from rtb.storage import db

    real = db.connect(tmp_path / "research.db")
    try:
        for table, columns in _READ_SURFACE.items():
            present = {row[1] for row in real.execute(f"PRAGMA table_info({table})")}
            assert present, f"table {table!r} is absent from the migrated schema"
            missing = sorted(set(columns) - present)
            assert not missing, f"{table}: export.py reads {missing}, which no longer exist"
    finally:
        real.close()


def _export(conn, workspace, tmp_path, **kwargs):
    return export_approved_package(
        conn, _CANDIDATE_ID,
        generation_root=workspace,
        destination_root=tmp_path / "approved",
        now_utc=datetime(2026, 8, 5, 12, 0, 0, tzinfo=UTC),
        **kwargs,
    )


def test_the_state_literal_matches_the_enum() -> None:
    """`export.py` hardcodes the state name to stay a leaf -- importing
    `rtb.campaign.states` would execute `rtb/campaign/__init__.py`, which
    reaches `rtb.tester`. The literal is only safe while this holds."""
    from rtb.campaign.states import CandidateState

    assert APPROVED_STATE == CandidateState.APPROVED_FOR_DEMO.value


def test_exports_the_approved_params_not_the_workspace_defaults(conn, workspace, tmp_path) -> None:
    outcome = _export(conn, workspace, tmp_path)

    exported = json.loads((outcome.destination / "params.json").read_text("utf-8"))
    assert exported == _APPROVED_PARAMS
    assert exported != _MINT_DEFAULTS
    # The stale workspace copy is left where it is, never carried over.
    assert json.loads((workspace / _DESIGN_ID / "params.json").read_text("utf-8")) == _MINT_DEFAULTS


def test_the_kernel_headers_travel_with_the_expert(conn, workspace, tmp_path) -> None:
    outcome = _export(conn, workspace, tmp_path)

    headers = sorted(p.name for p in (outcome.destination / "Include" / "RTB").glob("*.mqh"))
    assert headers == ["RiskSizing.mqh", "StrategyContext.mqh", "TradeManagement.mqh"]
    assert (outcome.destination / "Experts" / f"{_STRATEGY_ID}.mq5").is_file()
    assert (outcome.destination / "Experts" / f"{_STRATEGY_ID}.ex5").is_file()


def test_records_both_binary_digests_when_they_disagree(conn, workspace, tmp_path) -> None:
    """The orchestrator recompiles on the way to approval and MQL5 builds
    are not byte-reproducible, so the mint-time digest routinely differs
    from the shipped binary. The bundle must state both rather than
    assert a match it cannot make."""
    outcome = _export(conn, workspace, tmp_path)

    assert outcome.frozen_code_sha256 == _FROZEN_EX5_SHA256
    assert outcome.exported_ex5_sha256 != _FROZEN_EX5_SHA256
    assert outcome.binary_matches_frozen is False

    manifest = json.loads((outcome.destination / "MANIFEST.json").read_text("utf-8"))
    assert manifest["frozen_code_sha256"] == _FROZEN_EX5_SHA256
    assert manifest["exported_ex5_sha256"] == outcome.exported_ex5_sha256
    assert manifest["binary_matches_frozen"] is False
    assert manifest["source_sha256"] == outcome.source_sha256


def test_refuses_a_candidate_that_is_not_approved(conn, workspace, tmp_path) -> None:
    conn.execute(
        "UPDATE candidates SET state = 'BACKTESTED' WHERE candidate_id = ?", (_CANDIDATE_ID,)
    )
    conn.commit()

    with pytest.raises(ApprovedExportError, match="not 'APPROVED_FOR_DEMO'"):
        _export(conn, workspace, tmp_path)
    assert not (tmp_path / "approved").exists()


def test_refuses_an_unknown_candidate(conn, workspace, tmp_path) -> None:
    with pytest.raises(ApprovedExportError, match="no candidate"):
        export_approved_package(
            conn, "no-such-candidate",
            generation_root=workspace,
            destination_root=tmp_path / "approved",
        )
    assert not (tmp_path / "approved").exists()


def test_refuses_when_the_source_drifted_from_the_receipt(conn, workspace, tmp_path) -> None:
    """A modified Expert must never leave here under an approval."""
    (workspace / _DESIGN_ID / "Experts" / f"{_STRATEGY_ID}.mq5").write_text(
        _SOURCE_TEXT + "// edited after verification\n", "utf-8"
    )

    with pytest.raises(ApprovedExportError, match="changed after it was verified"):
        _export(conn, workspace, tmp_path)
    assert not (tmp_path / "approved").exists()


def test_refuses_when_the_compile_receipt_is_missing(conn, workspace, tmp_path) -> None:
    (workspace / _DESIGN_ID / ".rtb-verification" / "compile-receipt.json").unlink()

    with pytest.raises(ApprovedExportError, match="compile receipt"):
        _export(conn, workspace, tmp_path)
    assert not (tmp_path / "approved").exists()


def test_refuses_when_the_kernel_headers_are_absent(conn, workspace, tmp_path) -> None:
    for header in (workspace / _DESIGN_ID / "Include" / "RTB").glob("*.mqh"):
        header.unlink()

    with pytest.raises(ApprovedExportError, match="audited kernel"):
        _export(conn, workspace, tmp_path)
    assert not (tmp_path / "approved").exists()


def test_refuses_a_divergent_existing_destination_unless_told_to_overwrite(
    conn, workspace, tmp_path
) -> None:
    first = _export(conn, workspace, tmp_path)
    sentinel = first.destination / "operator-notes.txt"
    sentinel.write_text("do not silently merge into this", "utf-8")

    with pytest.raises(ApprovedExportError, match="already exists"):
        _export(conn, workspace, tmp_path)
    assert sentinel.is_file(), "a refused export must not touch the existing bundle"

    second = _export(conn, workspace, tmp_path, overwrite=True)
    assert second.destination == first.destination
    assert not sentinel.exists(), "overwrite replaces the bundle rather than merging into it"


def test_identical_existing_bundle_is_reused_without_writes(conn, workspace, tmp_path) -> None:
    first = _export(conn, workspace, tmp_path)
    before = {
        path.relative_to(first.destination): (path.read_bytes(), path.stat().st_mtime_ns)
        for path in first.destination.rglob("*")
        if path.is_file()
    }

    second = _export(conn, workspace, tmp_path)

    after = {
        path.relative_to(second.destination): (path.read_bytes(), path.stat().st_mtime_ns)
        for path in second.destination.rglob("*")
        if path.is_file()
    }
    assert second == first
    assert after == before


def test_refuses_an_approved_candidate_with_no_package_row(conn, workspace, tmp_path) -> None:
    conn.execute("DELETE FROM approved_packages")
    conn.commit()

    with pytest.raises(ApprovedExportError, match="no approved_packages row"):
        _export(conn, workspace, tmp_path)
    assert not (tmp_path / "approved").exists()


def test_readme_states_the_compiled_defaults_are_not_the_approved_values(
    conn, workspace, tmp_path
) -> None:
    """The single most dangerous thing an operator can do with this
    bundle is drop the Expert on a chart and accept its defaults."""
    outcome = _export(conn, workspace, tmp_path)
    readme = (outcome.destination / "README.md").read_text("utf-8")

    assert "compiled defaults are NOT the approved values" in readme
    for name, value in _APPROVED_PARAMS.items():
        assert name in readme
        assert str(value) in readme
    assert "XAUUSD" in readme and "H4" in readme


# --------------------------------------------------------------------------
# Judgment Day round 1 -- both judges confirmed that neither identifier was
# path-contained before being joined and, for the destination, handed to
# shutil.rmtree(); and that malformed persisted JSON escaped as a raw
# traceback instead of this module's own refusal.
# --------------------------------------------------------------------------


@pytest.mark.parametrize("hostile", ["..", "../escape", r"..\escape", "a/../..", ""])
def test_refuses_a_candidate_id_that_escapes_the_destination_root(
    conn, workspace, tmp_path, hostile
) -> None:
    """`Path(root) / ".."` is the parent of `root`, and that path is what
    the overwrite branch feeds to `shutil.rmtree`. Unchecked, exporting a
    candidate row named `..` would delete `backend/var` -- taking the
    generation workspaces and every report with it."""
    conn.execute("UPDATE candidates SET candidate_id = ? WHERE id = 1", (hostile,))
    conn.commit()
    doomed = tmp_path / "approved"
    doomed.mkdir()
    (doomed / "sibling.txt").write_text("must survive", "utf-8")

    with pytest.raises(ApprovedExportError, match="must be a single path segment"):
        export_approved_package(
            conn, hostile,
            generation_root=workspace,
            destination_root=doomed,
            overwrite=True,
        )
    assert (doomed / "sibling.txt").is_file()
    assert doomed.parent.is_dir()


def test_refuses_an_absolute_candidate_id(conn, workspace, tmp_path) -> None:
    """An ABSOLUTE right-hand operand discards the left entirely, so an
    unchecked join would let a database row aim rmtree anywhere."""
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    (elsewhere / "keep.txt").write_text("must survive", "utf-8")

    conn.execute("UPDATE candidates SET candidate_id = ? WHERE id = 1", (str(elsewhere),))
    conn.commit()

    with pytest.raises(ApprovedExportError, match="must be a single path segment"):
        export_approved_package(
            conn, str(elsewhere),
            generation_root=workspace,
            destination_root=tmp_path / "approved",
            overwrite=True,
        )
    assert (elsewhere / "keep.txt").is_file()


def test_refuses_a_design_id_that_escapes_the_generation_root(conn, workspace, tmp_path) -> None:
    """The read side has the same hole: a traversing design_id would let
    the bundle be assembled from files outside the generation tree."""
    conn.execute("UPDATE strategy_designs SET design_id = '../..' WHERE id = 1")
    conn.commit()

    with pytest.raises(ApprovedExportError, match="design_id .* must be a single path segment"):
        _export(conn, workspace, tmp_path)
    assert not (tmp_path / "approved").exists()


@pytest.mark.parametrize(
    ("column", "value", "expected"),
    [
        ("manifest_json", "{not json", "could not be read as JSON"),
        ("manifest_json", "[]", "is not a JSON object"),
        ("manifest_json", '{"identity": {}}', "`candidate` section"),
        ("manifest_json", '{"candidate": {}}', "no candidate.params_json"),
        ("manifest_json", '{"candidate": {"params_json": "{oops"}}', "could not be read as JSON"),
    ],
)
def test_malformed_manifest_becomes_a_refusal_not_a_traceback(
    conn, workspace, tmp_path, column, value, expected
) -> None:
    conn.execute(f"UPDATE approved_packages SET {column} = ? WHERE id = 1", (value,))
    conn.commit()

    with pytest.raises(ApprovedExportError, match=expected):
        _export(conn, workspace, tmp_path)
    assert not (tmp_path / "approved").exists()


def test_a_damaged_compile_receipt_becomes_a_refusal(conn, workspace, tmp_path) -> None:
    receipt = workspace / _DESIGN_ID / ".rtb-verification" / "compile-receipt.json"
    receipt.write_text('{"source_sha256": "trunc', "utf-8")

    with pytest.raises(ApprovedExportError, match="could not be read as JSON"):
        _export(conn, workspace, tmp_path)
    assert not (tmp_path / "approved").exists()


def test_refuses_when_an_expected_artifact_is_missing(conn, workspace, tmp_path) -> None:
    (workspace / _DESIGN_ID / "Experts" / f"{_STRATEGY_ID}.ex5").unlink()

    with pytest.raises(ApprovedExportError, match="expected artifact"):
        _export(conn, workspace, tmp_path)
    assert not (tmp_path / "approved").exists()


def test_an_existing_bundle_survives_a_failed_overwrite(conn, workspace, tmp_path) -> None:
    """The whole reason the replacement is staged: an IO failure partway
    through must not leave the operator with neither bundle."""
    first = _export(conn, workspace, tmp_path)
    marker = (first.destination / "params.json").read_text("utf-8")

    original_copy2 = shutil.copy2
    calls = {"n": 0}

    def explode(src, dst, *args, **kwargs):
        calls["n"] += 1
        if calls["n"] == 2:  # part-way through, after the .mq5 landed
            raise OSError("simulated disk full")
        return original_copy2(src, dst, *args, **kwargs)

    with mock.patch.object(shutil, "copy2", explode):
        with pytest.raises(OSError, match="simulated disk full"):
            _export(conn, workspace, tmp_path, overwrite=True)

    assert first.destination.is_dir(), "the previous bundle must still be there"
    assert (first.destination / "params.json").read_text("utf-8") == marker
    staging_root = first.destination.parent / ".staging"
    leftovers = list(staging_root.iterdir()) if staging_root.exists() else []
    assert not leftovers, f"the half-built staging tree must be cleaned up, found {leftovers}"


def test_export_py_imports_nothing_from_rtb(conn) -> None:
    """The module's leaf claim, and the reason its state name is a
    literal. A convenience import added later would pass every other test
    while breaking the layering the docstring rests on."""
    source = (
        Path(__file__).resolve().parents[1] / "src" / "rtb" / "approved" / "export.py"
    ).read_text("utf-8")
    offending = [
        line.strip()
        for line in source.splitlines()
        if line.startswith(("import rtb", "from rtb"))
    ]
    assert not offending, f"export.py must import nothing from rtb, found: {offending}"


# --------------------------------------------------------------------------
# Judgment Day round 2 -- the scoped re-judgment found that round 1's own
# swap reintroduced the hazard it was meant to remove, plus three smaller
# holes in the containment helper it added.
# --------------------------------------------------------------------------


def test_a_failing_destination_removal_leaves_a_usable_bundle(conn, workspace, tmp_path) -> None:
    """Round 1 deleted the destination and then renamed staging in, both
    inside the try. A locked file makes that rmtree fail -- realistically
    the exported .ex5 open in a running terminal -- and the cleanup then
    destroyed the finished staging too, leaving NEITHER bundle."""
    first = _export(conn, workspace, tmp_path)
    marker = (first.destination / "params.json").read_text("utf-8")

    original_rename = Path.rename

    def explode(self, target):
        # fail exactly the "move the old bundle aside" step
        if self == first.destination:
            raise PermissionError("simulated WinError 32: file in use")
        return original_rename(self, target)

    with mock.patch.object(Path, "rename", explode):
        with pytest.raises(PermissionError):
            _export(conn, workspace, tmp_path, overwrite=True)

    assert first.destination.is_dir(), "the operator must still have a bundle"
    assert (first.destination / "params.json").read_text("utf-8") == marker
    assert (first.destination / "Experts").is_dir()


def test_the_old_bundle_is_restored_when_the_new_one_never_lands(
    conn, workspace, tmp_path
) -> None:
    first = _export(conn, workspace, tmp_path)
    marker = (first.destination / "params.json").read_text("utf-8")

    original_rename = Path.rename
    calls = {"n": 0}

    def explode(self, target):
        calls["n"] += 1
        if calls["n"] == 2:  # the old moved aside; now fail moving the new one in
            raise OSError("simulated failure mid-swap")
        return original_rename(self, target)

    with mock.patch.object(Path, "rename", explode):
        with pytest.raises(OSError, match="simulated failure mid-swap"):
            _export(conn, workspace, tmp_path, overwrite=True)

    assert first.destination.is_dir(), "the old bundle must be put back"
    assert (first.destination / "params.json").read_text("utf-8") == marker


def test_staging_cannot_collide_with_another_candidates_bundle(
    conn, workspace, tmp_path
) -> None:
    """Round 1 staged at `<name>.partial` beside the bundle and rmtree'd it
    unconditionally, so a candidate genuinely named `<other>.partial` had
    its bundle deleted without any overwrite consent."""
    root = tmp_path / "approved"
    victim = root / f"{_CANDIDATE_ID}.partial"
    victim.mkdir(parents=True)
    (victim / "bundle.txt").write_text("another candidate's export", "utf-8")

    outcome = _export(conn, workspace, tmp_path)

    assert (victim / "bundle.txt").is_file(), "an unrelated bundle must not be touched"
    assert outcome.destination.name == _CANDIDATE_ID


def test_refuses_a_candidate_named_after_the_staging_directory(
    conn, workspace, tmp_path
) -> None:
    conn.execute("UPDATE candidates SET candidate_id = '.staging' WHERE id = 1")
    conn.commit()

    with pytest.raises(ApprovedExportError, match="collides with this module's staging"):
        export_approved_package(
            conn, ".staging",
            generation_root=workspace,
            destination_root=tmp_path / "approved",
        )


@pytest.mark.parametrize("nested", ["a/b", "x/../x"])
def test_refuses_a_multi_segment_candidate_id(conn, workspace, tmp_path, nested) -> None:
    """`a/b` silently nests a bundle; `x/../x` resolves to the same
    directory as `x`, so two rows alias one bundle and overwriting either
    destroys the other."""
    conn.execute("UPDATE candidates SET candidate_id = ? WHERE id = 1", (nested,))
    conn.commit()

    with pytest.raises(ApprovedExportError, match="must be a single path segment"):
        export_approved_package(
            conn, nested,
            generation_root=workspace,
            destination_root=tmp_path / "approved",
        )


def test_an_unusable_identifier_is_a_refusal_not_a_valueerror(conn, workspace, tmp_path) -> None:
    """An embedded NUL makes CPython's path resolution raise ValueError.
    Uncaught, that reproduced the raw-traceback defect this module had
    already fixed everywhere else."""
    hostile = "bad\x00name"
    conn.execute("UPDATE candidates SET candidate_id = ? WHERE id = 1", (hostile,))
    conn.commit()

    with pytest.raises(ApprovedExportError, match="not a usable path segment"):
        export_approved_package(
            conn, hostile,
            generation_root=workspace,
            destination_root=tmp_path / "approved",
        )


def test_refuses_a_receipt_strategy_id_that_escapes_the_experts_directory(
    conn, workspace, tmp_path
) -> None:
    """`strategy_id` is read from the compile receipt, which this module
    already treats as unauthenticated, and was joined uncontained into the
    artifact paths."""
    receipt = workspace / _DESIGN_ID / ".rtb-verification" / "compile-receipt.json"
    data = json.loads(receipt.read_text("utf-8"))
    data["strategy_id"] = "../../outside"
    receipt.write_text(json.dumps(data), "utf-8")

    with pytest.raises(ApprovedExportError, match="receipt strategy_id"):
        _export(conn, workspace, tmp_path)
    assert not (tmp_path / "approved").exists()


# --------------------------------------------------------------------------
# MT5 preset (odd/tasks/retention-demo-package.md S4): the approved values in
# one loadable file, byte-identical to the tester's own `.set` writer.
# --------------------------------------------------------------------------


def test_the_bundle_carries_an_mt5_preset_with_exactly_the_approved_values(
    conn, workspace, tmp_path
) -> None:
    from rtb.tester.config_gen import write_ea_set_file

    outcome = _export(conn, workspace, tmp_path)

    preset = outcome.destination / "Presets" / f"{_STRATEGY_ID}.set"
    assert preset.is_file()
    assert f"Presets/{_STRATEGY_ID}.set" in {name.replace("\\", "/") for name in outcome.files}
    reference = write_ea_set_file(
        dict(sorted(_APPROVED_PARAMS.items())), tmp_path / "reference.set"
    )
    assert preset.read_bytes() == reference.read_bytes()
    text = preset.read_bytes().decode("utf-16-le")
    assert text.startswith("\ufeff") and text.endswith("\r\n") and "\r\r\n" not in text
    assert text.lstrip("\ufeff").split("\r\n")[:-1] == [
        f"{name}={value}" for name, value in sorted(_APPROVED_PARAMS.items())
    ]


def test_the_preset_matches_the_tester_writer_for_every_value_type(tmp_path) -> None:
    from rtb.approved import export
    from rtb.tester.config_gen import write_ea_set_file

    values = {"InpFlag": True, "InpOff": False, "InpCount": 14, "InpRatio": 2.2,
              "InpWhole": 50.0, "InpLabel": "macd"}
    reference = write_ea_set_file(values, tmp_path / "reference.set")
    assert export._preset_bytes(values) == reference.read_bytes()


def test_the_readme_points_at_the_preset(conn, workspace, tmp_path) -> None:
    outcome = _export(conn, workspace, tmp_path)
    readme = (outcome.destination / "README.md").read_text("utf-8")
    assert f"MQL5/Presets/{_STRATEGY_ID}.set" in readme
    assert "Load" in readme


def test_a_tampered_preset_makes_the_existing_bundle_divergent(conn, workspace, tmp_path) -> None:
    first = _export(conn, workspace, tmp_path)
    preset = first.destination / "Presets" / f"{_STRATEGY_ID}.set"
    preset.write_bytes("\ufeffInpSLAtrMult=9\r\n".encode("utf-16-le"))

    with pytest.raises(ApprovedExportError, match="divergent"):
        _export(conn, workspace, tmp_path)
    assert preset.read_bytes() == "\ufeffInpSLAtrMult=9\r\n".encode("utf-16-le")


def test_a_bundle_exported_before_presets_existed_is_refused_not_rewritten(
    conn, workspace, tmp_path
) -> None:
    first = _export(conn, workspace, tmp_path)
    shutil.rmtree(first.destination / "Presets")

    with pytest.raises(ApprovedExportError, match="divergent"):
        _export(conn, workspace, tmp_path)
    assert not (first.destination / "Presets").exists()
    _export(conn, workspace, tmp_path, overwrite=True)
    assert (first.destination / "Presets" / f"{_STRATEGY_ID}.set").is_file()
