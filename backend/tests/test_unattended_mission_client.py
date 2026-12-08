"""Focused transport and protocol coverage for unattended mission client."""

from __future__ import annotations

import asyncio
import hashlib
import json
from copy import deepcopy

import pytest
from mcp import types

from rtb.mcp.unattended_client import (
    MissionClientError,
    MissionRunConfig,
    UnattendedMissionClient,
)

MISSION_ID = "mission-001"
CAMPAIGN_ID = "20260101-eurusd-h1-client-001"
REQUEST_ID = "request-001"
DESIGN_ID = "20260101-eurusd-h1-client-design-001"
CANDIDATE_ID = "20260101-eurusd-h1-client-candidate-001"
JOB_ID = "job-001"
DIGEST = "a" * 64


def _result(payload: object, *, error: bool = False) -> types.CallToolResult:
    return types.CallToolResult(
        content=[types.TextContent(type="text", text=json.dumps(payload))],
        isError=error,
    )


class FakeSession:
    def __init__(self, replies: dict[str, list[object]]) -> None:
        self.replies = {name: list(items) for name, items in replies.items()}
        self.calls: list[tuple[str, dict[str, object]]] = []
        self.result_texts: dict[str, list[str]] = {}

    async def call_tool(self, name: str, arguments: dict[str, object]) -> types.CallToolResult:
        self.calls.append((name, deepcopy(arguments)))
        item = self.replies[name].pop(0)
        if isinstance(item, BaseException):
            raise item
        if len(item.content) == 1 and isinstance(item.content[0], types.TextContent):
            self.result_texts.setdefault(name, []).append(item.content[0].text)
        return item


@pytest.mark.parametrize("limits, expected", [
    ({}, {}),
    ({"tester_timeout_seconds": 300, "diagnostic_capture_limit_bytes": 8388608}, {}),
    ({"tester_timeout_seconds": 900}, {"tester_timeout_seconds": 900.0}),
    ({"diagnostic_capture_limit_bytes": 134217728},
     {"diagnostic_capture_limit_bytes": 134217728}),
    ({"tester_timeout_seconds": 3600, "diagnostic_capture_limit_bytes": 1},
     {"tester_timeout_seconds": 3600.0, "diagnostic_capture_limit_bytes": 1}),
])
def test_verification_limits_forward_only_nondefaults(limits, expected):
    session = FakeSession(_success())
    config = _config(**limits)
    bundle, authorization = deepcopy(config.bundle), deepcopy(config.authorization)
    asyncio.run(UnattendedMissionClient(session).run(config))
    for tool, suffix in (("run_smoke", "smoke"), ("run_semantic", "semantic"),
                         ("freeze_and_mint", "mint")):
        arguments = next(args for name, args in session.calls if name == tool)
        assert arguments == {
            "design_id": DESIGN_ID, "mission_id": MISSION_ID,
            "idempotency_key": f"{config.idempotency_prefix}:{suffix}", **expected,
            **({"campaign_id": CAMPAIGN_ID, "candidate_id": config.candidate_id}
               if tool == "freeze_and_mint" else {}),
        }
        if "tester_timeout_seconds" in expected:
            assert type(arguments["tester_timeout_seconds"]) is float
    assert config.bundle == bundle
    assert config.authorization == authorization


@pytest.mark.parametrize("field", ["tester_timeout_seconds", "diagnostic_capture_limit_bytes"])
@pytest.mark.parametrize("value", [None, True, False, "900", 0, -1, float("nan"),
                                  float("inf"), -float("inf"), [], {}, 10**1000])
def test_invalid_verification_limits_never_call_transport(field, value):
    session = FakeSession({})
    with pytest.raises(MissionClientError):
        asyncio.run(UnattendedMissionClient(session).run(_config(**{field: value})))
    assert session.calls == []


@pytest.mark.parametrize("diagnostic", [False, True])
def test_smoke_diagnostics_forwarding_and_failed_gate(diagnostic: bool) -> None:
    replies = _success()
    replies["run_smoke"] = [_result({"ok": True, "passed": False})]
    session = FakeSession(replies)
    with pytest.raises(MissionClientError):
        asyncio.run(UnattendedMissionClient(session).run(_config(smoke_diagnostics=diagnostic)))
    arguments = next(args for name, args in session.calls if name == "run_smoke")
    if diagnostic:
        assert arguments["smoke_diagnostics"] is True
    else:
        assert "smoke_diagnostics" not in arguments
    assert "run_semantic" not in [name for name, _ in session.calls]


@pytest.mark.parametrize("diagnostic", [None, 0, 1, "true"])
def test_smoke_diagnostics_requires_boolean_before_transport(diagnostic) -> None:
    session = FakeSession({})
    with pytest.raises(MissionClientError, match="smoke_diagnostics must be a boolean"):
        asyncio.run(UnattendedMissionClient(session).run(_config(smoke_diagnostics=diagnostic)))
    assert session.calls == []


def _pending(action: str, effect_id: str) -> dict[str, object]:
    return {
        "mission_id": MISSION_ID,
        "mission_digest": DIGEST,
        "action": action,
        "effect_id": effect_id,
        "intent_sha256": "b" * 64,
        "readiness": "ready_to_author" if action == "AUTHOR_VERIFIED" else "authoring_verified",
    }


def _job(state: str) -> dict[str, object]:
    return {
        "ok": True,
        "job_id": JOB_ID,
        "candidate_public_id": CANDIDATE_ID,
        "campaign_public_id": CAMPAIGN_ID,
        "state": state,
    }


