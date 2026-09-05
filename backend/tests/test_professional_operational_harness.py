"""Offline admission and opt-in native professional campaign rehearsal."""

from datetime import date

import pytest

from tests.professional_operational_harness import campaign_plan


def test_operational_plan_uses_native_scope_and_unchanged_evidence_floors(tmp_path):
    plan = campaign_plan(tmp_path)
    assert plan.configs.walk_forward.n_folds == 2
    assert plan.configs.walk_forward.min_fold_days == 30
    assert plan.configs.walk_forward.min_trades_per_fold == 10
    assert plan.configs.true_walk_forward.min_trades_per_forward_window == 10
    assert plan.configs.true_walk_forward.max_fold_profit_share == 0.65
    assert plan.configs.optimization.min_trades_per_point == 10
    assert plan.configs.sensitivity.min_trades_per_point == 10
    assert (date.fromisoformat(plan.scope.oos_end_utc[:10]) -
            date.fromisoformat(plan.scope.train_start_utc[:10])).days == 90
    assert all(start < end for start, end in plan.windows)
    assert (plan.scope.oos_start_utc, plan.scope.oos_end_utc) in plan.windows


def test_operational_plan_jobs_and_identity_are_disposable(tmp_path):
    from rtb.orchestrator.bootstrap import resolve_pipeline_jobs_root

    plan = campaign_plan(tmp_path)
    assert resolve_pipeline_jobs_root(plan.config_path).is_relative_to(tmp_path)
    assert "-isolated-operational-" in plan.candidate_key
    assert "-isolated-operational-" in plan.scope.campaign_id


@pytest.mark.real_terminal
def test_isolated_professional_campaign_reaches_honest_terminal_verdict(tmp_path):
    import os
    if os.environ.get("RTB_PROFESSIONAL_OPERATIONAL_OPT_IN") != "1":
        pytest.skip("Explicit isolated professional operational authorization required")
    from tests.professional_operational_harness import run_once
    run_once(tmp_path)


@pytest.mark.parametrize("kind,state", [
    ("APPROVED", "APPROVED_FOR_DEMO"),
    ("REJECTED_BY_GATE", "CANDIDATE_REJECTED"),
    ("REJECTED_BY_OPERATOR", "CANDIDATE_REJECTED"),
])
def test_native_terminal_verdict_accepts_exact_exit_and_persisted_state(kind, state):
    import json

    from rtb.orchestrator.bootstrap import LauncherOutcomeKind, build_result_document
    from tests.professional_operational_harness import validate_native_result
    document, code = build_result_document(
        LauncherOutcomeKind(kind), candidate_id="candidate", campaign_id="campaign",
        final_state=state,
    )
    assert validate_native_result(json.dumps(document), code, candidate_id="candidate",
                                  campaign_id="campaign", persisted_state=state) == document


@pytest.mark.parametrize("defect", ["exit", "state", "candidate", "campaign", "pause", "failed"])
def test_native_terminal_verdict_rejects_mismatched_or_nonterminal_outcome(defect):
    import json

    from rtb.orchestrator.bootstrap import LauncherOutcomeKind, build_result_document
    from tests.professional_operational_harness import validate_native_result
    kind = (LauncherOutcomeKind.OPERATOR_DECISION_REQUIRED if defect == "pause"
            else LauncherOutcomeKind.FAILED if defect == "failed" else LauncherOutcomeKind.APPROVED)
    document, code = build_result_document(
        kind, candidate_id="candidate", campaign_id="campaign", final_state="APPROVED_FOR_DEMO",
    )
    with pytest.raises(AssertionError):
        validate_native_result(
            json.dumps(document), 3 if defect == "exit" else code,
            candidate_id="other" if defect == "candidate" else "candidate",
            campaign_id="other" if defect == "campaign" else "campaign",
            persisted_state="CANDIDATE_REJECTED" if defect == "state" else "APPROVED_FOR_DEMO",
        )


def test_cli_timeout_preserves_partial_streams_and_records_failure(tmp_path):
    import sys

    from tests.professional_operational_harness import run_cli_owned
    events = []
    def record(event, **details):
        events.append((event, details))
    with pytest.raises((TimeoutError, __import__("subprocess").TimeoutExpired)):
        run_cli_owned(
            [sys.executable, "-c",
             "import sys,time; print('partial-out',flush=True); "
             "print('partial-err',file=sys.stderr,flush=True); time.sleep(30)"],
            tmp_path, record, timeout=1.0,
        )
    assert "partial-out" in (tmp_path / "drive.stdout.log").read_text()
    assert "partial-err" in (tmp_path / "drive.stderr.log").read_text()
    assert any(event == "drive_timeout" for event, _ in events)


