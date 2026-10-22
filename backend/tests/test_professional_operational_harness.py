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
    import threading
    import time

    from tests.professional_operational_harness import run_cli_owned

    # The only evidence surface the observation callback reads: the child's real
    # unbuffered stdout/stderr files under their helper-defined names. No process
    # lifecycle is inspected, stubbed or mocked.
    observed_streams = {
        "partial-out": tmp_path / "drive.stdout.log",
        "partial-err": tmp_path / "drive.stderr.log",
    }
    events = []
    def record(event, **details):
        events.append((event, details))

    def observe_flushed_partial_streams_before_timeout():
        """Require the REAL child to have flushed both lines before the timer arms.

        Condition observation only: no fixed sleep stands in for the assertion,
        and the readiness bound is this test's own monotonic budget. A line still
        absent at the bound fails loudly, rather than letting the timeout alone
        produce the appearance of an observed partial stream.
        """
        yield_to_child = threading.Event()  # never set; wait() only yields
        deadline = time.monotonic() + 15.0
        missing = dict(observed_streams)
        while missing:
            for marker, path in list(missing.items()):
                if path.exists() and marker in path.read_text(encoding="utf-8", errors="replace"):
                    del missing[marker]
            if missing:
                assert time.monotonic() < deadline, (
                    f"child did not flush {sorted(missing)} before the timeout window; "
                    "only the two test-owned stream files are observed"
                )
                yield_to_child.wait(0.01)

    with pytest.raises((TimeoutError, __import__("subprocess").TimeoutExpired)):
        # The child's 2.0s pre-emission delay is controlled stimulus: it cannot
        # print before the 1s timer, so the readiness hook below is load-bearing.
        run_cli_owned(
            [sys.executable, "-c",
             "import sys,time; time.sleep(2.0); print('partial-out',flush=True); "
             "print('partial-err',file=sys.stderr,flush=True); time.sleep(30)"],
            tmp_path, record, timeout=1.0,
            before_timeout=observe_flushed_partial_streams_before_timeout,
        )
    assert "partial-out" in observed_streams["partial-out"].read_text()
    assert "partial-err" in observed_streams["partial-err"].read_text()
    assert any(event == "drive_timeout" for event, _ in events)
    assert any(event == "drive_failure" and details.get("timed_out") is True
               for event, details in events)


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


def test_operator_rejection_is_not_a_metrics_terminal_result():
    import json

    from rtb.orchestrator.bootstrap import LauncherOutcomeKind, build_result_document
    from tests.professional_operational_harness import validate_native_result
    document, code = build_result_document(
        LauncherOutcomeKind.REJECTED_BY_OPERATOR, candidate_id="candidate",
        campaign_id="campaign", final_state="CANDIDATE_REJECTED",
    )
    with pytest.raises(AssertionError):
        validate_native_result(json.dumps(document), code, candidate_id="candidate",
                               campaign_id="campaign", persisted_state="CANDIDATE_REJECTED")


def test_complete_native_grid_admission_before_profile(tmp_path):
    from rtb.orchestrator.__main__ import _verify_robustness_config
    from rtb.storage import db
    from rtb.storage.campaigns import Candidate
    from tests.professional_operational_harness import preflight_authoring
    from tests.test_production_path_integration import _make_campaign
    plan = campaign_plan(tmp_path)
    conn = db.connect(":memory:")
    try:
        campaign = _make_campaign(conn, campaign_id=plan.scope.campaign_id)
        # Input-only projection for the native grid predicate, not minted evidence.
        candidate = Candidate(1, campaign.id, plan.candidate_key, "GENERATED",
                              '{"FastPeriod":10}', None, 0, 0, 1, 1.0, campaign.created_at_utc)
        _verify_robustness_config(conn, candidate, plan.configs)
    finally:
        conn.close()
    result = preflight_authoring(plan, tmp_path / "admission", tmp_path)
    assert result["fresh_config_admitted"] is True