def _success() -> dict[str, list[object]]:
    author = _pending("AUTHOR_VERIFIED", "author-effect")
    pipeline = _pending("PIPELINE_ADMITTED", "pipeline-effect")
    return {
        "preview_unattended_mission": [
            _result({"ok": True, "state": "PREVIEWED", "digest": DIGEST})
        ],
        "authorize_unattended_mission": [
            _result(
                {
                    "ok": True,
                    "mission": {
                        "mission_id": MISSION_ID,
                        "digest": DIGEST,
                        "state": "AUTHORIZED",
                        "readiness": "ready_to_author",
                    },
                    "campaign_id": CAMPAIGN_ID,
                    "campaign_row_id": 1,
                    "request_id": REQUEST_ID,
                }
            )
        ],
        "bind_campaign": [_result({"ok": True, "campaign_id": CAMPAIGN_ID})],
        "check_prior_attempts": [
            _result(
                {
                    "ok": True,
                    "family_memory": {"measured_count": 0},
                    "pre_mint_structural_complexity": {
                        "status": "available",
                        "calculated": 1.0,
                        "maximum": 2.0,
                        "relation": "below",
                    },
                }
            )
        ],
        "pull_unattended_mission_action": [
            _result({"ok": True, "pending": author}),
            _result({"ok": True, "pending": pipeline}),
        ],
        "advance_research_request": [
            _result({"ok": True, "request": {"request_id": REQUEST_ID, "campaign_id": 1}})
        ],
        "register_strategy_design": [
            _result(
                {
                    "ok": True,
                    "design_id": DESIGN_ID,
                    "request_id": REQUEST_ID,
                    "status": "DRAFTED",
                    "workspace_dir": "C:/workspace/client",
                }
            )
        ],
        "write_project_file": [
            _result({"ok": True, "relpath": f"{DESIGN_ID}.mq5", "bytes_written": 9})
        ],
        "compile_project": [_result({"ok": True, "ex5_path": "C:/workspace/client.ex5"})],
        "run_static_checks": [_result({"ok": True, "passed": True})],
        "run_smoke": [_result({"ok": True, "passed": True})],
        "run_semantic": [_result({"ok": True, "outcome": "VERIFIED"})],
        "freeze_and_mint": [
            _result(
                {
                    "ok": True,
                    "design_id": DESIGN_ID,
                    "candidate_id": CANDIDATE_ID,
                    "candidate_state": "GENERATED",
                }
            )
        ],
        "submit_unattended_mission_result": [
            _result(
                {
                    "ok": True,
                    "mission_id": MISSION_ID,
                    "digest": DIGEST,
                    "readiness": "authoring_verified",
                }
            ),
            _result(
                {
                    "ok": True,
                    "mission_id": MISSION_ID,
                    "digest": DIGEST,
                    "readiness": "ready_for_pipeline_admission",
                    "state": "REJECTED",
                }
            ),
        ],
        "drive_candidate": [
            _result({"ok": True, "job_id": JOB_ID, "candidate_id": CANDIDATE_ID, "state": "queued"})
        ],
        "get_operator_job_progress": [_result(_job("running")), _result(_job("succeeded"))],
        "get_unattended_mission_progress": [
            _result(
                {
                    "ok": True,
                    "mission_id": MISSION_ID,
                    "digest": DIGEST,
                    "state": "REJECTED",
                    "native_pipeline_evidence_sha256": "e" * 64,
                }
            )
        ],
    }


def _config(**changes: object) -> MissionRunConfig:
    values: dict[str, object] = {
        "bundle": {
            "campaign": {
                "campaign_id": CAMPAIGN_ID,
                "limits": {"max_strategy_complexity_score": 2.0},
            },
            "strategy_design": {"schema_version": 1, "strategy_id": DESIGN_ID},
        },
        "authorization": {
            "mission_digest": None,
            "expires_at_utc": "2099-01-01T00:00:00Z",
            "allow_final_oos": True,
        },
        "design": {"schema_version": 1, "strategy_id": DESIGN_ID},
        "source": "// source",
        "design_id": DESIGN_ID,
        "candidate_id": CANDIDATE_ID,
        "bind_arguments": {"min_trades": 1, "staging_root": "C:/staging"},
        "profile": "profile.json",
        "drive_arguments": {"terminal_id": "research_01", "oos_spend_confirmed": True},
        "idempotency_prefix": "client-001",
        "max_polls": 2,
        "source_relpath": f"{DESIGN_ID}.mq5",
    }
    values.update(changes)
    return MissionRunConfig(**values)


@pytest.mark.parametrize(
    ("cross", "reason"),
    [
        ({"configured": True, "sources_checked": 6, "total_measured_count": 1,
          "matches": [{"path": "other.db", "prior_count": 1, "measured_count": 1}],
          "unverified_sources": []}, "other.db"),
        ({"configured": True, "sources_checked": 6, "total_measured_count": 0, "matches": [],
          "unverified_sources": [{"path": "old.db", "reason": "missing table"}]},
         "prior_family_unverified"),
    ],
)
def test_cross_source_prior_family_stops_before_authoring(cross, reason):
    replies = _success()
    payload = json.loads(replies["check_prior_attempts"][0].content[0].text)
    payload["cross_source"] = cross
    replies["check_prior_attempts"] = [_result(payload)]
    session = FakeSession(replies)
    with pytest.raises(MissionClientError, match=reason):
        asyncio.run(UnattendedMissionClient(session).run(_config()))
    assert "advance_research_request" not in [name for name, _ in session.calls]


def test_unverified_stop_names_confirmed_matches_too():
    replies = _success()
    payload = json.loads(replies["check_prior_attempts"][0].content[0].text)
    payload["cross_source"] = {
        "configured": True,
        "sources_checked": 1,
        "total_measured_count": 1,
        "matches": [{"path": "winner.db", "prior_count": 1, "measured_count": 1}],
        "unverified_sources": [{"path": "old.db", "reason": "missing table"}],
    }
    replies["check_prior_attempts"] = [_result(payload)]
    session = FakeSession(replies)
    with pytest.raises(MissionClientError) as caught:
        asyncio.run(UnattendedMissionClient(session).run(_config()))
    reason = str(caught.value.original_error)
    assert reason.startswith("prior_family_unverified:")
    assert "old.db" in reason
    assert "winner.db" in reason
    assert "advance_research_request" not in [name for name, _ in session.calls]


