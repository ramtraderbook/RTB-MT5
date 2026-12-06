"""Controlled seams for the sanctioned professional profile bootstrap caller."""

from __future__ import annotations

import dataclasses
import hashlib
import json
from datetime import datetime, timedelta

import pytest

from rtb.doctor import professional_capture as service
from rtb.orchestrator.bootstrap import load_pipeline_configs
from rtb.owned_process import OwnedProcessLauncher
from rtb.real_tick_admission import RealTickAdmissionError, require_real_tick_admission
from rtb.registry import Mode, TerminalConfig
from rtb.storage import db
from rtb.storage.campaigns import CampaignRepository, CampaignRobustnessConfigRepository
from rtb.storage.oos_promotion import OOSPromotionPolicyRepository
from rtb.tester.errors import TickDataError
from rtb.tester.professional_profile import symbol_contract_sha256
from rtb.tester.profile_probe import CaptureBlocked
from rtb.tester.tickdata import (
    CoverageChunk,
    CoverageWindow,
    EvaluationDatasetManifestV3,
    MinuteRange,
    RealTickCoverage,
    canonical_evaluation_manifest_json,
    parse_evaluation_dataset_manifest,
)
from tests.cost_stress_fixtures import TEST_NATIVE_COST_FACTS
from tests.test_api_campaign_create import (
    _LIMITS,
    _ROBUSTNESS_CONFIG,
    _professional_profile_values,
)


@pytest.fixture(autouse=True)
def _isolated_capture_inventory(monkeypatch: pytest.MonkeyPatch) -> None:
    real_available = service.require_profile_capture_available
    monkeypatch.setattr(
        service,
        "require_profile_capture_available",
        lambda conn, terminal, **kwargs: real_available(
            conn, terminal, inventory=lambda: (), **kwargs
        ),
    )


