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
    assert plan.candidate_key.startswith("isolated-operational-")
    assert plan.scope.campaign_id.startswith("isolated-operational-")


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