def test_stable_backup_hash_survives_close_gc_and_checkpoint(tmp_path):
    import gc
    import hashlib
    import sqlite3

    from tests.operational_evidence import stable_database_backup
    source, target = tmp_path / "source.db", tmp_path / "final.db"
    writer = sqlite3.connect(source)
    try:
        writer.execute("pragma journal_mode=WAL")
        writer.execute("create table evidence(value text)")
        writer.execute("insert into evidence values ('actual persisted row')")
        writer.commit()
        expected = stable_database_backup(source, target)
        gc.collect()
        reader = sqlite3.connect(target)
        try:
            row = reader.execute("select value from evidence").fetchone()
            assert row[0] == "actual persisted row"
            reader.execute("pragma wal_checkpoint(TRUNCATE)")
        finally:
            reader.close()
        assert hashlib.sha256(target.read_bytes()).hexdigest() == expected
        assert not target.with_name(target.name + "-wal").exists()
        assert not target.with_name(target.name + "-shm").exists()
    finally:
        writer.close()


def test_source_checkpoint_changes_physical_bytes_without_changing_logical_snapshot(tmp_path):
    import hashlib
    import sqlite3
    from contextlib import closing

    from tests.operational_evidence import stable_database_backup

    source = tmp_path / "source.db"
    wal = source.with_name(source.name + "-wal")
    before = tmp_path / "before.db"
    after = tmp_path / "after.db"
    changed = tmp_path / "changed.db"

    def logical_contents(snapshot):
        with closing(sqlite3.connect(snapshot.as_uri() + "?mode=ro&immutable=1", uri=True)) as conn:
            return conn.execute("PRAGMA user_version").fetchone()[0], tuple(conn.iterdump())

    # This fixture is synthetic: checkpoint authority never reaches a live database.
    writer = sqlite3.connect(source)
    try:
        assert writer.execute("PRAGMA journal_mode=WAL").fetchone()[0] == "wal"
        writer.execute("PRAGMA wal_autocheckpoint=0")
        writer.execute("PRAGMA user_version=7")
        writer.execute("CREATE TABLE evidence(id INTEGER PRIMARY KEY, value TEXT)")
        writer.executemany("INSERT INTO evidence VALUES (?, ?)", [(1, "first"), (2, "second")])
        writer.commit()

        stable_database_backup(source, before)
        expected_version, expected_dump = logical_contents(before)
        assert expected_version == 7
        physical_before = hashlib.sha256(source.read_bytes()).hexdigest()
        assert wal.stat().st_size > 0

        # Keep the writer open so only this deliberate scratch checkpoint consumes WAL.
        assert writer.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone() == (0, 0, 0)
        assert wal.stat().st_size == 0
        assert hashlib.sha256(source.read_bytes()).hexdigest() != physical_before
        stable_database_backup(source, after)
        assert logical_contents(after) == (expected_version, expected_dump)

        # A real row change must be detected; identical schema/version is insufficient.
        writer.execute("UPDATE evidence SET value = 'changed' WHERE id = 1")
        writer.commit()
        stable_database_backup(source, changed)
        changed_version, changed_dump = logical_contents(changed)
        assert changed_version == expected_version
        assert changed_dump != expected_dump
    finally:
        writer.close()


def test_native_backtest_job_root_is_scoped_to_authoring_directory(tmp_path):
    from pathlib import Path

    from rtb.tester.process import DEFAULT_JOBS_ROOT
    from tests.professional_operational_harness import authoring_working_directory
    previous = Path.cwd()
    with authoring_working_directory(tmp_path):
        assert DEFAULT_JOBS_ROOT.absolute() == tmp_path / "backend/var/tester_jobs"
    assert Path.cwd() == previous


def test_native_gate_kind_without_durable_metrics_is_refused():
    import json

    from rtb.orchestrator.bootstrap import LauncherOutcomeKind, build_result_document
    from tests.professional_operational_harness import validate_native_result
    document, code = build_result_document(
        LauncherOutcomeKind.REJECTED_BY_GATE, candidate_id="candidate", campaign_id="campaign",
        final_state="CANDIDATE_REJECTED",
    )
    with pytest.raises(AssertionError, match="Metrics evidence"):
        validate_native_result(json.dumps(document), code, candidate_id="candidate",
                               campaign_id="campaign", persisted_state="CANDIDATE_REJECTED")