def test_plan_identifiers_pass_native_creation_and_workspace_contracts(tmp_path):
    from rtb.identifiers import validate_identifier

    plan = campaign_plan(tmp_path)
    for kind, value in (
        ("campaign_id", plan.scope.campaign_id),
        ("design_id", plan.scope.campaign_id + "-design"),
        ("candidate_id", plan.candidate_key),
    ):
        assert validate_identifier(value, kind=kind) == value
        assert len(value) <= 64


def test_full_native_authoring_admission_stops_at_real_execution_boundary(tmp_path):
    import json

    from tests.professional_operational_harness import preflight_authoring

    plan = campaign_plan(tmp_path)
    result = preflight_authoring(plan, tmp_path / "admission", tmp_path)
    assert result["compile_dependency_calls"] == 1
    assert not result["runtime_proof"] and not result["campaign_profile_verified"]
    replies = json.loads((tmp_path / "preflight-replies.json").read_text())
    assert replies["register_strategy_design"]["ok"] is True
    assert replies["run_static_checks"]["passed"] is True
    assert len(replies) == 13  # Compile is explicitly denied, not a fabricated tool response.
    for name in ("run_smoke", "run_semantic", "freeze_and_mint"):
        assert replies[name]["error"] == "CompiledArtifactMissingError"


@pytest.mark.parametrize("distinct", [False, True])
def test_physical_database_identity_distinguishes_pytest_current_alias(tmp_path, distinct):
    from tests.operational_evidence import isolated_database

    actual = tmp_path / "test_example0"
    actual.mkdir()
    (actual / "operational.db").write_bytes(b"")
    alias = tmp_path / "test_examplecurrent"
    alias.symlink_to(actual, target_is_directory=True)
    if distinct:
        other = tmp_path / "test_other0"
        other.mkdir()
        (other / "operational.db").write_bytes(b"")
        with pytest.raises(ValueError, match="distinct"):
            isolated_database(tmp_path)
    else:
        assert isolated_database(tmp_path) == (actual / "operational.db").resolve()


def test_backup_error_cannot_replace_real_child_exit_or_partial_output(tmp_path):
    import subprocess
    import sys

    from tests.operational_evidence import finish_with_preservation

    events = []

    def record(event, **values):
        events.append((event, values))

    def failed_backup():
        raise OSError("controlled backup failure")

    stdout = tmp_path / "stdout.log"
    stderr = tmp_path / "stderr.log"
    with stdout.open("wb") as out, stderr.open("wb") as err:
        child = subprocess.Popen(
            [sys.executable, "-c", "print('retained',flush=True);exit(7)"], stdout=out, stderr=err
        )
        code = finish_with_preservation(lambda: child.wait(timeout=10), failed_backup, record)
    assert code == 7 and "retained" in stdout.read_text()
    assert [event for event, _ in events] == ["child_exit", "preservation_failure", "finished"]


def test_backup_error_cannot_abort_heartbeat():
    from tests.operational_evidence import preservation_tick
    events = []
    def record(event, **details):
        events.append((event, details))
    def failed_backup():
        raise OSError("controlled backup failure")
    assert not preservation_tick(failed_backup, record, elapsed_seconds=30)
    assert events[-1] == ("heartbeat", {"preservation_complete": False, "elapsed_seconds": 30})


def test_authoring_stops_at_first_real_native_error_and_preserves_reply(tmp_path):
    import json

    from rtb.flow.authoring import AuthoringWorkspace
    from rtb.flow.generation import DEFAULT_KERNEL_ROOT
    from rtb.mcp.authoring import AuthoringContext, build_authoring_tool_definitions
    from rtb.mcp.campaign_binding import BoundCampaign
    from rtb.storage import db
    from tests.professional_operational_harness import AuthoringTrace

    conn = db.connect(":memory:")
    context = AuthoringContext(
        AuthoringWorkspace(conn, tmp_path / "workspace", DEFAULT_KERNEL_ROOT),
        lambda: "2020-01-02T00:00:00Z",
        BoundCampaign(1, "campaign"),
    )
    definitions = {d.tool.name: d for d in build_authoring_tool_definitions(context)}
    calls = []

    class NativeDispatch:
        def dispatch(self, name, arguments):
            calls.append(name)
            return definitions[name].handler(None, arguments)

    trace = AuthoringTrace(NativeDispatch(), tmp_path, lambda *_args, **_kwargs: None)
    with pytest.raises(AssertionError, match="register_strategy_design"):
        trace.dispatch(
            "register_strategy_design", {"design_id": "invalid", "design": {}, "campaign_id": 1}
        )
        trace.dispatch("compile_project", {})
    assert calls == ["register_strategy_design"]
    reply = json.loads((tmp_path / "authoring-register_strategy_design.json").read_text())
    assert reply["error"] == "InvalidIdentifierError"