def test_current_measured_stop_names_match_with_five_unverified_sources():
    replies = _success()
    payload = json.loads(replies["check_prior_attempts"][0].content[0].text)
    payload["family_memory"]["measured_count"] = 1
    unverified = [{"path": f"online-mission-{i}.db", "reason": "unstable snapshot"}
                  for i in range(5)]
    payload["cross_source"] = {
        "configured": True, "sources_checked": 1, "total_measured_count": 1,
        "matches": [{"path": "qualified-history.db", "prior_count": 1, "measured_count": 1}],
        "unverified_sources": unverified,
    }
    replies["check_prior_attempts"] = [_result(payload)]
    with pytest.raises(MissionClientError, match="prior_family_unverified") as exc:
        asyncio.run(UnattendedMissionClient(FakeSession(replies)).run(_config()))
    reason = str(exc.value)
    assert "qualified-history.db" in reason
    assert sum(row["path"] in reason for row in unverified) == 4
    assert "1 more" in reason


def test_cross_source_allow_preserves_existing_authorization_behavior():
    replies = _success()
    payload = json.loads(replies["check_prior_attempts"][0].content[0].text)
    payload["cross_source"] = {
        "configured": True, "sources_checked": 6, "total_measured_count": 1,
        "matches": [{"path": "other.db", "prior_count": 1, "measured_count": 1}],
        "unverified_sources": [{"path": "old.db", "reason": "missing table"}],
    }
    replies["check_prior_attempts"] = [_result(payload)]
    session = FakeSession(replies)
    authorization = {"expires_at_utc": "2099-01-01T00:00:00Z", "prior_family_policy": "allow",
                     "prior_family_unverified_policy": "allow"}
    outcome = asyncio.run(
        UnattendedMissionClient(session).run(_config(authorization=authorization))
    )
    assert outcome["job_state"] == "succeeded"


@pytest.mark.parametrize("cross", [None, [], "bad", {
    "configured": True, "sources_checked": 6, "total_measured_count": False,
    "matches": [], "unverified_sources": [],
}, {"configured": True, "sources_checked": 6, "total_measured_count": "0",
    "matches": [], "unverified_sources": []}])
def test_invalid_cross_source_is_unverified(cross):
    replies = _success()
    payload = json.loads(replies["check_prior_attempts"][0].content[0].text)
    payload["cross_source"] = cross
    replies["check_prior_attempts"] = [_result(payload)]
    with pytest.raises(MissionClientError, match="prior_family_unverified"):
        asyncio.run(UnattendedMissionClient(FakeSession(replies)).run(_config()))


def test_external_measured_stop_limits_source_names():
    replies = _success()
    payload = json.loads(replies["check_prior_attempts"][0].content[0].text)
    payload["cross_source"] = {
        "configured": True, "sources_checked": 6, "total_measured_count": 6,
        "matches": [{"path": f"source-{i}.db", "prior_count": 1, "measured_count": 1}
                    for i in range(6)], "unverified_sources": [],
    }
    replies["check_prior_attempts"] = [_result(payload)]
    with pytest.raises(MissionClientError) as exc:
        asyncio.run(UnattendedMissionClient(FakeSession(replies)).run(_config()))
    reason = str(exc.value)
    assert all(f"source-{i}.db" in reason for i in range(5))
    assert "source-5.db" not in reason
    assert "and 1 more" in reason


def _prior_reply(cross, current_measured=0):
    replies = _success()
    payload = json.loads(replies["check_prior_attempts"][0].content[0].text)
    payload["family_memory"]["measured_count"] = current_measured
    payload["cross_source"] = cross
    replies["check_prior_attempts"] = [_result(payload)]
    return UnattendedMissionClient(FakeSession(replies))


def test_mixed_prior_stop_names_at_most_five_sources():
    matches = [{"path": f"measured-{i}.db", "prior_count": 1, "measured_count": 1}
               for i in range(5)]
    unverified = [{"path": f"unchecked-{i}.db", "reason": "missing"} for i in range(5)]
    client = _prior_reply({"configured": True, "sources_checked": 5,
                           "total_measured_count": 5, "matches": matches,
                           "unverified_sources": unverified})
    with pytest.raises(MissionClientError) as exc:
        asyncio.run(client.run(_config()))
    reason = str(exc.value)
    assert sum(row["path"] in reason for row in matches + unverified) <= 5
    assert "5 more" in reason


def test_current_measured_stop_names_external_registration_match():
    client = _prior_reply({"configured": True, "sources_checked": 1,
        "total_measured_count": 0, "matches": [{"path": "draft.db", "prior_count": 1,
        "measured_count": 0}], "unverified_sources": []}, current_measured=1)
    with pytest.raises(MissionClientError, match=r"draft\.db"):
        asyncio.run(client.run(_config()))


def test_missing_sources_checked_is_unverified():
    client = _prior_reply({"configured": True, "total_measured_count": 0,
                           "matches": [], "unverified_sources": []})
    with pytest.raises(MissionClientError, match="prior_family_unverified"):
        asyncio.run(client.run(_config()))


@pytest.mark.parametrize("checked", [-1, True, 0])
def test_invalid_sources_checked_is_unverified(checked):
    client = _prior_reply({"configured": True, "sources_checked": checked,
        "total_measured_count": 0, "matches": [{"path": "draft.db", "prior_count": 1,
        "measured_count": 0}], "unverified_sources": []})
    with pytest.raises(MissionClientError, match="prior_family_unverified"):
        asyncio.run(client.run(_config()))


def test_mixed_stop_limits_each_source_list():
    replies = _success()
    payload = json.loads(replies["check_prior_attempts"][0].content[0].text)
    payload["cross_source"] = {
        "configured": True, "sources_checked": 6, "total_measured_count": 6,
        "matches": [{"path": f"match-{i}", "prior_count": 1, "measured_count": 1}
                    for i in range(6)],
        "unverified_sources": [{"path": f"unknown-{i}", "reason": "missing"}
                               for i in range(6)],
    }
    replies["check_prior_attempts"] = [_result(payload)]
    with pytest.raises(MissionClientError) as exc:
        asyncio.run(UnattendedMissionClient(FakeSession(replies)).run(_config()))
    reason = str(exc.value)
    assert "match-5" not in reason and "unknown-5" not in reason
    assert "and 7 more" in reason


@pytest.mark.parametrize("field,value", [("total_measured_count", 0), ("matches", []),
                                        ("unverified_sources", [])])