def _seed_product_profile(
    conn, *, complete: bool = True, v3: bool = True, symbol: str = "EURUSD"
) -> int:
    values = _professional_profile_values(native_cost_facts=TEST_NATIVE_COST_FACTS)
    values["symbol"] = symbol
    manifest = parse_evaluation_dataset_manifest(str(values["dataset_snapshot_json"]))
    if v3:
        contract_sha256 = symbol_contract_sha256(
            name=symbol,
            digits=int(values["symbol_digits"]),
            point=float(values["point"]),
            trade_contract_size=float(values["contract_size"]),
            volume_min=float(values["volume_min"]),
            volume_max=float(values["volume_max"]),
            volume_step=float(values["volume_step"]),
            trade_stops_level=int(values["stops_level_points"]),
            trade_freeze_level=int(values["freeze_level_points"]),
        )
        coverage_windows = tuple(
            CoverageWindow(
                window.start_utc,
                window.end_utc,
                1,
                1 if complete else 0,
                ()
                if complete
                else (
                    MinuteRange(
                        window.start_utc,
                        (
                            datetime.fromisoformat(window.start_utc.replace("Z", "+00:00"))
                            + timedelta(minutes=1)
                        )
                        .isoformat()
                        .replace("+00:00", "Z"),
                    ),
                ),
                (
                    CoverageChunk(
                        window.start_utc,
                        window.end_utc,
                        1,
                        1 if complete else 0,
                        1,
                        "b" * 64,
                    ),
                ),
            )
            for window in manifest.windows
        )
        snapshot = canonical_evaluation_manifest_json(
            EvaluationDatasetManifestV3(
                3,
                manifest.terminal_id,
                manifest.terminal_build,
                manifest.model,
                symbol.casefold(),
                contract_sha256,
                manifest.period,
                manifest.windows,
                RealTickCoverage(1, coverage_windows),
            )
        )
        values["dataset_snapshot_json"] = snapshot
        values["dataset_sha256"] = hashlib.sha256(snapshot.encode()).hexdigest()
    captured_at = "2026-08-21T00:00:00Z"
    payload = {
        name: {
            "value": value,
            "source_kind": (
                "observed"
                if name
                not in {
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
                if name
                not in {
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


def _request(
    campaign_id: str = "20260821-professional-bootstrap", symbol: str = "EURUSD"
):
    return service.ProfessionalCampaignRequest(
        campaign_id,
        {"strategy": "bootstrap"},
        _LIMITS,
        "2020-01-01T00:00:00Z",
        "2021-01-01T00:00:00Z",
        "2021-01-01T00:00:00Z",
        "2021-06-01T00:00:00Z",
        "2021-06-01T00:00:00Z",
        "2022-01-01T00:00:00Z",
        symbol,
        "H1",
        "real-ticks-only",
    )


@pytest.mark.parametrize("symbol", ["EURUSD", "GBPJPY"])
def test_sanctioned_capture_service_closes_the_missing_product_caller(
    monkeypatch, symbol: str
) -> None:
    """Injected MT5 seam: proves product orchestration and atomic final binding."""
    monkeypatch.setenv("RTB_PROFESSIONAL_EVIDENCE_KEY", "ab" * 32)
    conn = db.connect(":memory:")
    profile_id = _seed_product_profile(conn, symbol=symbol)
    callback_seen = False

    def fake_capture(connection, _terminal, _declarations, **kwargs):
        nonlocal callback_seen
        assert not connection.in_transaction
        callback_seen = callable(kwargs["post_observation_dataset_snapshot"])
        return profile_id

    monkeypatch.setattr(service, "capture_profile", fake_capture)
    request = _request(symbol=symbol)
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
            "symbol": symbol,
            "base_symbol": symbol,
            "model": 4,
        },
        configs,
        launcher=OwnedProcessLauncher(),
    )

    assert callback_seen
    assert result.profile_id == profile_id
    assert result.campaign_id == 1
    assert result.public_campaign_id == "20260821-professional-bootstrap"
    assert result.real_tick_admission_policy == "real-ticks-only"
    assert result.real_tick_coverage
    assert set(result.real_tick_coverage[0]) == {
        "start_utc",
        "end_exclusive_utc",
        "tradable_minutes",
        "covered_minutes",
        "missing_ranges",
    }
    assert result.real_tick_coverage[0]["tradable_minutes"] == 1
    assert result.real_tick_coverage[0]["covered_minutes"] == 1
    assert result.real_tick_coverage[0]["missing_ranges"] == ()
    assert (
        CampaignRobustnessConfigRepository(conn).get(result.campaign_id).real_tick_admission_policy
        == "real-ticks-only"
    )
    assert conn.execute(
        "SELECT profile_id FROM campaign_execution_profiles WHERE campaign_id=?",
        (result.campaign_id,),
    ).fetchone() == (profile_id,)
    assert conn.execute(
        "SELECT config_json FROM campaign_true_walk_forward_configs WHERE campaign_id=?",
        (result.campaign_id,),
    ).fetchone() == (configs.true_walk_forward.canonical_json(),)
    campaign = CampaignRepository(conn).get(result.public_campaign_id)
    pin = OOSPromotionPolicyRepository(conn).get(campaign.id)
    assert pin is not None
    assert pin.policy == configs.oos_promotion_policy
    require_real_tick_admission(
        conn,
        campaign.id,
        terminal_id="research_01",
        symbol=symbol,
        period="H1",
        windows=service.required_evaluation_windows(campaign, configs),
    )


def \
    test_incompatible_pipeline_windows_refuse_before_availability_capture_and_profile_campaign_creation(
    monkeypatch,
) -> None:
    conn = db.connect(":memory:")
    calls: list[object] = []
    availability_probes: list[object] = []
    monkeypatch.setattr(service, "capture_profile", lambda *args, **kwargs: calls.append(args))
    monkeypatch.setattr(
        service,
        "require_profile_capture_available",
        lambda *args, **kwargs: availability_probes.append(args),
    )
    configs = load_pipeline_configs(
        {**_ROBUSTNESS_CONFIG, "smoke": {"window_days": 30, "min_smoke_trades": 1}}
    )
    request = dataclasses.replace(
        _request("20260913-incompatible-windows"),
        train_start_utc="2021-01-01T00:00:00Z",
        train_end_utc="2021-02-01T00:00:00Z",
        validation_start_utc="2021-02-01T00:00:00Z",
        validation_end_utc="2021-02-15T00:00:00Z",
        oos_start_utc="2021-03-01T00:00:00Z",
        oos_end_utc="2021-04-01T00:00:00Z",
    )

    with pytest.raises(Exception, match="fold"):
        service.capture_professional_campaign(
            conn,
            TerminalConfig(
                id="research_01", path="C:/MT5/Research-01/terminal64.exe",
                mode=Mode.RESEARCH, installed=True,
            ),
            request,
            {"symbol": "EURUSD", "base_symbol": "EURUSD", "model": 4},
            configs,
            launcher=OwnedProcessLauncher(),
        )

    assert availability_probes == []
    assert calls == []
    assert conn.execute("SELECT COUNT(*) FROM tester_execution_profiles").fetchone() == (0,)
    assert conn.execute("SELECT COUNT(*) FROM campaigns").fetchone() == (0,)


def test_invalid_policy_fails_before_capture_or_persistence(monkeypatch) -> None:
    conn = db.connect(":memory:")
    calls: list[object] = []
    monkeypatch.setattr(service, "capture_profile", lambda *args, **kwargs: calls.append(args))

    try:
        service.ProfessionalCampaignRequest(
            "20260821-invalid-policy",
            {},
            _LIMITS,
            "2020-01-01T00:00:00Z",
            "2021-01-01T00:00:00Z",
            "2021-01-01T00:00:00Z",
            "2021-06-01T00:00:00Z",
            "2021-06-01T00:00:00Z",
            "2022-01-01T00:00:00Z",
            "EURUSD",
            "H1",
            "generated-or-mixed",
        )
    except ValueError as exc:
        assert str(exc) == "real_tick_admission_policy is invalid"
    else:
        raise AssertionError("invalid policy was accepted")

    assert calls == []
    assert conn.execute("SELECT COUNT(*) FROM tester_execution_profiles").fetchone() == (0,)
    assert conn.execute("SELECT COUNT(*) FROM campaigns").fetchone() == (0,)


def test_worker_timeout_cannot_leave_a_profile_or_campaign(monkeypatch) -> None:
    conn = db.connect(":memory:")
    monkeypatch.setenv("RTB_PROFESSIONAL_EVIDENCE_KEY", "ab" * 32)
    monkeypatch.setattr(
        service,
        "capture_profile",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(CaptureBlocked("timed out")),
    )
    configs = load_pipeline_configs(
        {**_ROBUSTNESS_CONFIG, "smoke": {"window_days": 30, "min_smoke_trades": 1}}
    )

    with pytest.raises(CaptureBlocked, match="timed out"):
        service.capture_professional_campaign(
            conn,
            TerminalConfig(
                id="research_01",
                path="C:/MT5/Research-01/terminal64.exe",
                mode=Mode.RESEARCH,
                installed=True,
            ),
            _request("20260821-timeout"),
            {"symbol": "EURUSD", "base_symbol": "EURUSD", "model": 4},
            configs,
            launcher=OwnedProcessLauncher(),
        )

    assert conn.execute("SELECT COUNT(*) FROM tester_execution_profiles").fetchone() == (0,)
    assert conn.execute("SELECT COUNT(*) FROM campaigns").fetchone() == (0,)


def test_incomplete_profile_preparation_refuses_but_retains_profile(
    monkeypatch,
) -> None:
    conn = db.connect(":memory:")
    profile_id = _seed_product_profile(conn, complete=False)
    monkeypatch.setenv("RTB_PROFESSIONAL_EVIDENCE_KEY", "ab" * 32)
    monkeypatch.setattr(service, "capture_profile", lambda *_args, **_kwargs: profile_id)
    configs = load_pipeline_configs(
        {**_ROBUSTNESS_CONFIG, "smoke": {"window_days": 30, "min_smoke_trades": 1}}
    )
    terminal = TerminalConfig(
        id="research_01",
        path="C:/MT5/Research-01/terminal64.exe",
        mode=Mode.RESEARCH,
        installed=True,
    )

    with pytest.raises(RealTickAdmissionError) as captured:
        service.prepare_professional_profile(
            conn,
            terminal,
            _request("20260821-incomplete"),
            {"symbol": "EURUSD", "base_symbol": "EURUSD", "model": 4},
            configs,
            launcher=OwnedProcessLauncher(),
        )

    diagnostic = str(captured.value)
    assert "bound v3 authority is incomplete" in diagnostic
    table = json.loads(diagnostic.split("; ", 1)[1])
    assert table[0] == {
        "start_utc": table[0]["start_utc"],
        "end_exclusive_utc": table[0]["end_exclusive_utc"],
        "tradable_minutes": 1,
        "covered_minutes": 0,
        "missing_ranges": [
                {
                    "start_utc": table[0]["start_utc"],
                    "end_exclusive_utc": "2020-01-01T00:01:00Z",
                }
        ],
    }
    assert "price" not in diagnostic and "account" not in diagnostic and "MT5" not in diagnostic
    assert conn.execute("SELECT COUNT(*) FROM tester_execution_profiles").fetchone() == (1,)
    assert conn.execute("SELECT COUNT(*) FROM campaigns").fetchone() == (0,)


def test_legacy_v2_failure_remains_distinct_from_incomplete_coverage(monkeypatch) -> None:
    conn = db.connect(":memory:")
    profile_id = _seed_product_profile(conn, v3=False)
    monkeypatch.setenv("RTB_PROFESSIONAL_EVIDENCE_KEY", "ab" * 32)
    monkeypatch.setattr(service, "capture_profile", lambda *_args, **_kwargs: profile_id)
    configs = load_pipeline_configs(
        {**_ROBUSTNESS_CONFIG, "smoke": {"window_days": 30, "min_smoke_trades": 1}}
    )

    with pytest.raises(TickDataError, match="lacks real-tick coverage") as captured:
        service.prepare_professional_profile(
            conn,
            TerminalConfig(
                id="research_01",
                path="C:/MT5/Research-01/terminal64.exe",
                mode=Mode.RESEARCH,
                installed=True,
            ),
            _request("20260821-legacy"),
            {"symbol": "EURUSD", "base_symbol": "EURUSD", "model": 4},
            configs,
            launcher=OwnedProcessLauncher(),
        )

    assert "incomplete" not in str(captured.value)
    assert conn.execute("SELECT COUNT(*) FROM campaigns").fetchone() == (0,)


def test_mismatched_v3_scope_is_not_reclassified_as_incomplete(monkeypatch) -> None:
    conn = db.connect(":memory:")
    profile_id = _seed_product_profile(conn)
    monkeypatch.setenv("RTB_PROFESSIONAL_EVIDENCE_KEY", "ab" * 32)
    monkeypatch.setattr(service, "capture_profile", lambda *_args, **_kwargs: profile_id)
    monkeypatch.setattr(
        service,
        "required_evaluation_windows",
        lambda *_args: (("2030-01-01T00:00:00Z", "2030-01-02T00:00:00Z"),),
    )
    configs = load_pipeline_configs(
        {**_ROBUSTNESS_CONFIG, "smoke": {"window_days": 30, "min_smoke_trades": 1}}
    )

    with pytest.raises(ValueError, match="windows differ from required campaign scope") as captured:
        service.prepare_professional_profile(
            conn,
            TerminalConfig(
                id="research_01",
                path="C:/MT5/Research-01/terminal64.exe",
                mode=Mode.RESEARCH,
                installed=True,
            ),
            _request("20260821-mismatch"),
            {"symbol": "EURUSD", "base_symbol": "EURUSD", "model": 4},
            configs,
            launcher=OwnedProcessLauncher(),
        )

    assert "incomplete" not in str(captured.value)
    assert conn.execute("SELECT COUNT(*) FROM campaigns").fetchone() == (0,)


def test_omitted_capture_policy_remains_explicit_legacy() -> None:
    assert (
        service.ProfessionalCampaignRequest.__dataclass_fields__[
            "real_tick_admission_policy"
        ].default
        == "legacy-unspecified"
    )