def test_real_smoke_composition_writes_job_inside_scoped_root(tmp_path, monkeypatch):
    from datetime import date
    from functools import partial
    from pathlib import Path

    from rtb.flow import adapters
    from rtb.flow.adapters import make_real_smoke_fn
    from rtb.tester import process
    from tests.professional_operational_harness import authoring_working_directory
    from tests.test_flow_adapters import _research_terminal_under
    approved = _research_terminal_under(tmp_path)
    artifact = tmp_path / "workspace/Experts/control.ex5"
    artifact.parent.mkdir(parents=True)
    artifact.write_bytes(b"Path-only input; not compiled evidence")
    observed = []
    def denied_launch(*args, **kwargs):
        observed.append(Path(kwargs["cwd"]))
        raise RuntimeError("Offline launch boundary")
    monkeypatch.setattr(process, "launch", denied_launch)
    # Only substitute the test fixture's temporary approved prefix; native
    # job/config composition remains real and launch is explicitly forbidden.
    monkeypatch.setattr(adapters, "run_backtest", partial(
        adapters.run_backtest, research_prefix=approved.research_prefix,
    ))
    smoke = make_real_smoke_fn(approved, symbol="EURUSD", period="M15",
                              from_date=date(2020, 1, 2), to_date=date(2020, 1, 9), min_trades=1)
    with authoring_working_directory(tmp_path), pytest.raises(RuntimeError,
                                                              match="Offline launch boundary"):
        smoke(artifact, {})
    assert len(observed) == 1 and observed[0].is_relative_to(tmp_path / "backend/var/tester_jobs")
    assert (observed[0] / "tester.ini").is_file()


def test_retained_real_refusal_fixture_reproduces_native_cross_grid_error(tmp_path):
    import hashlib
    import json
    from pathlib import Path

    from rtb.orchestrator.__main__ import _Refusal, _verify_robustness_config
    from rtb.orchestrator.bootstrap import load_pipeline_config_file
    from rtb.storage import db
    from rtb.storage.campaigns import Candidate
    from tests.test_production_path_integration import _make_campaign
    root = Path(__file__).parent / "fixtures/operational_admission"
    provenance = json.loads((root / "provenance.json").read_text())
    for path, expected in provenance["files"].items():
        assert hashlib.sha256((root / path).read_bytes()).hexdigest() == expected
    actual = json.loads((root / "refused-cli.json").read_text())
    assert (actual["kind"], actual["exit_code"]) == ("REFUSED", 5)
    conn = db.connect(":memory:")
    try:
        campaign = _make_campaign(conn, campaign_id=actual["campaign_id"])
        candidate = Candidate(1, campaign.id, actual["candidate_id"], "GENERATED",
                              '{"FastPeriod":10}', None, 0, 0, 1, 1.0, campaign.created_at_utc)
        with pytest.raises(_Refusal, match="perturbed value 8") as failure:
            _verify_robustness_config(conn, candidate,
                                      load_pipeline_config_file(root / "refused-pipeline.json"))
        assert str(failure.value) == actual["failure"]
    finally:
        conn.close()


@pytest.mark.parametrize("reason", [
    "compile:rejected:launch failure", "operator:rejected", "limit:max_candidates",
    "winner-revalidation:inconclusive:retries-exhausted",
    "true_walk_forward:rejected:unproven", "sensitivity:rejected:unproven",
    "montecarlo:rejected",
])
def test_rejected_state_and_reason_without_native_metrics_never_suffice(tmp_path, reason):
    from rtb.orchestrator.errors import InputBindingError
    from rtb.storage import db
    from rtb.storage.campaigns import CandidateRepository, TransitionLogRepository
    from rtb.walkforward.errors import FoldExecutionError
    from tests.operational_metrics import require_metric_rejection
    from tests.test_production_path_integration import _make_campaign
    conn = db.connect(":memory:")
    try:
        plan = campaign_plan(tmp_path)
        campaign = _make_campaign(conn, campaign_id=plan.scope.campaign_id)
        candidate = CandidateRepository(conn).create(
            campaign_id=campaign.id, candidate_id=plan.candidate_key,
            params_json='{"FastPeriod":10}',
            generation=0, parameter_count=1, complexity_score=1.0,
            created_at_utc=campaign.created_at_utc,
        )
        # Deliberately unproven terminal claims: none may be promoted to evidence.
        conn.execute("update candidates set state='CANDIDATE_REJECTED' where id=?", (candidate.id,))
        conn.commit()
        TransitionLogRepository(conn).append(
            campaign_id=campaign.id, candidate_id=candidate.id, from_state="GENERATED",
            to_state="CANDIDATE_REJECTED", reason=reason, occurred_at_utc=campaign.created_at_utc,
        )
        with pytest.raises((AssertionError, InputBindingError, FoldExecutionError)):
            require_metric_rejection(
                conn, candidate.candidate_id, campaign.campaign_id, plan.configs,
            )
    finally:
        conn.close()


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