def test_unconfigured_cross_source_has_no_evidence_fields(field, value):
    replies = _success()
    payload = json.loads(replies["check_prior_attempts"][0].content[0].text)
    payload["cross_source"] = {"configured": False, field: value}
    replies["check_prior_attempts"] = [_result(payload)]
    with pytest.raises(MissionClientError, match="prior_family_unverified"):
        asyncio.run(UnattendedMissionClient(FakeSession(replies)).run(_config()))


def test_current_only_stop_keeps_baseline_reason():
    replies = _success()
    payload = json.loads(replies["check_prior_attempts"][0].content[0].text)
    payload["family_memory"]["measured_count"] = 1
    replies["check_prior_attempts"] = [_result(payload)]
    with pytest.raises(MissionClientError) as exc:
        asyncio.run(UnattendedMissionClient(FakeSession(replies)).run(_config()))
    assert exc.value.original_error == "prior family requires allow"


@pytest.mark.parametrize("row", [
    {"path": 1, "prior_count": 1, "measured_count": 1},
    {"path": "source", "prior_count": True, "measured_count": 1},
    {"path": "source", "prior_count": 1, "measured_count": False},
])
def test_invalid_match_row_is_unverified(row):
    replies = _success()
    payload = json.loads(replies["check_prior_attempts"][0].content[0].text)
    payload["cross_source"] = {"configured": True, "sources_checked": 6, "total_measured_count": 1,
                               "matches": [row], "unverified_sources": []}
    replies["check_prior_attempts"] = [_result(payload)]
    with pytest.raises(MissionClientError, match="prior_family_unverified"):
        asyncio.run(UnattendedMissionClient(FakeSession(replies)).run(_config()))


def test_false_cross_source_cannot_claim_a_measured_match():
    replies = _success()
    payload = json.loads(replies["check_prior_attempts"][0].content[0].text)
    payload["cross_source"] = {"configured": False, "total_measured_count": 1}
    replies["check_prior_attempts"] = [_result(payload)]
    with pytest.raises(MissionClientError, match="prior_family_unverified"):
        asyncio.run(UnattendedMissionClient(FakeSession(replies)).run(_config()))


def test_malformed_unverified_cannot_hide_measured_match():
    replies = _success()
    payload = json.loads(replies["check_prior_attempts"][0].content[0].text)
    payload["cross_source"] = {"configured": True, "sources_checked": 6, "total_measured_count": 1,
        "matches": [{"path": "measured.db", "prior_count": 1, "measured_count": 1}],
        "unverified_sources": "invalid"}
    replies["check_prior_attempts"] = [_result(payload)]
    authorization = {"expires_at_utc": "2099-01-01T00:00:00Z",
                     "prior_family_unverified_policy": "allow"}
    with pytest.raises(MissionClientError, match="measured.db"):
        asyncio.run(UnattendedMissionClient(FakeSession(replies)).run(
            _config(authorization=authorization)))


def test_current_and_external_measured_family_names_external_source():
    replies = _success()
    payload = json.loads(replies["check_prior_attempts"][0].content[0].text)
    payload["family_memory"]["measured_count"] = 1
    payload["cross_source"] = {
        "configured": True, "sources_checked": 6, "total_measured_count": 1,
        "matches": [{"path": "copy.db", "prior_count": 1, "measured_count": 1}],
        "unverified_sources": [],
    }
    replies["check_prior_attempts"] = [_result(payload)]
    with pytest.raises(MissionClientError, match="copy.db"):
        asyncio.run(UnattendedMissionClient(FakeSession(replies)).run(_config()))


def test_unverified_allow_does_not_allow_measured_family():
    replies = _success()
    payload = json.loads(replies["check_prior_attempts"][0].content[0].text)
    payload["cross_source"] = {
        "configured": True, "sources_checked": 6, "total_measured_count": 1,
        "matches": [{"path": "other.db", "prior_count": 1, "measured_count": 1}],
        "unverified_sources": [{"path": "old.db", "reason": "missing"}],
    }
    replies["check_prior_attempts"] = [_result(payload)]
    session = FakeSession(replies)
    authorization = {"expires_at_utc": "2099-01-01T00:00:00Z",
                     "prior_family_unverified_policy": "allow"}
    with pytest.raises(MissionClientError, match="other.db"):
        asyncio.run(UnattendedMissionClient(session).run(_config(authorization=authorization)))
    assert "advance_research_request" not in [name for name, _ in session.calls]


def test_unverified_allow_without_measured_match_continues():
    replies = _success()
    payload = json.loads(replies["check_prior_attempts"][0].content[0].text)
    payload["cross_source"] = {
        "configured": True, "sources_checked": 6, "total_measured_count": 0, "matches": [],
        "unverified_sources": [{"path": "old.db", "reason": "missing"}],
    }
    replies["check_prior_attempts"] = [_result(payload)]
    authorization = {"expires_at_utc": "2099-01-01T00:00:00Z",
                     "prior_family_unverified_policy": "allow"}
    assert asyncio.run(UnattendedMissionClient(FakeSession(replies)).run(
        _config(authorization=authorization)
    ))["job_state"] == "succeeded"


async def _sleep(_: float) -> None:
    return None


def _run(session: FakeSession, **changes: object) -> dict[str, object]:
    client = UnattendedMissionClient(session, sleep_fn=_sleep)
    return asyncio.run(client.run(_config(**changes)))


def _args(session: FakeSession, tool: str) -> dict[str, object]:
    return next(arguments for name, arguments in session.calls if name == tool)


def _error(raised: pytest.ExceptionInfo[MissionClientError], stage: str, tool: str) -> None:
    assert (raised.value.stage, raised.value.tool) == (stage, tool)
    assert raised.value.events[-1]["event"] == "error"


