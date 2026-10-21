"""Bounded registered precompiler continuation; external calls are simulated."""

import asyncio
import hashlib
import json
from copy import deepcopy
from dataclasses import replace

import pytest

from rtb.flow.models import StrategyDesign
from rtb.mcp.unattended_client import MissionClientError, UnattendedMissionClient
from tests.test_mcp_authoring import _design_payload
from tests.test_unattended_mission_client import (
    DESIGN_ID,
    REQUEST_ID,
    FakeSession,
    _config,
    _result,
    _success,
)


def _resume():
    source = "// approved\r\n// source\r\n"
    design = _design_payload(DESIGN_ID)
    config = _config()
    config = replace(config, design=design,
                     bundle={**config.bundle, "strategy_design": design}, source=source,
                     source_sha256=hashlib.sha256(source.encode()).hexdigest(),
                     resume_existing_registration=True)
    replies = _success()
    # A prior pull_author commits ACTIVE; replay returns the full native projection.
    admitted = json.loads(replies["authorize_unattended_mission"][0].content[0].text)
    admitted["mission"]["state"] = "ACTIVE"
    replies["authorize_unattended_mission"] = [_result(admitted)]
    request = {"request_id": REQUEST_ID, "campaign_id": 1, "stage": "READY_FOR_AUTHORING",
               "design_id": DESIGN_ID,
               "design": StrategyDesign.model_validate(design).model_dump(mode="json")}
    assert request["design"] != design  # Native projection retains omitted defaults.
    replies["get_research_request"] = [_result({"ok": True, "request": request})]
    replies["list_project_files"] = [_result({"ok": True, "files": [
        "Include/RTB/StrategyContext.mqh", "Experts/old.mq5",
    ]})]
    snapshot = {"ok": True, "content": source.replace("\r\n", "\n"),
                "source_sha256": config.source_sha256}
    replies["read_project_file"] = [_result({**snapshot, "relpath": path}) for path in (
        "Experts/old.mq5", f"Experts/{DESIGN_ID}.mq5",
    )]
    replies["write_project_file"] = [_result({"ok": True, "relpath": config.source_relpath,
                                              "bytes_written": len(source.encode())})]
    return config, replies


@pytest.mark.parametrize("state", ["AUTHORIZED", "ACTIVE"])
def test_resume_skips_only_registration_and_proves_both_snapshots(state):
    config, replies = _resume()
    admitted = json.loads(replies["authorize_unattended_mission"][0].content[0].text)
    admitted["mission"]["state"] = state
    replies["authorize_unattended_mission"] = [_result(admitted)]
    session = FakeSession(replies)
    asyncio.run(UnattendedMissionClient(session).run(config))
    names = [name for name, _ in session.calls]
    assert "register_strategy_design" not in names
    assert names.index("get_research_request") < names.index("write_project_file")
    assert names.index("write_project_file") < names.index("compile_project")
    reads = [args for name, args in session.calls if name == "read_project_file"]
    assert reads == [{"design_id": DESIGN_ID, "relpath": path, "include_sha256": True}
                     for path in ("Experts/old.mq5", f"Experts/{DESIGN_ID}.mq5")]
    assert dict(session.calls)["get_research_request"] == {
        "campaign_id": 1, "request_id": REQUEST_ID,
    }
    assert dict(session.calls)["write_project_file"]["content"] == config.source
    for tool in ("run_static_checks", "run_smoke", "run_semantic", "freeze_and_mint",
                 "submit_unattended_mission_result", "drive_candidate"):
        assert tool in names


@pytest.mark.parametrize("path,value", [
    (("behavior",), "Different entry logic"),
    (("risk", "risk_per_trade"), 50.0),
    (("parameters", 0, "default"), 11),
    (("acceptance_examples", 0, "expected_exit"), True),
    (("schema_version",), 2),
    (("declared_directions",), ["short"]),
    (("execution", "max_continuous_exposure_bars"), 5),
    (("unknown_kernel_field",), "1.0"),
])
@pytest.mark.parametrize("side", ["native", "frozen"])
def test_resume_refuses_design_changes_before_source_write(path, value, side):
    config, replies = _resume()
    payload = json.loads(replies["get_research_request"][0].content[0].text)
    design = deepcopy(payload["request"]["design"] if side == "native" else config.design)
    target = design
    for key in path[:-1]:
        target = target[key]
    target[path[-1]] = value
    if side == "native":
        payload["request"]["design"] = design
        replies["get_research_request"] = [_result(payload)]
    else:
        config = replace(config, design=design,
                         bundle={**config.bundle, "strategy_design": design})
    session = FakeSession(replies)
    with pytest.raises(MissionClientError):
        asyncio.run(UnattendedMissionClient(session).run(config))
    names = [name for name, _ in session.calls]
    assert "write_project_file" not in names
    assert "compile_project" not in names


