"""Offline drive binding: owned argv, legacy compatibility, and real source guard."""

import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from rtb.operator_jobs import supervisor
from rtb.storage import db
from rtb.storage.operator_jobs import OperatorJobRepository
from tests.test_api_operator_workflow import _setup


def test_drive_binds_workspace_and_idempotency_without_bypassing_source_receipt(
    tmp_path, monkeypatch
):
    monkeypatch.setenv("RTB_PROFESSIONAL_EVIDENCE_KEY", "ab" * 32)
    monkeypatch.setattr(
        "rtb.operator_jobs.admission.sys",
        SimpleNamespace(executable=str(Path(sys.executable).resolve())),
    )
    client, database, _ = _setup(tmp_path)
    launch = Mock()
    monkeypatch.setattr("rtb.api.routes.jobs.launch_job", launch)
    root = str(tmp_path / "generation")
    request = dict(
        terminal_id="research_01",
        profile="config/pipeline.json",
        oos_spend_confirmed=True,
        workspace_root=root,
        idempotency_key="drive-root",
    )
    response = client.post("/candidates/cand-one/drive", json=request)
    assert response.status_code == 202, response.text
    arguments = launch.call_args.args[2]
    assert arguments[-2:] == ("--workspace-root", root)
    supervisor._validate(arguments)
    conn = db.connect(database)
    try:
        job = OperatorJobRepository(conn).get(response.json()["job_id"])
        assert job.arguments == arguments
    finally:
        conn.close()
    assert client.post("/candidates/cand-one/drive", json=request).json()["job_id"] == job.id
    changed = client.post(
        "/candidates/cand-one/drive", json={**request, "workspace_root": str(tmp_path / "other")}
    )
    assert changed.status_code == 409
    assert launch.call_count == 1
    # Only the external compiler is synthetic. Native authoring, receipt issuance,
    # and freshness guard run unchanged against the root from persisted owned argv.
    from rtb.flow.verification import (
        StaleCompiledArtifactError,
        VerificationWorkspace,
        verify_compile,
        verify_smoke,
    )
    from tests.test_flow_verification import (
        DEFAULT_KERNEL_ROOT,
        _design,
        _make_deps,
        _register_and_author,
    )

    conn = db.connect(":memory:")
    try:
        design = _design(strategy_id="bound-root-source")
        _register_and_author(conn, tmp_path, design=design, design_id="bound-root")
        workspace = VerificationWorkspace(
            conn=conn,
            workspace_root=Path(arguments[-1]),
            kernel_root=DEFAULT_KERNEL_ROOT,
        )
        deps = _make_deps(smoke_fn=Mock(side_effect=AssertionError("must not run")))
        compiled = verify_compile(workspace, deps, design_id="bound-root")
        assert compiled["ok"] is True
        source = Path(compiled["ex5_path"]).with_suffix(".mq5")
        source.write_text(
            source.read_text(encoding="utf-8") + "\n// changed after compile\n", encoding="utf-8"
        )
        with pytest.raises(StaleCompiledArtifactError):
            verify_smoke(workspace, deps, design_id="bound-root")
    finally:
        conn.close()


@pytest.mark.parametrize(
    "root, message",
    [
        ("relative/generation", "requires an absolute path"),
        ("--help", "cannot look like options"),
        ("", "closed grammar"),
        ("C:/bad\x00root", "contains NUL"),
    ],
)
def test_drive_reuses_supervisor_path_refusal_before_persistence(
    tmp_path, monkeypatch, root, message
):
    monkeypatch.setenv("RTB_PROFESSIONAL_EVIDENCE_KEY", "ab" * 32)
    monkeypatch.setattr(
        "rtb.operator_jobs.admission.sys",
        SimpleNamespace(executable=str(Path(sys.executable).resolve())),
    )
    client, database, _ = _setup(tmp_path)
    launch = Mock()
    monkeypatch.setattr("rtb.api.routes.jobs.launch_job", launch)
    response = client.post(
        "/candidates/cand-one/drive",
        json=dict(
            terminal_id="research_01",
            profile="config/pipeline.json",
            oos_spend_confirmed=True,
            workspace_root=root,
        ),
    )
    assert response.status_code == 422
    assert message in response.text
    conn = db.connect(database)
    try:
        assert conn.execute("SELECT COUNT(*) FROM operator_jobs").fetchone()[0] == 0
    finally:
        conn.close()
    launch.assert_not_called()


def _arguments_for(grammar):
    from tests.test_one_session_research_flow import _drive_arguments

    arguments = _drive_arguments("true")
    optional_values = {
        "--workspace-root": "C:/isolated generation",
        "--mission-id": "mission-grammar",
    }
    for flag in grammar[len(arguments[3::2]) :]:
        arguments += (flag, optional_values[flag])
    assert arguments[3::2] == grammar
    return arguments


@pytest.mark.parametrize("grammar", supervisor._DRIVE_GRAMMARS)
def test_drive_closed_grammars_preserve_legacy_and_explicit_root(grammar):
    arguments = _arguments_for(grammar)
    supervisor._validate(arguments)
    for malformed in (
        arguments + ("--foreign", "value"),
        arguments[:-2],
        (*arguments[:3], "--foreign", *arguments[4:]),
    ):
        # Removing workspace-root produces the valid legacy grammar, not an error.
        if malformed[3::2] in supervisor._DRIVE_GRAMMARS:
            supervisor._validate(malformed)
        else:
            with pytest.raises(ValueError):
                supervisor._validate(malformed)


@pytest.mark.parametrize(
    "grammar, flag", [(grammar, flag) for grammar in supervisor._DRIVE_GRAMMARS for flag in grammar]
)
def test_every_drive_grammar_value_rejects_option_injection(grammar, flag):
    arguments = list(_arguments_for(grammar))
    arguments[arguments.index(flag) + 1] = "--help"
    with pytest.raises(ValueError, match="cannot look like options"):
        supervisor._validate(tuple(arguments))