@pytest.mark.parametrize(
    "changes",
    (
        {"bundle": {"campaign": {}}},
        {
            "bundle": {
                "campaign": {
                    "campaign_id": CAMPAIGN_ID,
                    "limits": {"max_strategy_complexity_score": 2.0},
                },
                "strategy_design": {"schema_version": 2},
            }
        },
        {"design_id": ""},
        {"candidate_id": ""},
        {"source": ""},
        {"profile": ""},
        {"idempotency_prefix": ""},
        {"source_relpath": "wrong.mq5"},
        {"source_relpath": "nested/source.mq5"},
        {"source_relpath": "nested\\source.mq5"},
        {"source_relpath": "."},
        {"source_relpath": ".."},
        {"authorization": {"expires_at_utc": "", "allow_final_oos": True}},
        {"authorization": {"expires_at_utc": "2099-01-01T00:00:00Z", "allow_final_oos": 1}},
        {"authorization": {"expires_at_utc": "2099-01-01T00:00:00Z", "allow_final_oos": None}},
        {
            "authorization": {
                "expires_at_utc": "2099-01-01T00:00:00Z",
                "allow_final_oos": True,
                "prior_family_policy": "other",
            }
        },
        {
            "authorization": {
                "expires_at_utc": "2099-01-01T00:00:00Z",
                "allow_final_oos": True,
                "mission_digest": "A" * 64,
            }
        },
        {"bind_arguments": {"min_trades": True, "staging_root": "C:/staging"}},
        {"bind_arguments": {"min_trades": 1}},
        {"drive_arguments": {"terminal_id": "research_01", "oos_spend_confirmed": 1}},
        {"drive_arguments": {"terminal_id": "research_01"}},
        {"expected_workspace_dir": ""},
    ),
)
def test_malformed_known_config_fails_before_any_session_call(changes: dict[str, object]) -> None:
    session = FakeSession(_success())

    with pytest.raises(MissionClientError) as raised:
        _run(session, **changes)

    _error(raised, "config", "run")
    assert not session.calls


@pytest.mark.parametrize(
    "authorization",
    (
        {"expires_at_utc": "2099-01-01T00:00:00Z", "allow_final_oos": True, "unknown": 1},
        {
            "mission_digest": "not-a-digest",
            "expires_at_utc": "2099-01-01T00:00:00Z",
            "allow_final_oos": True,
        },
        {"expires_at_utc": "", "allow_final_oos": True},
        {"expires_at_utc": "2099-01-01T00:00:00Z", "allow_final_oos": 1},
        {
            "expires_at_utc": "2099-01-01T00:00:00Z",
            "allow_final_oos": True,
            "prior_family_policy": "unknown",
        },
        {
            "expires_at_utc": "2099-01-01T00:00:00Z",
            "allow_final_oos": True,
            "prior_family_policy": None,
        },
        {
            "expires_at_utc": "2099-01-01T00:00:00Z",
            "allow_final_oos": True,
            "screening_policy": "unknown",
        },
        {
            "expires_at_utc": "2099-01-01T00:00:00Z",
            "allow_final_oos": True,
            "divergence_policy": "unknown",
        },
        {
            "expires_at_utc": "2099-01-01T00:00:00Z",
            "allow_final_oos": True,
            "retry_budget": True,
        },
        {
            "expires_at_utc": "2099-01-01T00:00:00Z",
            "allow_final_oos": True,
            "retry_budget": -1,
        },
        {
            "expires_at_utc": "2099-01-01T00:00:00Z",
            "allow_final_oos": True,
            "execution_budget": {"wall_clock_seconds": 1, "unknown": 1},
        },
        {
            "expires_at_utc": "2099-01-01T00:00:00Z",
            "allow_final_oos": True,
            "execution_budget": {},
        },
        {
            "expires_at_utc": "2099-01-01T00:00:00Z",
            "allow_final_oos": True,
            "execution_budget": {"wall_clock_seconds": 0},
        },
        {
            "expires_at_utc": "2099-01-01T00:00:00Z",
            "allow_final_oos": True,
            "execution_budget": {"wall_clock_seconds": float("inf")},
        },
        {
            "expires_at_utc": "2099-01-01T00:00:00Z",
            "allow_final_oos": True,
            "execution_budget": {"wall_clock_seconds": 1, "model1_dispatches": True},
        },
        {
            "expires_at_utc": "2099-01-01T00:00:00Z",
            "allow_final_oos": True,
            "execution_budget": {"wall_clock_seconds": 1, "model4_revalidation_dispatches": -1},
        },
        {
            "expires_at_utc": "2099-01-01T00:00:00Z",
            "allow_final_oos": True,
            "execution_budget": {"wall_clock_seconds": 1, "final_oos_dispatches": True},
        },
        {
            "expires_at_utc": "2099-01-01T00:00:00Z",
            "allow_final_oos": True,
            "execution_budget": {"wall_clock_seconds": 1, "drive_admissions": -1},
        },
        {
            "expires_at_utc": "2099-01-01T00:00:00Z",
            "allow_final_oos": True,
            "execution_budget": {"wall_clock_seconds": 1, "global_transient_retries": True},
        },
    ),
)
def test_authorization_contract_errors_fail_before_preview(
    authorization: dict[str, object],
) -> None:
    session = FakeSession(_success())

    with pytest.raises(MissionClientError) as raised:
        _run(session, authorization=authorization)

    _error(raised, "config", "run")
    assert not session.calls


@pytest.mark.parametrize("digest", (None, pytest.param("omitted", id="omitted")))
def test_authorization_omits_final_oos_to_use_model_default(digest: str | None) -> None:
    session = FakeSession(_success())
    authorization: dict[str, object] = {"expires_at_utc": "2099-01-01T00:00:00Z"}
    if digest != "omitted":
        authorization["mission_digest"] = digest

    _run(session, authorization=authorization)

    assert _args(session, "authorize_unattended_mission")["authorization"] == {
        **authorization,
        "mission_digest": DIGEST,
    }


def test_authorization_accepts_all_declared_policy_and_budget_fields() -> None:
    session = FakeSession(_success())
    authorization = {
        "mission_digest": None,
        "expires_at_utc": "2099-01-01T00:00:00Z",
        "allow_final_oos": True,
        "prior_family_policy": "allow",
        "screening_policy": "continue",
        "divergence_policy": "reject",
        "retry_budget": 0,
        "execution_budget": {
            "model1_dispatches": 0,
            "model4_revalidation_dispatches": 0,
            "true_walk_forward_model4_dispatches": 12,
            "final_oos_dispatches": 0,
            "drive_admissions": 0,
            "global_transient_retries": 0,
            "wall_clock_seconds": 1.0,
        },
    }

    _run(session, authorization=authorization)

    assert _args(session, "authorize_unattended_mission")["authorization"] == {
        **authorization,
        "mission_digest": DIGEST,
    }


