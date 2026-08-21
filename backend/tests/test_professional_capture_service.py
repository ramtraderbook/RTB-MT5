"""Controlled seams for the sanctioned professional profile bootstrap caller."""

from __future__ import annotations

import hashlib
import json

from rtb.doctor import professional_capture as service
from rtb.orchestrator.bootstrap import load_pipeline_configs
from rtb.owned_process import OwnedProcessLauncher
from rtb.registry import Mode, TerminalConfig
from rtb.storage import db
from tests.test_api_campaign_create import (
    _LIMITS,
    _ROBUSTNESS_CONFIG,
    _professional_profile_values,
)


def _seed_product_profile(conn) -> int:
    values = _professional_profile_values()
    captured_at = "2026-08-21T00:00:00Z"
    payload = {
        name: {
            "value": value,
            "source_kind": (
                "observed"
                if name not in {
                    "model",
                    "deposit",
                    "tester_agent",
                    "commission_per_lot",
                    "slippage_points",
                    "sessions",
                    "timezone",
                }
                else "declared"
            ),
            "source_identity": (
                "research_01"
                if name not in {
                    "model",
                    "deposit",
                    "tester_agent",
                    "commission_per_lot",
                    "slippage_points",
                    "sessions",
                    "timezone",
                }
                else "professional-capture"
            ),
            "captured_at": captured_at,
            "verification": "verified",
        }
        for name, value in values.items()
    }
    profile_json = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    cursor = conn.execute(
        "INSERT INTO tester_execution_profiles VALUES (NULL,2,4,?,?,?)",
        (profile_json, hashlib.sha256(profile_json.encode()).hexdigest(), captured_at),
    )
    conn.executemany(
        "INSERT INTO execution_profile_fields VALUES (?,?,?,?,?,?,?)",
        [
            (
                cursor.lastrowid,
                name,
                json.dumps(field["value"], separators=(",", ":")),
                field["source_kind"],
                field["source_identity"],
                field["captured_at"],
                field["verification"],
            )
            for name, field in payload.items()
        ],
    )
    return cursor.lastrowid


def test_sanctioned_capture_service_closes_the_missing_product_caller(
    monkeypatch,
) -> None:
    """Injected MT5 seam: proves product orchestration and atomic final binding."""
    monkeypatch.setenv("RTB_PROFESSIONAL_EVIDENCE_KEY", "ab" * 32)
    conn = db.connect(":memory:")
    profile_id = _seed_product_profile(conn)
    callback_seen = False

    def fake_capture(connection, _terminal, _declarations, **kwargs):
        nonlocal callback_seen
        assert not connection.in_transaction
        callback_seen = callable(kwargs["post_observation_dataset_snapshot"])
        return profile_id

    monkeypatch.setattr(service, "capture_profile", fake_capture)
    request = service.ProfessionalCampaignRequest(
        "20260821-professional-bootstrap",
        {"strategy": "bootstrap"},
        _LIMITS,
        "2020-01-01T00:00:00Z",
        "2021-01-01T00:00:00Z",
        "2021-01-01T00:00:00Z",
        "2021-06-01T00:00:00Z",
        "2021-06-01T00:00:00Z",
        "2022-01-01T00:00:00Z",
        "EURUSD",
        "H1",
    )
    configs = load_pipeline_configs(
        {
            **_ROBUSTNESS_CONFIG,
            "smoke": {"window_days": 30, "min_smoke_trades": 1},
        }
    )
    terminal = TerminalConfig(
        id="research_01",
        path="C:/MT5/Research-01/terminal64.exe",
        mode=Mode.RESEARCH,
        installed=True,
    )

    result = service.capture_professional_campaign(
        conn,
        terminal,
        request,
        {
            "symbol": "EURUSD",
            "base_symbol": "EURUSD",
            "model": 4,
        },
        configs,
        launcher=OwnedProcessLauncher(),
    )

    assert callback_seen
    assert result.profile_id == profile_id
    assert result.campaign_id == 1
    assert result.public_campaign_id == "20260821-professional-bootstrap"
    assert conn.execute(
        "SELECT profile_id FROM campaign_execution_profiles WHERE campaign_id=?",
        (result.campaign_id,),
    ).fetchone() == (profile_id,)
    assert conn.execute(
        "SELECT config_json FROM campaign_true_walk_forward_configs WHERE campaign_id=?",
        (result.campaign_id,),
    ).fetchone() == (configs.true_walk_forward.canonical_json(),)