@pytest.mark.parametrize("field,value,resume", [
    ("state", "ACTIVE", False),
    *[("state", state, True) for state in
      ("EXPIRED", "REVOKED", "REJECTED", "DONE", "unknown", None)],
    ("readiness", "authoring_verified", True), ("digest", "wrong", True),
    ("campaign_id", "wrong", True), ("request_id", None, True),
])
def test_admission_refuses_before_bind(field, value, resume):
    config, replies = _resume()
    config = replace(config, resume_existing_registration=resume)
    admitted = json.loads(replies["authorize_unattended_mission"][0].content[0].text)
    target = admitted if field in {"campaign_id", "request_id"} else admitted["mission"]
    target[field] = value
    replies["authorize_unattended_mission"] = [_result(admitted)]
    session = FakeSession(replies)
    with pytest.raises(MissionClientError):
        asyncio.run(UnattendedMissionClient(session).run(config))
    assert [name for name, _ in session.calls] == [
        "preview_unattended_mission", "authorize_unattended_mission",
    ]


@pytest.mark.parametrize("fault", [
    "request_id", "campaign_id", "design_id", "stage", "design", "hash", "content",
    "missing_hash", "missing_file", "canonical", "ex5", "multiple", "unreadable",
    "postwrite_hash", "flag", "missing_digest", "bad_digest", "library", "spec_digest",
    "missing_content", "missing_relpath", "wrong_relpath", "malformed_hash",
    "canonical_case", "ex5_case",
])
def test_resume_refuses_unproven_state(fault):
    config, replies = _resume()
    request = deepcopy(replies["get_research_request"][0])
    payload = json.loads(request.content[0].text)
    if fault in {"request_id", "campaign_id", "design_id", "stage", "design"}:
        payload["request"][fault] = {} if fault == "design" else "wrong"
        replies["get_research_request"] = [_result(payload)]
    elif fault in {"hash", "content", "missing_hash", "postwrite_hash",
                   "missing_content", "missing_relpath", "wrong_relpath", "malformed_hash"}:
        index = 1 if fault == "postwrite_hash" else 0
        proof = json.loads(replies["read_project_file"][index].content[0].text)
        if fault.startswith("missing_"):
            proof.pop({"missing_hash": "source_sha256", "missing_content": "content",
                       "missing_relpath": "relpath"}[fault])
        elif fault == "wrong_relpath":
            proof["relpath"] = "Experts/other.mq5"
        elif fault == "malformed_hash":
            proof["source_sha256"] = [config.source_sha256]
        else:
            proof["content" if fault == "content" else "source_sha256"] = "wrong"
        replies["read_project_file"][index] = _result(proof)
    elif fault in {"missing_file", "canonical", "ex5", "multiple",
                   "canonical_case", "ex5_case"}:
        files = ["Experts/old.mq5"]
        if fault == "missing_file":
            files = []
        else:
            files.append({"canonical": f"Experts/{DESIGN_ID}.mq5", "ex5": "old.EX5",
                          "multiple": "Experts/second.mq5",
                          "canonical_case": f"EXPERTS/{DESIGN_ID.upper()}.MQ5",
                          "ex5_case": "Experts/old.eX5"}[fault])
        replies["list_project_files"] = [_result({"ok": True, "files": files})]
    elif fault == "unreadable":
        replies["read_project_file"] = [_result({"ok": False, "error": "unreadable"})]
    elif fault == "spec_digest":
        config = replace(config, bundle={**config.bundle, "campaign": {
            **config.bundle["campaign"], "spec": {"source_sha256": "f" * 64},
        }})
    else:
        field, value = {"flag": ("resume_existing_registration", 1),
                        "missing_digest": ("source_sha256", None),
                        "bad_digest": ("source_sha256", "f" * 64),
                        "library": ("source_mode", "library")}[fault]
        config = replace(config, **{field: value})
    session = FakeSession(replies)
    with pytest.raises(MissionClientError):
        asyncio.run(UnattendedMissionClient(session).run(config))
    names = [name for name, _ in session.calls]
    assert "compile_project" not in names
    assert "register_strategy_design" not in names
    if fault != "postwrite_hash":
        assert "write_project_file" not in names
    assert "run_smoke" not in names