@pytest.mark.parametrize("source_relpath", ("C:evil.mq5", "C:\\evil.mq5", "file.mq5:stream"))
def test_drive_qualified_or_ads_source_relpaths_fail_before_preview(source_relpath: str) -> None:
    session = FakeSession(_success())

    with pytest.raises(MissionClientError) as raised:
        _run(session, source_relpath=source_relpath)

    _error(raised, "config", "run")
    assert not session.calls


def test_happy_path_uses_exact_mission_bound_arguments_and_hashes() -> None:
    session = FakeSession(_success())
    outcome = _run(session)
    names = [name for name, _ in session.calls]
    assert names.index("advance_research_request") < names.index("register_strategy_design")
    assert names.index("register_strategy_design") < names.index("write_project_file")
    assert names.index("write_project_file") < names.index("compile_project")
    assert names.index("compile_project") < names.index("run_static_checks")
    assert names.index("run_static_checks") < names.index("run_smoke")
    assert names.index("run_smoke") < names.index("run_semantic")
    assert names.index("run_semantic") < names.index("freeze_and_mint")
    assert _args(session, "run_smoke") == {
        "design_id": DESIGN_ID,
        "mission_id": MISSION_ID,
        "idempotency_key": "client-001:smoke",
    }
    assert _args(session, "run_semantic") == {
        "design_id": DESIGN_ID,
        "mission_id": MISSION_ID,
        "idempotency_key": "client-001:semantic",
    }
    assert _args(session, "freeze_and_mint") == {
        "campaign_id": CAMPAIGN_ID,
        "design_id": DESIGN_ID,
        "candidate_id": CANDIDATE_ID,
        "mission_id": MISSION_ID,
        "idempotency_key": "client-001:mint",
    }
    submissions = [
        args for name, args in session.calls if name == "submit_unattended_mission_result"
    ]
    author_inputs = outcome["author_hash_inputs"]
    pipeline_inputs = outcome["pipeline_hash_inputs"]
    assert submissions[0]["result_sha256"] == hashlib.sha256(
        author_inputs["result_text"].encode("utf-8")
    ).hexdigest()
    assert submissions[1]["result_sha256"] == hashlib.sha256(
        pipeline_inputs["result_text"].encode("utf-8")
    ).hexdigest()
    assert outcome["job_state"] == "succeeded"


@pytest.mark.parametrize(
    "protected",
    ("campaign_id", "candidate_id", "design_id", "mission_id", "profile", "idempotency_key"),
)
def test_bind_arguments_reject_protected_keys(protected: str) -> None:
    session = FakeSession(_success())
    with pytest.raises(MissionClientError) as raised:
        _run(session, bind_arguments={protected: "override"})
    _error(raised, "config", "run")
    assert not session.calls


@pytest.mark.parametrize(
    "protected",
    ("campaign_id", "candidate_id", "design_id", "mission_id", "profile", "idempotency_key"),
)
def test_drive_arguments_reject_protected_keys(protected: str) -> None:
    session = FakeSession(_success())
    with pytest.raises(MissionClientError) as raised:
        _run(session, drive_arguments={protected: "override"})
    _error(raised, "config", "run")
    assert not session.calls


@pytest.mark.parametrize("state", ("succeeded", "failed", "refused", "lost"))
def test_every_terminal_job_state_reaches_native_submission(state: str) -> None:
    replies = _success()
    replies["get_operator_job_progress"] = [_result(_job(state))]
    session = FakeSession(replies)
    outcome = _run(session)
    assert outcome["job_state"] == state
    assert "get_unattended_mission_progress" in [name for name, _ in session.calls]


def test_workspace_dir_normalizes_slashes_and_register_must_be_drafted() -> None:
    session = FakeSession(_success())
    _run(session, expected_workspace_dir="C:\\workspace\\client\\")
    replies = _success()
    registered = json.loads(replies["register_strategy_design"][0].content[0].text)
    registered["status"] = "GENERATED"
    replies["register_strategy_design"] = [_result(registered)]
    with pytest.raises(MissionClientError) as raised:
        _run(FakeSession(replies))
    _error(raised, "register", "register_strategy_design")


@pytest.mark.parametrize("payload", ({"ok": False}, {"ok": "yes"}))
def test_transport_application_errors_remain_fail_closed(payload: dict[str, object]) -> None:
    replies = _success()
    replies["preview_unattended_mission"] = [_result(payload)]
    with pytest.raises(MissionClientError) as raised:
        _run(FakeSession(replies))
    _error(raised, "preview", "preview_unattended_mission")


def test_preview_pending_and_progress_identity_mismatches_stop() -> None:
    replies = _success()
    preview = json.loads(replies["preview_unattended_mission"][0].content[0].text)
    preview["state"] = "OTHER"
    replies["preview_unattended_mission"] = [_result(preview)]
    with pytest.raises(MissionClientError) as raised:
        _run(FakeSession(replies))
    _error(raised, "preview", "preview_unattended_mission")
    replies = _success()
    replies["pull_unattended_mission_action"] = [_result({"ok": True, "pending": None})]
    with pytest.raises(MissionClientError) as raised:
        _run(FakeSession(replies))
    _error(raised, "pull_author", "pull_unattended_mission_action")


@pytest.mark.parametrize(
    ("submission", "field", "value", "stage"),
    (
        (0, "mission_id", "other", "submit_author"),
        (0, "digest", "f" * 64, "submit_author"),
        (0, "readiness", "wrong", "submit_author"),
        (1, "mission_id", "other", "submit_pipeline"),
        (1, "digest", "f" * 64, "submit_pipeline"),
        (1, "readiness", "wrong", "submit_pipeline"),
    ),
)
def test_submission_identity_mismatches_preserve_submission_stage_and_payload(
    submission: int, field: str, value: str, stage: str
) -> None:
    replies = _success()
    payload = json.loads(replies["submit_unattended_mission_result"][submission].content[0].text)
    payload[field] = value
    replies["submit_unattended_mission_result"][submission] = _result(payload)

    with pytest.raises(MissionClientError) as raised:
        _run(FakeSession(replies))

    _error(raised, stage, "submit_unattended_mission_result")
    assert raised.value.original_payload == {
        "field": field,
        "expected": (
            MISSION_ID if field == "mission_id" else DIGEST if field == "digest" else
            "authoring_verified" if submission == 0 else "ready_for_pipeline_admission"
        ),
        "observed": value,
    }


def test_hashes_bind_exact_provider_text_and_deterministic_author_evidence_document() -> None:
    session = FakeSession(_success())
    outcome = _run(session)
    submissions = [
        arguments
        for name, arguments in session.calls
        if name == "submit_unattended_mission_result"
    ]
    author_inputs = outcome["author_hash_inputs"]
    pipeline_inputs = outcome["pipeline_hash_inputs"]

    assert author_inputs["result_text"] == session.result_texts["freeze_and_mint"][0]
    assert pipeline_inputs["result_text"] == session.result_texts["get_operator_job_progress"][-1]
    assert submissions[0]["result_sha256"] == hashlib.sha256(
        author_inputs["result_text"].encode("utf-8")
    ).hexdigest()
    assert submissions[0]["evidence_sha256"] == hashlib.sha256(
        author_inputs["evidence_document"].encode("utf-8")
    ).hexdigest()
    assert submissions[1]["result_sha256"] == hashlib.sha256(
        pipeline_inputs["result_text"].encode("utf-8")
    ).hexdigest()
    assert author_inputs["evidence_document"] == json.dumps(
        [
            {"stage": stage, "response_text": session.result_texts[tool][0]}
            for stage, tool in (
                ("write", "write_project_file"),
                ("compile", "compile_project"),
                ("static", "run_static_checks"),
                ("smoke", "run_smoke"),
                ("semantic", "run_semantic"),
                ("mint", "freeze_and_mint"),
            )
        ],
        ensure_ascii=False,
        separators=(",", ":"),
    )


def test_unknown_library_input_preserves_existing_diagnostic() -> None:
    changes = _library_changes()
    changes["library_declaration"]["requested_inputs"] = {"Unknown": 10}
    session = FakeSession(_success())
    with pytest.raises(MissionClientError) as raised:
        _run(session, **changes)
    assert str(raised.value) == (
        "config/run: library inputs must exactly match target design inputs"
    )
    assert session.calls == []


def _library_changes() -> dict[str, object]:
    design = {
        "schema_version": 2,
        "strategy_id": "20260101-eurusd-h1-client-design-001",
        "market": {"symbol": "EURUSD", "timeframe": "H1"},
        "declared_directions": ["long"],
        "parameters": [],
    }
    bundle = {
        "campaign": {
            "campaign_id": CAMPAIGN_ID,
            "execution_profile_id": 7,
            "train_start_utc": "2020-01-01T00:00:00Z",
            "oos_end_utc": "2023-01-01T00:00:00Z",
            "limits": {"max_strategy_complexity_score": 2.0},
        },
        "strategy_design": design,
        "strategy_request": {"reference_capital": 10_000.0},
    }
    return {
        "bundle": bundle,
        "design": design,
        "source": "",
        "source_relpath": "",
        "source_mode": "library",
        "library_declaration": {
            "version_id": "version-immutable-001",
            "expected_manifest_sha256": "c" * 64,
            "symbol": "EURUSD",
            "timeframe": "H1",
            "direction": "LONG",
            "profile_id": 7,
            "requested_capital": 10_000.0,
            "requested_inputs": {},
            "evaluation_windows": [["2020-01-01T00:00:00Z", "2021-01-01T00:00:00Z"]],
        },
    }


@pytest.mark.parametrize("requested", [{"FastPeriod": 10}, {"FastPeriod": 10, "FixedPeriod": 20}])
def test_library_mode_materializes_after_drafted_registration_without_source_write(
    requested,
) -> None:
    replies = _success()
    replies.pop("write_project_file")
    replies["freeze_and_mint"] = [
        _result({
            "ok": True,
            "design_id": DESIGN_ID,
            "candidate_id": CANDIDATE_ID,
            "candidate_state": "GENERATED",
            "publication": {
                "status": "linked",
                "design_id": DESIGN_ID,
                "candidate_id": CANDIDATE_ID,
                "version_id": "version-immutable-001",
                "manifest_sha256": "c" * 64,
                "evaluation_link_id": f"reuse-{DESIGN_ID}-candidate-{CANDIDATE_ID}",
            },
        })
    ]
    replies["materialize_strategy_version"] = [
        _result({
            "ok": True,
            "status": "ok",
            "outcome": "materialized",
            "version_id": "version-immutable-001",
            "manifest_sha256": "c" * 64,
            "campaign_id": CAMPAIGN_ID,
            "design_id": DESIGN_ID,
            "relpath": f"{DESIGN_ID}.mq5",
            "target_strategy_id": DESIGN_ID,
            "target_strategy_version": 1,
            "target_magic_number": 987654,
            "bytes_written": 10,
            "source_sha256": "d" * 64,
            "library_strategy_id": "library-strategy-001",
            "evaluation_link_id": f"reuse-{DESIGN_ID}",
        })
    ]
    # Library target strategy_id is bound to the already registered design ID.
    changes = _library_changes()
    changes["design"]["strategy_id"] = DESIGN_ID  # type: ignore[index]
    changes["design"]["parameters"] = [
        {"name": "FastPeriod", "default": 10, "minimum": 1, "maximum": 50},
        {"name": "FixedPeriod", "default": 20, "minimum": 1, "maximum": 50},
    ]
    changes["library_declaration"]["requested_inputs"] = requested
    changes["bundle"]["strategy_design"] = changes["design"]  # type: ignore[index]
    session = FakeSession(replies)

    outcome = _run(session, **changes)

    names = [name for name, _ in session.calls]
    assert names.index("register_strategy_design") < names.index("materialize_strategy_version")
    assert names.index("materialize_strategy_version") < names.index("compile_project")
    assert "write_project_file" not in names
    assert "generate_strategy" not in names
    assert "create_campaign" not in names
    assert all(name in names for name in (
        "compile_project", "run_smoke", "run_semantic", "freeze_and_mint",
    ))
    assert _args(session, "materialize_strategy_version")["requested_inputs"] == requested
    mint = json.loads(session.result_texts["freeze_and_mint"][0])
    assert mint["publication"]["status"] == "linked"
    assert mint["publication"]["version_id"] == changes["library_declaration"]["version_id"]
    assert _args(session, "materialize_strategy_version") == {
        **changes["library_declaration"],
        "design_id": DESIGN_ID,
        "campaign_id": CAMPAIGN_ID,
    }
    evidence = json.loads(outcome["author_hash_inputs"]["evidence_document"])
    assert evidence[0]["stage"] == "materialize"
    assert evidence[0]["response_text"] == session.result_texts[
        "materialize_strategy_version"
    ][0]


def test_library_mode_failed_or_unlinked_mint_stops_before_author_submission_or_drive() -> None:
    for publication in (
        {"status": "failed"},
        {"status": "published", "version_id": "version-immutable-001"},
        None,
    ):
        replies = _success()
        replies.pop("write_project_file")
        replies["materialize_strategy_version"] = [
            _result({
                "ok": True,
                "status": "ok",
                "outcome": "materialized",
                "version_id": "version-immutable-001",
                "manifest_sha256": "c" * 64,
                "campaign_id": CAMPAIGN_ID,
                "design_id": DESIGN_ID,
                "relpath": f"{DESIGN_ID}.mq5",
                "target_strategy_id": DESIGN_ID,
                "target_strategy_version": 1,
                "target_magic_number": 987654,
                "bytes_written": 10,
                "source_sha256": "d" * 64,
                "library_strategy_id": "library-strategy-001",
                "evaluation_link_id": f"reuse-{DESIGN_ID}",
            })
        ]
        replies["freeze_and_mint"] = [
            _result({
                "ok": True,
                "design_id": DESIGN_ID,
                "candidate_id": CANDIDATE_ID,
                "candidate_state": "GENERATED",
                "publication": publication,
            })
        ]
        changes = _library_changes()
        changes["design"]["strategy_id"] = DESIGN_ID  # type: ignore[index]
        changes["bundle"]["strategy_design"] = changes["design"]  # type: ignore[index]
        session = FakeSession(replies)

        with pytest.raises(MissionClientError) as raised:
            _run(session, **changes)

        _error(raised, "mint", "freeze_and_mint")
        names = [name for name, _ in session.calls]
        assert "drive_candidate" not in names
        assert "submit_unattended_mission_result" not in names


def test_library_materialization_identity_failure_stops_before_compile() -> None:
    replies = _success()
    replies.pop("write_project_file")
    replies["materialize_strategy_version"] = [
        _result({"ok": True, "outcome": "materialized", "manifest_sha256": "f" * 64})
    ]
    changes = _library_changes()
    changes["design"]["strategy_id"] = DESIGN_ID  # type: ignore[index]
    changes["bundle"]["strategy_design"] = changes["design"]  # type: ignore[index]
    session = FakeSession(replies)

    with pytest.raises(MissionClientError) as raised:
        _run(session, **changes)

    _error(raised, "materialize", "materialize_strategy_version")
    assert "compile_project" not in [name for name, _ in session.calls]
    assert "write_project_file" not in [name for name, _ in session.calls]


@pytest.mark.parametrize("requested", [{"FastPeriod": 10}, {"FastPeriod": 10, "FixedPeriod": 20}])
def test_library_input_subset_is_forwarded_without_synthesizing_defaults(requested) -> None:
    changes = _library_changes()
    changes["design"]["parameters"] = [
        {"name": "FastPeriod", "default": 10, "minimum": 1, "maximum": 50},
        {"name": "FixedPeriod", "default": 20, "minimum": 1, "maximum": 50},
    ]
    changes["library_declaration"]["requested_inputs"] = requested
    replies = _success()
    replies["materialize_strategy_version"] = [_result({"ok": False, "error": "native refusal"})]
    session = FakeSession(replies)
    with pytest.raises(MissionClientError) as raised:
        _run(session, **changes)
    _error(raised, "materialize", "materialize_strategy_version")
    assert _args(session, "materialize_strategy_version")["requested_inputs"] == requested
    names = [name for name, _ in session.calls]
    assert not set(names) & {
        "write_project_file", "compile_project", "freeze_and_mint", "drive_candidate",
    }


@pytest.mark.parametrize("inputs", [{"Unknown": 10}, {"FastPeriod": True}, {"FastPeriod": 51}])
def test_library_requested_inputs_reject_unknown_or_invalid_values(inputs) -> None:
    changes = _library_changes()
    changes["design"]["parameters"] = [
        {"name": "FastPeriod", "default": 10, "minimum": 1, "maximum": 50},
    ]
    changes["library_declaration"]["requested_inputs"] = inputs
    session = FakeSession(_success())
    with pytest.raises(MissionClientError) as raised:
        _run(session, **changes)
    _error(raised, "config", "run")
    assert not session.calls


def test_library_declaration_must_match_bundle_before_preview() -> None:
    changes = _library_changes()
    changes["library_declaration"]["profile_id"] = 8  # type: ignore[index]
    session = FakeSession(_success())

    with pytest.raises(MissionClientError) as raised:
        _run(session, **changes)

    _error(raised, "config", "run")
    assert not session.calls


def test_write_receipt_and_mission_digest_are_required() -> None:
    replies = _success()
    replies["write_project_file"] = [_result({"ok": True, "relpath": "wrong", "bytes_written": 9})]
    with pytest.raises(MissionClientError) as raised:
        _run(FakeSession(replies))
    _error(raised, "write", "write_project_file")
    replies = _success()
    progress = json.loads(replies["get_unattended_mission_progress"][0].content[0].text)
    progress["digest"] = "other"
    replies["get_unattended_mission_progress"] = [_result(progress)]
    with pytest.raises(MissionClientError) as raised:
        _run(FakeSession(replies))
    _error(raised, "mission_progress", "get_unattended_mission_progress")
