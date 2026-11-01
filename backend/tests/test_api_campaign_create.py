"""Tests for `POST /campaigns` -- the production campaign-creation path
(change `campaign-config-bound-at-creation`).

Before this endpoint existed, `CampaignRepository.create()` had NO
production caller at all: every `rtb.api` campaign route was a GET, so
campaigns were created only by out-of-band SQL, and their write-once
robustness config was therefore always bound as a side effect of the
first drive.

Uses `TestClient` over a TMP-FILE SQLite database for the same reason
`test_api_read.py` does (`rtb.api.deps.get_conn` opens a fresh connection
per request, so `:memory:` would be wiped between the seed connection and
every request connection).
"""

from __future__ import annotations

import dataclasses
import hashlib
import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from rtb.api.app import create_app
from rtb.api.deps import ApiSettings
from rtb.api.models import (
    CampaignCreateRequest,
    MonteCarloConfigRequest,
    OptimizationAxisRequest,
    OptimizationConfigRequest,
    ParameterPerturbationRequest,
    SensitivityConfigRequest,
    WalkForwardConfigRequest,
)
from rtb.api.models import TesterExecutionProfileRequest as ExecutionProfileRequest
from rtb.campaign.robustness_config_store import (
    canonical_config_json,
    canonical_monte_carlo_json,
)
from rtb.campaign_scope import required_evaluation_windows_for_configs
from rtb.fidelity import ExecutionFidelityPolicy
from rtb.oos_metrics import OOSPromotionPolicy
from rtb.optimization.config import OptimizationAxis, OptimizationConfig
from rtb.pipeline_config import load_profile, profile_matches
from rtb.robustness.config import MonteCarloConfig
from rtb.sensitivity.config import ParameterPerturbation, SensitivityConfig
from rtb.storage import db
from rtb.storage.campaigns import (
    Campaign,
    CampaignRepository,
    CampaignRobustnessConfigRepository,
    ExecutionProfileRepository,
)
from rtb.storage.oos_promotion import OOSPromotionPolicyRepository
from rtb.tester.professional_profile import symbol_contract_sha256
from rtb.tester.tickdata import (
    DatasetWindow,
    EvaluationDatasetManifestV2,
    canonical_evaluation_manifest_json,
)
from rtb.walkforward.config import WalkForwardConfig
from rtb.walkforward.professional import ProfessionalWalkForwardConfig, WalkForwardMode
from tests.cost_stress_fixtures import TEST_COST_STRESS, TEST_NATIVE_COST_FACTS

_LIMITS = {
    "max_candidates": 10,
    "max_generations": 5,
    "max_optimization_passes": 3,
    "max_campaign_runtime_seconds": 3600,
    "max_parameter_count": 20,
    "max_strategy_complexity_score": 100.0,
}

# Deliberately mixes JSON ints and floats across the four sections
# (`per_trade_cost: 0` is an INT, `dropout_rate: 0.1` a float) -- see
# `TestDeclaredConfigCanonicalizesLikeTheDriversOwn` for why that mix is
# the point rather than sloppiness.
_ROBUSTNESS_CONFIG = {
    "walk_forward": {"n_folds": 4, "min_fold_days": 30},
    "sensitivity": {
        "perturbations": [
            {"name": "fast_period", "step": 2, "n_steps": 2},
            {"name": "slow_period", "step": 5, "n_steps": 2},
        ],
        # New campaigns must declare the distribution sensitivity criterion.
        "mode": "distribution-oat-v1", "criterion": {"version": "distribution-v1"},
    },
    "monte_carlo": {
        "n_simulations": 500, "per_trade_cost": 0, "dropout_rate": 0.1,
        # TEST-ONLY declared risk policy (T2b): fixture values, never program defaults.
        "risk_policy": {
            "version": 1, "max_drawdown_pct": 35.0, "drawdown_percentile": 90,
            "min_profit_p10_pct": -30.0, "ruin_enabled": False,
            "ruin_critical_loss_pct": None, "ruin_max_frequency_pct": None,
        },
        # TEST-ONLY declared cost stress (T3c), shared fixture data.
        "cost_stress": TEST_COST_STRESS,
    },
    "optimization": {
        "axes": [
            {"name": "fast_period", "step": 2, "n_steps": 3},
            {"name": "slow_period", "step": 5, "n_steps": 3},
        ],
        "promotion_shortlist_k": 2,
    },
    "true_walk_forward": {
        "mode": "ROLLING",
        "n_windows": 2,
        "train_days": 120,
        "validation_days": 30,
        "step_days": 30,
    },
}

_EXECUTION_PROFILE = {
    "schema_version": 1,
    "model": 4,
    "deposit": 10000.0,
    "currency": "USD",
    "leverage": 100,
    "terminal_id": "research_01",
    "terminal_build": 5370,
    "tester_agent": "local",
    "broker": "Darwinex",
    "data_server": "Darwinex-Demo",
    "account_mode": "hedging",
    "symbol": "EURUSD",
    "symbol_suffix": "",
    "symbol_digits": 5,
    "point": 0.00001,
    "contract_size": 100000.0,
    "volume_min": 0.01,
    "volume_max": 100.0,
    "volume_step": 0.01,
    "stops_level_points": 0,
    "freeze_level_points": 0,
    "spread_points": 12.0,
    "commission_per_lot": 2.5,
    "swap_long": -6.3,
    "swap_short": 2.1,
    "slippage_points": 3.0,
    "sessions": ["mon-fri:00:00-23:59"],
    "timezone": "UTC",
    "dataset_snapshot_json": (
        '{"entries":[{"path":"bases/eurusd.hcc","sha256":"abc"}],"version":1}'
    ),
    "dataset_sha256": "956e31819918aa8cd479d80eb36716b641feb4e975bed6b2e10b347667515744",
}

_BODY = {
    # `<YYYYMMDD>-<name>`, because `CampaignCreateRequest` now enforces it
    # (`rtb.identifiers`). It used to read `camp_api_001`, which the
    # gate refuses: the API's contract moved and this body tracks it.
    # `CampaignRepository.create()` still accepts the old shape, so every
    # test that goes straight to the repository is untouched.
    "campaign_id": "20260804-camp-api-001",
    "spec": {"strategy": "dual_ma"},
    "limits": _LIMITS,
    "train_start_utc": "2020-01-01T00:00:00Z",
    "train_end_utc": "2021-01-01T00:00:00Z",
    "validation_start_utc": "2021-01-01T00:00:00Z",
    "validation_end_utc": "2021-06-01T00:00:00Z",
    "oos_start_utc": "2021-06-01T00:00:00Z",
    "oos_end_utc": "2022-01-01T00:00:00Z",
    "robustness_config": _ROBUSTNESS_CONFIG,
    "execution_profile_id": 1,
    "oos_promotion_policy": "none",
}


def test_execution_profile_wire_accepts_typed_clock_and_preserves_legacy_shape() -> None:
    legacy = ExecutionProfileRequest(**_EXECUTION_PROFILE)
    assert "broker_clock" not in json.loads(legacy.to_storage_input().profile_json)
    typed = ExecutionProfileRequest(
        **{
            **_EXECUTION_PROFILE,
            "timezone": None,
            "broker_clock": {
                "kind": "dst_schedule",
                "standard_utc_offset_minutes": 120,
                "daylight_utc_offset_minutes": 180,
                "daylight_schedule_timezone": "America/New_York",
            },
        }
    )
    payload = json.loads(typed.to_storage_input().profile_json)
    assert "timezone" not in payload
    assert payload["broker_clock"]["standard_utc_offset_minutes"] == 120


# Read back OFF the body rather than re-typed at each assertion. The
# id was spelled out in seven places, so the creation-gate change
# broke five tests that had nothing to do with it -- and would have
# again on the next rename.
_CAMPAIGN_ID = _BODY["campaign_id"]


def _professional_profile_values(
    *,
    body: dict[str, object] = _BODY,
    robustness_config: dict[str, object] = _ROBUSTNESS_CONFIG,
    native_cost_facts: dict[str, object] | None = None,
) -> dict[str, object]:
    values = dict(_EXECUTION_PROFILE)
    # Opt-in observed native facts (T3c): only new-campaign fixtures that
    # need cost evidence pass them; every other caller keeps the old profile.
    values.update(native_cost_facts or {})
    campaign = Campaign(
        0,
        str(body["campaign_id"]),
        "{}",
        json.dumps(_LIMITS, sort_keys=True),
        str(body["train_start_utc"]),
        str(body["train_end_utc"]),
        str(body["validation_start_utc"]),
        str(body["validation_end_utc"]),
        str(body["oos_start_utc"]),
        str(body["oos_end_utc"]),
        "ACTIVE",
        "",
    )
    true_wfo = robustness_config["true_walk_forward"]
    windows = required_evaluation_windows_for_configs(
        campaign,
        walk_forward=WalkForwardConfig(**robustness_config["walk_forward"]),
        true_walk_forward=ProfessionalWalkForwardConfig(
            mode=WalkForwardMode(true_wfo["mode"]),
            n_windows=true_wfo["n_windows"],
            train_days=true_wfo["train_days"],
            validation_days=true_wfo["validation_days"],
            step_days=true_wfo["step_days"],
        ),
    )
    manifest = EvaluationDatasetManifestV2(
        2,
        str(values["terminal_id"]),
        int(values["terminal_build"]),
        4,
        str(values["symbol"]).casefold(),
        symbol_contract_sha256(
            name=str(values["symbol"]),
            digits=int(values["symbol_digits"]),
            point=float(values["point"]),
            trade_contract_size=float(values["contract_size"]),
            volume_min=float(values["volume_min"]),
            volume_max=float(values["volume_max"]),
            volume_step=float(values["volume_step"]),
            trade_stops_level=int(values["stops_level_points"]),
            trade_freeze_level=int(values["freeze_level_points"]),
        ),
        "H1",
        tuple(DatasetWindow(start, end, 1, "a" * 64) for start, end in windows),
    )
    snapshot = canonical_evaluation_manifest_json(manifest)
    values["dataset_snapshot_json"] = snapshot
    values["dataset_sha256"] = hashlib.sha256(snapshot.encode()).hexdigest()
    return values


# The fields `rtb.api.models` names as genuinely `| None`-accepting:
# an explicit `null` is a legitimate VALUE for each ("no declared bound",
# "no declared ceiling"), not a malformed request. Everything else must be
# refused, and `TestInvalidInputIsRefusedFailClosed` sweeps exactly that
# complement. Shrinking this set is a REAL widening of what the API
# refuses; growing it means a dataclass genuinely gained a `| None` field,
# and the sweep below follows either way without being re-listed by hand.
# `risk_policy`: an explicit null is "no declared policy", the legacy criterion.
# `cost_stress` (T3b): an explicit null is "no declared cost stress"; making a
# declaration mandatory for new campaigns is T3c's admission, not this sweep's.
_GENUINELY_NULLABLE_FIELDS = frozenset(
    {"min_value", "max_value", "seed", "risk_of_ruin_ceiling", "risk_policy", "cost_stress"}
)

# Every request model reachable from a `robustness_config` body, each with
# the list key its fields live under (`None` for a section's own fields).
# The same six models `TestRequestModelsTrackTheirDataclasses` pins against
# their dataclasses -- so a model that disappears from one list without the
# other is already a loud failure there.
_SWEPT_REQUEST_MODELS = [
    ("walk_forward", None, WalkForwardConfigRequest),
    ("sensitivity", None, SensitivityConfigRequest),
    ("sensitivity", "perturbations", ParameterPerturbationRequest),
    ("monte_carlo", None, MonteCarloConfigRequest),
    ("optimization", None, OptimizationConfigRequest),
    ("optimization", "axes", OptimizationAxisRequest),
]

_NULLABLE_SWEEP = [
    (section, list_key, name)
    for section, list_key, model in _SWEPT_REQUEST_MODELS
    for name, field in model.model_fields.items()
    if not field.is_required() and name not in _GENUINELY_NULLABLE_FIELDS
]
"""Every optional field of every request model, derived rather than listed.

The NESTED models are swept explicitly rather than skipped. An earlier
revision of this constant covered only the four section models and
justified it by claiming the structural fields' own optional members were
"exactly `min_value`/`max_value`" -- which was FALSE: `n_steps` is
`_JsonNumber | None = None` on both nested models too. That claim was the
same shape of defect this whole change exists to close (a comment
asserting a protection instead of a test pinning it), so it is fixed by
widening the sweep, never by narrowing the prose."""


def _body(**overrides) -> dict:
    """A fresh deep-ish copy of `_BODY` with top-level overrides applied,
    so no test can mutate the shared literal out from under another."""
    return {**json.loads(json.dumps(_BODY)), **overrides}


@pytest.fixture
def db_path(tmp_path: Path) -> Path:
    path = tmp_path / "rtb.db"
    with db.connect(path) as conn:
        declared = {
            "model",
            "deposit",
            "tester_agent",
            "commission_per_lot",
            "slippage_points",
            "sessions",
            "timezone",
            "dataset_snapshot_json",
            "dataset_sha256",
        }
        captured_at = "2026-08-16T00:00:00Z"
        profile_values = _professional_profile_values(native_cost_facts=TEST_NATIVE_COST_FACTS)
        payload = {
            name: {
                "value": value,
                "source_kind": "declared" if name in declared else "observed",
                "source_identity": "operator" if name in declared else "research_01",
                "captured_at": captured_at,
                "verification": "verified",
            }
            for name, value in profile_values.items()
        }
        for name in ("dataset_snapshot_json", "dataset_sha256"):
            payload[name]["source_kind"] = "observed"
            payload[name]["source_identity"] = "research_01"
        profile_json = json.dumps(payload, sort_keys=True, separators=(",", ":"))
        cursor = conn.execute(
            "INSERT INTO tester_execution_profiles VALUES (NULL,?,?,?,?,?)",
            (2, 4, profile_json, hashlib.sha256(profile_json.encode()).hexdigest(), captured_at),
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
    return path


@pytest.fixture
def client(db_path: Path, tmp_path: Path) -> TestClient:
    settings = ApiSettings(
        db_path=db_path,
        registry_path=tmp_path / "terminals.yaml",
        # POINTED AT tmp_path, never at the checkout's own
        # `config/active-research.json`. Creating a campaign now writes
        # that file, so a test left on the default would both READ this
        # machine's active campaign and OVERWRITE it -- a suite that
        # changes what the operator is researching is worse than one that
        # merely fails. Same rule `CLAUDE.md` records for the API's port
        # default: a test driving a composition root must not depend on,
        # or disturb, machine state.
        research_binding_path=tmp_path / "active-research.json",
    )
    return TestClient(create_app(settings), base_url="http://127.0.0.1")


class TestCreateCampaignSuccess:
    def test_creation_schema_is_backend_derived(self, client: TestClient) -> None:
        response = client.get("/campaigns/creation-schema")

        assert response.status_code == 200
        fields = {item["path"]: item for item in response.json()["fields"]}
        assert fields["limits.max_candidates"]["required"] is True
        assert fields["robustness_config.walk_forward.n_folds"]["default"] == 5
        assert "robustness_config.monte_carlo.seed" not in fields

    @pytest.mark.parametrize("ruin", (True, False), ids=("ruin-enabled", "ruin-disabled"))
    def test_a_policy_built_from_the_schema_descriptors_round_trips(
        self, client: TestClient, db_path: Path, ruin: bool
    ) -> None:
        """What the guided form sends: the fixed version from the descriptor plus
        operator values (TEST-ONLY here), with explicit nulls when ruin is off."""
        fields = {item["path"]: item for item in client.get(
            "/campaigns/creation-schema").json()["fields"]}
        prefix = "robustness_config.monte_carlo.risk_policy."
        policy = {
            "version": fields[prefix + "version"]["fixed"],
            "max_drawdown_pct": 20.0, "min_profit_p10_pct": -5.0,
            "drawdown_percentile": fields[prefix + "drawdown_percentile"]["choices"][-1],
            "ruin_enabled": ruin,
            "ruin_critical_loss_pct": 50.0 if ruin else None,
            "ruin_max_frequency_pct": 2.5 if ruin else None,
        }
        robustness = json.loads(json.dumps(_ROBUSTNESS_CONFIG))
        robustness["monte_carlo"] = {**robustness["monte_carlo"], "risk_policy": policy}
        if ruin:  # the remaining-balance floor that matches a 50 % critical loss
            robustness["monte_carlo"]["ruin_threshold_pct"] = 50.0
        response = client.post("/campaigns", json=_body(
            campaign_id=f"20260814-guided-{'on' if ruin else 'off'}",
            robustness_config=robustness))
        assert response.status_code == 201, response.text
        with db.connect(db_path) as conn:
            pinned = conn.execute(
                "SELECT monte_carlo_json FROM campaign_robustness_configs").fetchone()[0]
        assert json.loads(pinned)["risk_policy"] == policy

    def test_production_creation_binds_execution_profile_atomically(
        self, client: TestClient, db_path: Path
    ) -> None:
        response = client.post("/campaigns", json=_body(campaign_id="20260814-profile-bound"))
        assert response.status_code == 201
        mismatched = _body(campaign_id="20260816-profile-mismatch", symbol="XAUUSD")
        assert client.post("/campaigns", json=mismatched).status_code == 422
        with db.connect(db_path) as conn:
            assert conn.execute("SELECT COUNT(*) FROM campaigns").fetchone()[0] == 1
            assert (
                conn.execute("SELECT COUNT(*) FROM campaign_execution_profiles").fetchone()[0] == 1
            )

    def test_missing_execution_profile_refuses_without_campaign_mutation(
        self, client: TestClient, db_path: Path
    ) -> None:
        body = _body(campaign_id="20260814-profile-missing")
        del body["execution_profile_id"]
        response = client.post("/campaigns", json=body)
        assert response.status_code == 422
        with db.connect(db_path) as conn:
            assert conn.execute("SELECT COUNT(*) FROM campaigns").fetchone()[0] == 0

    def test_raw_execution_profile_json_is_rejected_without_mutation(
        self, client: TestClient, db_path: Path
    ) -> None:
        body = _body(campaign_id="20260816-raw-profile")
        body["execution_profile"] = _EXECUTION_PROFILE
        response = client.post("/campaigns", json=body)
        assert response.status_code == 422
        with db.connect(db_path) as conn:
            assert conn.execute("SELECT COUNT(*) FROM campaigns").fetchone()[0] == 0

    def test_profiles_list_and_detail_expose_provenance_and_readiness(
        self, client: TestClient
    ) -> None:
        listing = client.get("/execution-profiles")
        assert listing.status_code == 200
        assert listing.json()[0]["readiness"] == "READY"
        assert listing.json()[0]["blockers"] == []
        detail = client.get("/execution-profiles/1")
        assert detail.status_code == 200
        assert detail.json()["fields"]["deposit"]["source_kind"] == "declared"
        assert detail.json()["fields"]["terminal_build"]["source_kind"] == "observed"

    def test_profile_compatibility_uses_the_same_exact_campaign_scope(
        self, client: TestClient, db_path: Path
    ) -> None:
        scope = _body(symbol="EURUSD", timeframe="H1")
        for field in (
            "campaign_id", "spec", "execution_profile_id", "oos_promotion_policy"
        ):
            scope.pop(field)
        observer = db.connect(db_path)
        data_version = observer.execute("PRAGMA data_version").fetchone()

        compatible = client.post("/execution-profiles/compatibility", json=scope)
        incompatible = client.post(
            "/execution-profiles/compatibility",
            json={**scope, "timeframe": "M5"},
        )

        assert compatible.status_code == 200
        assert compatible.json() == [{"profile_id": 1, "compatible": True, "blockers": []}]
        assert incompatible.status_code == 200
        assert incompatible.json()[0]["compatible"] is False
        assert "period differs" in incompatible.json()[0]["blockers"][0]
        assert observer.execute("PRAGMA data_version").fetchone() == data_version
        observer.close()

    def test_unrelated_value_error_is_not_mislabeled_as_profile_selection(
        self, client: TestClient, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        def fail(*args, **kwargs):
            raise ValueError("unrelated creation defect")

        monkeypatch.setattr(CampaignRepository, "create", fail)
        with pytest.raises(ValueError, match="unrelated creation defect"):
            client.post("/campaigns", json=_body())

    def test_legacy_profile_is_auditable_but_not_selectable_or_creatable(
        self, client: TestClient, db_path: Path
    ) -> None:
        legacy_json = json.dumps(_EXECUTION_PROFILE, sort_keys=True, separators=(",", ":"))
        with db.connect(db_path) as conn:
            cursor = conn.execute(
                "INSERT INTO tester_execution_profiles VALUES (NULL,?,?,?,?,?)",
                (
                    1,
                    4,
                    legacy_json,
                    hashlib.sha256(legacy_json.encode()).hexdigest(),
                    "2026-08-15T00:00:00Z",
                ),
            )
            legacy_id = cursor.lastrowid
            with pytest.raises(ValueError, match="READY"):
                ExecutionProfileRepository(conn).get_selectable(legacy_id)

        listing = client.get("/execution-profiles")
        legacy = next(item for item in listing.json() if item["id"] == legacy_id)
        assert legacy["readiness"] == "INCONCLUSIVE"
        assert legacy["fields"]["symbol"] == "EURUSD"
        detail = client.get(f"/execution-profiles/{legacy_id}")
        assert detail.status_code == 200
        assert detail.json() == legacy

        response = client.post(
            "/campaigns",
            json=_body(
                campaign_id="20260816-legacy-profile",
                execution_profile_id=legacy_id,
            ),
        )
        assert response.status_code == 422
        with db.connect(db_path) as conn:
            assert conn.execute("SELECT COUNT(*) FROM campaigns").fetchone()[0] == 0
            assert (
                conn.execute("SELECT COUNT(*) FROM campaign_execution_profiles").fetchone()[0] == 0
            )

    def test_malformed_v2_profile_is_stable_in_compatibility_and_creation(
        self, client: TestClient, db_path: Path
    ) -> None:
        malformed_json = "[]"
        with db.connect(db_path) as conn:
            cursor = conn.execute(
                "INSERT INTO tester_execution_profiles VALUES (NULL,?,?,?,?,?)",
                (
                    2,
                    4,
                    malformed_json,
                    hashlib.sha256(malformed_json.encode()).hexdigest(),
                    "2026-08-15T00:00:00Z",
                ),
            )
            malformed_id = cursor.lastrowid

        scope = _body(symbol="EURUSD", timeframe="H1")
        for field in (
            "campaign_id", "spec", "execution_profile_id", "oos_promotion_policy"
        ):
            scope.pop(field)
        compatibility = client.post("/execution-profiles/compatibility", json=scope)
        assert compatibility.status_code == 200
        assert "invalid authority" in compatibility.json()[0]["blockers"][0]

        response = client.post(
            "/campaigns",
            json=_body(
                campaign_id="20260816-malformed-legacy",
                execution_profile_id=malformed_id,
            ),
        )
        assert response.status_code == 422
        assert response.json()["detail"] == (
            "execution_profile_id must name a stored READY profile"
        )
        with db.connect(db_path) as conn:
            assert conn.execute("SELECT COUNT(*) FROM campaigns").fetchone()[0] == 0
            assert (
                conn.execute("SELECT COUNT(*) FROM campaign_execution_profiles").fetchone()[0] == 0
            )

    def test_superseded_profile_is_auditable_but_rejected_for_future_campaigns(
        self, client: TestClient, db_path: Path
    ) -> None:
        first = client.post("/campaigns", json=_body(campaign_id="20260816-before-correction"))
        assert first.status_code == 201

        with db.connect(db_path) as conn:
            old_profile = conn.execute(
                "SELECT profile_json FROM tester_execution_profiles WHERE id=1"
            ).fetchone()[0]
            corrected_payload = json.loads(old_profile)
            corrected_payload["spread_points"]["value"] = 13.0
            corrected_json = json.dumps(corrected_payload, sort_keys=True, separators=(",", ":"))
            cursor = conn.execute(
                "INSERT INTO tester_execution_profiles VALUES (NULL,?,?,?,?,?)",
                (
                    2,
                    4,
                    corrected_json,
                    hashlib.sha256(corrected_json.encode()).hexdigest(),
                    "2026-08-16T01:00:00Z",
                ),
            )
            corrected_id = cursor.lastrowid
            conn.executemany(
                "INSERT INTO execution_profile_fields VALUES (?,?,?,?,?,?,?)",
                [
                    (
                        corrected_id,
                        name,
                        json.dumps(field["value"], separators=(",", ":")),
                        field["source_kind"],
                        field["source_identity"],
                        field["captured_at"],
                        field["verification"],
                    )
                    for name, field in corrected_payload.items()
                ],
            )
            conn.execute(
                "INSERT INTO execution_profile_supersessions VALUES (?,?,?,?,?)",
                (1, corrected_id, "correct observed spread", "operator", "2026-08-16T01:00:00Z"),
            )

            historical_campaign = CampaignRepository(conn).get("20260816-before-correction")
            historical = ExecutionProfileRepository(conn).project_for_campaign(
                historical_campaign.id
            )
            assert historical.profile_id == 1
            assert historical.decisive_status == "PROFILE_ELIGIBLE"
            assert ExecutionProfileRepository(conn).get_selectable(corrected_id).id == corrected_id
            with pytest.raises(ValueError, match="superseded"):
                ExecutionProfileRepository(conn).get_selectable(1)

        profiles = {item["id"]: item for item in client.get("/execution-profiles").json()}
        assert profiles[1]["readiness"] == "INCONCLUSIVE"
        assert profiles[1]["fields"]["spread_points"]["value"] == 12.0
        assert profiles[1]["blockers"] == [
            f"Profile was superseded by profile {corrected_id}; select the corrected profile "
            "for new campaigns."
        ]
        assert profiles[corrected_id]["readiness"] == "READY"
        assert client.get("/execution-profiles/1").json() == profiles[1]

        refused = client.post(
            "/campaigns",
            json=_body(
                campaign_id="20260816-after-correction-old",
                execution_profile_id=1,
            ),
        )
        accepted = client.post(
            "/campaigns",
            json=_body(
                campaign_id="20260816-after-correction-new",
                execution_profile_id=corrected_id,
            ),
        )
        assert refused.status_code == 422
        assert accepted.status_code == 201
        with db.connect(db_path) as conn:
            assert (
                conn.execute(
                "SELECT COUNT(*) FROM campaigns WHERE campaign_id=?",
                ("20260816-after-correction-old",),
                ).fetchone()[0]
                == 0
            )
            bound_ids = conn.execute(
                "SELECT profile_id FROM campaign_execution_profiles ORDER BY id"
            ).fetchall()
            assert bound_ids == [(1,), (corrected_id,)]

    def test_supersession_committed_between_request_and_create_refuses_atomically(
        self,
        client: TestClient,
        db_path: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """A correction winning the interleaving must leave no campaign behind.

        The second connection commits at the exact seam where the old route had
        already selected profile 1 but had not begun CampaignRepository.create().
        The repository must acquire BEGIN IMMEDIATE and revalidate authority as
        one unit with both inserts; otherwise this deterministically binds the
        now-superseded row.
        """
        original_create = CampaignRepository.create

        def supersede_then_create(repository, *args, **kwargs):
            with db.connect(db_path) as competing:
                old_json = competing.execute(
                    "SELECT profile_json FROM tester_execution_profiles WHERE id=1"
                ).fetchone()[0]
                corrected_payload = json.loads(old_json)
                corrected_payload["spread_points"]["value"] = 13.0
                corrected_json = json.dumps(
                    corrected_payload, sort_keys=True, separators=(",", ":")
                )
                cursor = competing.execute(
                    "INSERT INTO tester_execution_profiles VALUES (NULL,?,?,?,?,?)",
                    (
                        2,
                        4,
                        corrected_json,
                        hashlib.sha256(corrected_json.encode()).hexdigest(),
                        "2026-08-16T02:00:00Z",
                    ),
                )
                competing.execute(
                    "INSERT INTO execution_profile_supersessions VALUES (?,?,?,?,?)",
                    (
                        1,
                        cursor.lastrowid,
                        "concurrent correction",
                        "operator",
                        "2026-08-16T02:00:00Z",
                    ),
                )
            return original_create(repository, *args, **kwargs)

        monkeypatch.setattr(CampaignRepository, "create", supersede_then_create)
        response = client.post(
            "/campaigns",
            json=_body(campaign_id="20260816-raced-profile"),
        )

        assert response.status_code == 422
        assert response.json()["detail"] == (
            "execution_profile_id must name a stored READY profile"
        )
        with db.connect(db_path) as conn:
            assert conn.execute(
                "SELECT COUNT(*) FROM campaigns WHERE campaign_id=?",
                ("20260816-raced-profile",),
            ).fetchone() == (0,)
            assert conn.execute("SELECT COUNT(*) FROM campaign_execution_profiles").fetchone() == (
                0,
            )

    def test_campaign_and_its_declared_config_are_both_persisted(
        self, client: TestClient, db_path: Path
    ) -> None:
        """Pins the endpoint's whole reason to exist: one request creates
        the campaign AND binds its canonical robustness config, so the
        binding is an explicit declaration rather than a side effect of
        whichever candidate drives first."""
        response = client.post("/campaigns", json=_body())

        assert response.status_code == 201, response.text
        payload = response.json()
        assert payload["campaign_id"] == _CAMPAIGN_ID
        assert payload["spec"] == {"strategy": "dual_ma"}
        assert payload["state"] == "ACTIVE"

        conn = db.connect(db_path)
        try:
            campaign = CampaignRepository(conn).get(_CAMPAIGN_ID)
            record = CampaignRobustnessConfigRepository(conn).get(campaign.id)
        finally:
            conn.close()
        assert record is not None
        assert record.recorded_at_utc == campaign.created_at_utc

    def test_real_schema_defaults_refuse_a_profile_captured_for_different_windows(
        self, client: TestClient, db_path: Path
    ) -> None:
        fields = client.get("/campaigns/creation-schema").json()["fields"]
        sections = (
            "walk_forward",
            "sensitivity",
            "monte_carlo",
            "optimization",
            "true_walk_forward",
        )
        robustness = {name: {} for name in sections}
        for field in fields:
            parts = field["path"].split(".")
            if parts[0] != "robustness_config" or "[]" in field["path"] or "default" not in field:
                continue
            robustness[parts[1]][parts[2]] = json.loads(
                field.get("default_literal", json.dumps(field["default"]))
            )
        robustness["sensitivity"]["perturbations"] = [{"name": "period", "step": 1.0}]
        # A new campaign requires the distribution sensitivity criterion.
        robustness["sensitivity"]["mode"] = "distribution-oat-v1"
        robustness["sensitivity"]["criterion"] = {"version": "distribution-v1"}
        robustness["optimization"]["axes"] = [{"name": "period", "step": 1.0}]
        robustness["true_walk_forward"] = _ROBUSTNESS_CONFIG["true_walk_forward"]
        # The form does not offer the declared risk policy yet (dependent form unit);
        # a new campaign requires one, so this test supplies the TEST-ONLY fixture policy.
        robustness["monte_carlo"]["risk_policy"] = _ROBUSTNESS_CONFIG["monte_carlo"]["risk_policy"]
        # Nor the cost stress (T4); T3c requires one, so the TEST-ONLY fixture supplies it.
        robustness["monte_carlo"]["cost_stress"] = TEST_COST_STRESS
        body = _body(campaign_id="20260804-schema-roundtrip", robustness_config=robustness)
        response = client.post("/campaigns", json=body)
        assert response.status_code == 422
        assert response.json()["detail"] == (
            "execution_profile_id must name a stored READY profile"
        )
        with db.connect(db_path) as conn:
            assert conn.execute(
                "SELECT COUNT(*) FROM campaigns WHERE campaign_id=?",
                (body["campaign_id"],),
            ).fetchone() == (0,)

    def test_api_profile_loader_preserves_required_true_walk_forward(self, tmp_path: Path) -> None:
        profile_path = tmp_path / "professional.json"
        profile_path.write_text(
            json.dumps(
                {
                    **_ROBUSTNESS_CONFIG,
                    "smoke": {"window_days": 1},
                    "true_walk_forward": {
                        "mode": "ROLLING",
                        "n_windows": 2,
                        "train_days": 120,
                        "validation_days": 30,
                        "step_days": 30,
                    },
                }
            ),
            encoding="utf-8",
        )

        loaded = load_profile(profile_path)

        assert loaded.true_walk_forward is not None
        assert loaded.true_walk_forward.mode.value == "ROLLING"
        assert loaded.true_walk_forward.train_days == 120

    def test_an_explicit_null_risk_of_ruin_ceiling_is_accepted(
        self, client: TestClient, db_path: Path
    ) -> None:
        """The other half of the `risk_of_ruin_ceiling` finiteness rule
        pinned in `TestInvalidInputIsRefusedFailClosed`, and the half worth
        stating explicitly: a refusal that fires on a HEALTHY input is an
        outage, not caution.

        `null` is a legitimate value for this field, not a missing one --
        `risk_of_ruin_ceiling: float | None` on the dataclass, and it is
        one of the four fields the models module names as genuinely
        `| None`-accepting when a client sends an explicit `null` rather
        than omitting the key (`exclude_unset=True` means those two are NOT
        the same request here). It means "this campaign declares no
        risk-of-ruin ceiling".

        What that does NOT mean, corrected here because the docstring used
        to claim it: `rtb.campaign.montecarlo_gate` does not read this
        field at all -- the string `risk_of_ruin_ceiling` appears nowhere
        in that module, so there is no "do not gate on it" branch for a
        `null` to select. The field is VALIDATED but UNCONSUMED today:
        `rtb.robustness.config` checks it fail-closed at construction and
        says outright that the engine never gates on it (it only computes
        `risk_of_ruin` as an output statistic), and the ceiling enters
        gating only when a caller explicitly builds
        `monte_carlo_criterion_with_ruin_ceiling(<value>)` -- which no
        production caller does; under `backend/src/rtb` it is only its
        own definition, the `rtb.campaign` re-export, and one PROSE
        mention in `walk_forward_gate.walk_forward_criterion()`'s
        docstring (a naming-shape comparison, not a call). So the value
        persisted here binds a declaration for a
        future reader, not a live gate parameter.

        That does not weaken what this test pins. The finiteness check
        must reject NaN/Infinity WITHOUT also rejecting `None`, and the
        persisted canonical JSON must carry the `null` through -- the row
        is write-once, so whatever binds here is what every later drive is
        compared against, consumed or not."""
        body = _body()
        body["robustness_config"]["monte_carlo"]["risk_of_ruin_ceiling"] = None

        response = client.post("/campaigns", json=body)

        assert response.status_code == 201, response.text

        conn = db.connect(db_path)
        try:
            campaign = CampaignRepository(conn).get(_CAMPAIGN_ID)
            record = CampaignRobustnessConfigRepository(conn).get(campaign.id)
        finally:
            conn.close()
        assert record is not None
        assert json.loads(record.monte_carlo_json)["risk_of_ruin_ceiling"] is None

    def test_created_campaign_is_readable_through_the_existing_get(
        self, client: TestClient
    ) -> None:
        """Pins that the write endpoint feeds the read surface it sits
        next to -- a campaign created here is the same shape
        `GET /campaigns/{id}` already returns, not a parallel model.

        `activated` IS THE ONE DELIBERATE ASYMMETRY, and it is why this
        test no longer compares the two documents whole. Creating a
        campaign also makes it the active research binding, and the POST
        reports whether that succeeded; a LISTING says nothing about
        activation, and defaulting it to `False` there would report every
        existing campaign as "not active" -- a different and false claim.
        So the field is `None` on every read path, and asserted here
        rather than excluded silently.
        """
        created = client.post("/campaigns", json=_body()).json()

        fetched = client.get(f"/campaigns/{_CAMPAIGN_ID}")
        assert fetched.status_code == 200
        # FALSE, and correctly so: this body's spec is `{"strategy":
        # "dual_ma"}` -- no symbol, no timeframe -- so no research binding
        # can be derived from it. Reported rather than guessed, which is
        # the behaviour `TestCreationActivatesTheCampaign` pins both ways.
        assert created["activated"] is False
        assert fetched.json()["activated"] is None
        assert {k: v for k, v in fetched.json().items() if k != "activated"} == {
            k: v for k, v in created.items() if k != "activated"
        }

    def test_creation_writes_no_oos_row_and_leaves_the_lock_untouched(
        self, client: TestClient, db_path: Path
    ) -> None:
        """Pins the safety boundary the module docstring claims: this
        writer creates a campaign and its config row, and NOTHING else --
        no `oos_results` row (which would spend the campaign's one look
        before a single candidate existed) and no `candidates` row."""
        assert client.post("/campaigns", json=_body()).status_code == 201

        conn = db.connect(db_path)
        try:
            assert conn.execute("SELECT COUNT(*) FROM oos_results").fetchone()[0] == 0
            assert conn.execute("SELECT COUNT(*) FROM candidates").fetchone()[0] == 0
            assert conn.execute("SELECT COUNT(*) FROM transition_log").fetchone()[0] == 0
        finally:
            conn.close()


class TestScreeningExecutionFidelityAtCreation:
    def test_opt_in_requires_and_pins_the_closed_funnel_policy(
        self, client: TestClient, db_path: Path
    ) -> None:
        omitted = _body(screening_opt_in=True)
        assert client.post("/campaigns", json=omitted).status_code == 201
        with db.connect(db_path) as conn:
            assert conn.execute("SELECT COUNT(*) FROM campaigns").fetchone()[0] == 1

        invalid = _body(
            campaign_id="20260804-invalid-fidelity",
            screening_opt_in=True,
            execution_fidelity={"name": "other"},
        )
        assert client.post("/campaigns", json=invalid).status_code == 422
        with db.connect(db_path) as conn:
            assert conn.execute("SELECT COUNT(*) FROM campaigns").fetchone()[0] == 1

        policy = ExecutionFidelityPolicy()
        canonical = json.loads(policy.canonical_json())
        created = _body(
            campaign_id="20260804-funnel-fidelity",
            screening_opt_in=True,
            execution_fidelity=canonical,
        )
        assert client.post("/campaigns", json=created).status_code == 201
        with db.connect(db_path) as conn:
            row = conn.execute(
                "SELECT policy_json, policy_sha256 FROM campaign_execution_fidelity_policies"
            ).fetchone()
        assert row == (policy.canonical_json(), policy.canonical_sha256())

    def test_opt_out_omits_execution_fidelity(self, client: TestClient) -> None:
        assert client.post("/campaigns", json=_body(screening_opt_in=False)).status_code == 201


class TestDeclaredConfigCanonicalizesLikeTheDriversOwn:
    """Pins the interop property the whole feature depends on: the
    canonical strings this endpoint persists must be BYTE-identical to
    what `rtb.orchestrator.driver.run_candidate_pipeline()` computes for
    the same config, or the campaign's own first drive would be refused
    against its own declaration.

    This is not theoretical bookkeeping. The canonical identity is a JSON
    string and `json.dumps` does not normalize numeric type, so `0` and
    `0.0` are DIFFERENT canonical bytes -- a request model that coerced
    incoming numbers to `float` would silently bind a config no
    file-sourced drive could ever match. `_ROBUSTNESS_CONFIG` therefore
    mixes int and float literals on float-typed fields on purpose.
    """

    def test_persisted_strings_equal_the_canonicalizers_own_output(
        self, client: TestClient, db_path: Path
    ) -> None:
        assert client.post("/campaigns", json=_body()).status_code == 201

        # Built exactly as `rtb.orchestrator.bootstrap.load_pipeline_configs()`
        # builds them from a `--config` file: raw JSON values handed
        # straight to the dataclass, nested lists decoded into tuples of
        # the declared item type. Then canonicalized through the SAME two
        # functions the driver and all three gates use.
        expected_walk_forward = canonical_config_json(
            WalkForwardConfig(n_folds=4, min_fold_days=30)
        )
        from rtb.sensitivity.profile_config import (
            DistributionCriterion,
            DistributionOatConfig,
        )

        expected_sensitivity = canonical_config_json(
            DistributionOatConfig(
                perturbations=(
                    ParameterPerturbation(name="fast_period", step=2, n_steps=2),
                    ParameterPerturbation(name="slow_period", step=5, n_steps=2),
                ),
                criterion=DistributionCriterion("distribution-v1"),
            )
        )
        expected_monte_carlo = canonical_monte_carlo_json(
            MonteCarloConfig(
                n_simulations=500, per_trade_cost=0, dropout_rate=0.1,
                risk_policy=_ROBUSTNESS_CONFIG["monte_carlo"]["risk_policy"],
                cost_stress=TEST_COST_STRESS,
            )
        )
        expected_optimization = canonical_config_json(
            OptimizationConfig(
                axes=(
                    OptimizationAxis(name="fast_period", step=2, n_steps=3),
                    OptimizationAxis(name="slow_period", step=5, n_steps=3),
                ),
                promotion_shortlist_k=2,
            )
        )

        conn = db.connect(db_path)
        try:
            campaign = CampaignRepository(conn).get(_CAMPAIGN_ID)
            record = CampaignRobustnessConfigRepository(conn).get(campaign.id)
        finally:
            conn.close()
        assert record is not None
        assert record.walk_forward_json == expected_walk_forward
        assert record.sensitivity_json == expected_sensitivity
        assert record.monte_carlo_json == expected_monte_carlo
        assert record.optimization_json == expected_optimization

    def test_api_string_pin_matches_a_profile_json_integer_radius(
        self, client: TestClient, db_path: Path, tmp_path: Path
    ) -> None:
        """An existing API pin with ``"1"`` remains an immutable match
        for the semantically identical profile JSON integer ``1``.  The
        test reads the persisted declaration; it never edits it."""
        assert client.post("/campaigns", json=_body()).status_code == 201
        profile_path = tmp_path / "profile.json"
        profile_path.write_text(
            json.dumps(
                {
                    **_ROBUSTNESS_CONFIG,
                    "optimization": {
                        **_ROBUSTNESS_CONFIG["optimization"],
                        "promotion_plateau_radius": 1,
                    },
                    "smoke": {"window_days": 1},
                }
            ),
            encoding="utf-8",
        )

        with db.connect(db_path) as conn:
            campaign = CampaignRepository(conn).get(_CAMPAIGN_ID)
            record = CampaignRobustnessConfigRepository(conn).get(campaign.id)
        assert record is not None
        assert json.loads(record.optimization_json)["promotion_plateau_radius"] == "1"
        integer_radius_profile = load_profile(profile_path)
        assert profile_matches(integer_radius_profile, record)

        profile_path.write_text(
            json.dumps(
                {
                    **_ROBUSTNESS_CONFIG,
                    "optimization": {
                        **_ROBUSTNESS_CONFIG["optimization"],
                        "promotion_plateau_radius": "2",
                    },
                    "smoke": {"window_days": 1},
                }
            ),
            encoding="utf-8",
        )
        assert not profile_matches(load_profile(profile_path), record)

    def test_an_integer_valued_float_field_is_not_coerced_to_float(self) -> None:
        """The narrow, directly-observable form of the property above --
        pinned separately so a regression names its own cause instead of
        surfacing as a puzzling byte mismatch four sections wide."""
        request = MonteCarloConfigRequest(per_trade_cost=0)

        assert canonical_monte_carlo_json(request.to_config()).count('"per_trade_cost":0,') == 1

    def test_seed_is_dropped_from_the_declared_identity(self) -> None:
        """Pins the one deliberate asymmetry: `seed` is accepted for field
        parity but is a per-candidate derived value, so it can never be
        part of what a campaign binds itself to."""
        with_seed = MonteCarloConfigRequest(seed=1234).to_config()
        without_seed = MonteCarloConfigRequest().to_config()

        assert canonical_monte_carlo_json(with_seed) == canonical_monte_carlo_json(without_seed)


class TestRequestModelsTrackTheirDataclasses:
    """Pins the ONE thing this module duplicates: field NAMES. Values,
    defaults and bounds all stay owned by the engine dataclasses, but the
    request models must list every field or a config section silently
    becomes undeclarable through the API. This test makes that drift a
    loud failure at the moment the dataclass changes.

    Update it by adding the new field to the request model -- never by
    relaxing the comparison."""

    @pytest.mark.parametrize(
        ("request_model", "config_type"),
        [
            (WalkForwardConfigRequest, WalkForwardConfig),
            (SensitivityConfigRequest, SensitivityConfig),
            (ParameterPerturbationRequest, ParameterPerturbation),
            (MonteCarloConfigRequest, MonteCarloConfig),
            (OptimizationConfigRequest, OptimizationConfig),
            (OptimizationAxisRequest, OptimizationAxis),
        ],
    )
    def test_request_model_fields_match_the_dataclass_exactly(
        self, request_model: type, config_type: type
    ) -> None:
        assert set(request_model.model_fields) == {f.name for f in dataclasses.fields(config_type)}


class TestInvalidInputIsRefusedFailClosed:
    """Every refusal below must leave the database exactly as it was --
    the endpoint's first act is a write, so "no partial state" has to be
    proven, not assumed."""

    def _assert_nothing_written(self, db_path: Path) -> None:
        conn = db.connect(db_path)
        try:
            assert conn.execute("SELECT COUNT(*) FROM campaigns").fetchone()[0] == 0
            assert (
                conn.execute("SELECT COUNT(*) FROM campaign_robustness_configs").fetchone()[0] == 0
            )
        finally:
            conn.close()

    def test_missing_robustness_config_is_refused(self, client: TestClient, db_path: Path) -> None:
        """Pins the endpoint's core promise: the production path can NEVER
        create a campaign whose config is left to be self-certified by
        whichever candidate drives first."""
        body = _body()
        del body["robustness_config"]

        response = client.post("/campaigns", json=body)

        assert response.status_code == 422
        self._assert_nothing_written(db_path)

    def test_a_value_an_engine_dataclass_rejects_is_refused(
        self, client: TestClient, db_path: Path
    ) -> None:
        """`n_folds=1` is rejected by `WalkForwardConfig.__post_init__`,
        not by anything in `rtb.api` -- pinning that the engine stays the
        sole authority on values and that its refusal reaches the client
        as a 422 rather than escaping as a 500."""
        body = _body()
        body["robustness_config"]["walk_forward"]["n_folds"] = 1

        response = client.post("/campaigns", json=body)

        assert response.status_code == 422
        assert "WalkForwardError" in response.text
        self._assert_nothing_written(db_path)

    def test_an_unknown_key_in_a_config_section_is_refused(
        self, client: TestClient, db_path: Path
    ) -> None:
        """Mirrors `rtb.orchestrator.bootstrap._build_section()`'s own
        unknown-key refusal for the `--config` FILE path, so the two front
        doors onto the same dataclasses agree on what a valid document is.
        Silently dropping the key would let an operator believe they had
        declared something they had not."""
        body = _body()
        body["robustness_config"]["walk_forward"]["n_fold"] = 4

        response = client.post("/campaigns", json=body)

        assert response.status_code == 422
        assert "n_fold" in response.text
        self._assert_nothing_written(db_path)

    def test_a_json_string_where_a_number_belongs_is_refused(
        self, client: TestClient, db_path: Path
    ) -> None:
        """Strict numeric parsing, pinned: a quoted `"4"` must not be
        coerced. Coercion would make the canonical bytes depend on how the
        client happened to encode the number."""
        body = _body()
        body["robustness_config"]["walk_forward"]["n_folds"] = "4"

        response = client.post("/campaigns", json=body)

        assert response.status_code == 422
        self._assert_nothing_written(db_path)

    def test_a_json_boolean_where_a_number_belongs_is_refused(
        self, client: TestClient, db_path: Path
    ) -> None:
        """Completes the differential the string case above only pinned
        half of: `rtb.api.models._JsonNumber`'s own module comment claims
        it "also rejects `true`/`\"5\"`" -- the string half was pinned by
        the sibling test above, the boolean half was not tested anywhere
        (Judgment Day SUGGESTION item). `bool` is an `int` subclass in
        Python, so this is exactly the coercion `StrictInt`/`StrictFloat`
        exist to refuse; if pydantic ever silently accepted `true` here as
        `1`, this test -- not the comment -- must be corrected."""
        body = _body()
        body["robustness_config"]["walk_forward"]["n_folds"] = True

        response = client.post("/campaigns", json=body)

        assert response.status_code == 422
        self._assert_nothing_written(db_path)

    def test_incomplete_limits_are_refused_by_the_repositorys_own_rule(
        self, client: TestClient, db_path: Path
    ) -> None:
        """Pins the error mapping for `MissingLimitsError` -- raised by
        `CampaignRepository.create()` BEFORE its INSERT, which is why a
        422 here provably leaves no row."""
        body = _body()
        del body["limits"]["max_candidates"]

        response = client.post("/campaigns", json=body)

        assert response.status_code == 422
        assert response.json()["error"] == "MissingLimitsError"
        assert "max_candidates" in response.json()["detail"]
        self._assert_nothing_written(db_path)

    def test_an_inconsistent_window_is_refused(self, client: TestClient, db_path: Path) -> None:
        """Pins the error mapping for `InvalidCampaignWindowError`. The
        OOS window is fixed at creation and has no update method anywhere,
        so a wrong window is unrecoverable -- refusing it here is the only
        opportunity."""
        response = client.post("/campaigns", json=_body(oos_start_utc="2019-01-01T00:00:00Z"))

        assert response.status_code == 422
        assert response.json()["error"] == "InvalidCampaignWindowError"
        self._assert_nothing_written(db_path)

    @pytest.mark.parametrize(("section", "list_key", "field"), _NULLABLE_SWEEP)
    def test_a_null_numeric_field_is_refused_with_422_not_500(
        self, client: TestClient, db_path: Path, section: str, list_key: str | None, field: str
    ) -> None:
        """CRITICAL Judgment Day fix (change
        `campaign-config-bound-at-creation`): `monte_carlo.n_simulations`/
        `monte_carlo.min_trades` sent as JSON `null` previously escaped as
        an unhandled 500 -- `MonteCarloConfig._validate()` had no type
        check, so `None <= 0` raised an uncaught `TypeError` that pydantic
        (`ValueError`-only conversion) and FastAPI (`ValidationError`-only
        handling) both let through uncaught.

        The parametrization used to be a HAND-WRITTEN list of five fields,
        and that is precisely how it missed the next two: the fix swept
        `rtb.robustness.config` and stopped at that module's boundary,
        leaving `sensitivity.min_robust_point_fraction`/
        `max_neighbor_profit_degradation` on bare comparisons and still
        returning 500. A hand-maintained list cannot fail loudly about a
        field nobody thought to add to it.

        It is now DERIVED from the request models themselves
        (`_NULLABLE_SWEEP`), so every optional field of every one of them
        -- nested models included -- is covered the moment it exists, and
        the claim `rtb.api.models` makes in prose (that only the four
        genuinely `| None` fields accept an explicit `null` and "anywhere
        else the dataclass refuses it") is pinned by a test instead of
        asserted by a comment."""
        body = _body()
        target = body["robustness_config"][section]
        if list_key is not None:
            target = target[list_key][0]
        target[field] = None

        response = client.post("/campaigns", json=body)

        assert response.status_code == 422, response.text
        self._assert_nothing_written(db_path)

    def _post_raw(self, client: TestClient, body: dict):
        """`httpx`'s own `json=` kwarg serializes with `allow_nan=False`
        and raises client-side before any request is even sent -- the
        opposite of the defect under test (Starlette's SERVER-side
        `json.loads` accepts `NaN`/`Infinity` by default). Encoding the
        body ourselves with stdlib `json.dumps` (`allow_nan=True`, the
        default) and posting raw bytes reproduces exactly what a
        non-`httpx` HTTP client can and does send on the wire."""
        raw = json.dumps(body)
        return client.post("/campaigns", content=raw, headers={"content-type": "application/json"})

    def test_a_non_finite_number_in_spec_is_refused(
        self, client: TestClient, db_path: Path
    ) -> None:
        """WARNING Judgment Day fix: Starlette's stock `json.loads` accepts
        the non-standard `NaN`/`Infinity`/`-Infinity` literals, so an
        unvalidated `spec: dict[str, Any]` could carry a live
        `float('nan')` into `json.dumps(request.spec, sort_keys=True)`
        (`allow_nan=True` by default) -- writing a non-RFC-8259 value into
        the immutable `campaigns.spec_json` row, which then silently reads
        back as `null` (pydantic's `ser_json_inf_nan='null'`). Refusing it
        here means no such row can ever be written."""
        body = _body(spec={"strategy": "dual_ma", "threshold": float("nan")})

        response = self._post_raw(client, body)

        assert response.status_code == 422, response.text
        self._assert_nothing_written(db_path)

    def test_infinity_nested_in_spec_is_refused(self, client: TestClient, db_path: Path) -> None:
        """Same defect as the NaN case above, exercised through a nested
        list to pin the recursive walk, not just a top-level value."""
        body = _body(spec={"strategy": "dual_ma", "levels": [1.0, float("inf")]})

        response = self._post_raw(client, body)

        assert response.status_code == 422, response.text
        self._assert_nothing_written(db_path)

    @pytest.mark.parametrize("literal", ["nan", "inf", "-inf"])
    def test_a_non_finite_risk_of_ruin_ceiling_is_refused(
        self, client: TestClient, db_path: Path, literal: str
    ) -> None:
        """Drives the `risk_of_ruin_ceiling` finiteness rule END TO END,
        over the wire, which its unit tests
        (`test_robustness_engine.py`) cannot: they construct
        `MonteCarloConfig` directly and so never touch the three HTTP-layer
        hops that decide whether the refusal actually reaches a client as a
        422 rather than a 500.

        The chain being pinned, in order: Starlette's stock `json.loads`
        turns the wire literal `NaN`/`Infinity`/`-Infinity` into a live
        Python float (see `_post_raw` above for why raw bytes are the only
        way to send one); `_JsonNumber` (`StrictInt | StrictFloat`) ACCEPTS
        it, because non-finite floats are still floats, so nothing at the
        pydantic-field layer stops it; `MonteCarloConfig.__post_init__`
        rejects it inside `RobustnessConfigRequest`'s `model_validator`;
        and that `RobustnessError` -- which does NOT derive from
        `ValueError` and would otherwise escape as a 500 -- is re-raised as
        a `ValueError` and rendered as a 422.

        `spec`'s own NaN tests above prove nothing about this path: `spec`
        is guarded by the separate recursive `_reject_non_finite_numbers()`
        walk, which never inspects `robustness_config` at all.

        Why the value must not be allowed to bind: the row is write-once,
        `risk_of_ruin_ceiling` is engine-inert, and a bound NaN is a
        ceiling `rtb.campaign.montecarlo_gate` could never honestly compare
        a computed `risk_of_ruin` against -- with no recovery path, since
        the config cannot be rewritten."""
        body = _body()
        body["robustness_config"]["monte_carlo"]["risk_of_ruin_ceiling"] = float(literal)

        response = self._post_raw(client, body)

        assert response.status_code == 422, response.text
        assert "RobustnessError" in response.text
        self._assert_nothing_written(db_path)

    def test_a_duplicate_campaign_id_is_refused_with_409(
        self, client: TestClient, db_path: Path
    ) -> None:
        """Pins that the `campaigns.campaign_id UNIQUE` collision is
        reported as a conflict rather than a 500, and that the FIRST
        campaign is left completely intact -- the retry must not have
        disturbed the already-declared config."""
        assert client.post("/campaigns", json=_body()).status_code == 201

        response = client.post("/campaigns", json=_body(spec={"strategy": "other"}))

        assert response.status_code == 409
        assert response.json()["detail"] == "campaign_id already exists"

        conn = db.connect(db_path)
        try:
            assert conn.execute("SELECT COUNT(*) FROM campaigns").fetchone()[0] == 1
            campaign = CampaignRepository(conn).get(_CAMPAIGN_ID)
            assert json.loads(campaign.spec_json) == {"strategy": "dual_ma"}
            assert (
                conn.execute("SELECT COUNT(*) FROM campaign_robustness_configs").fetchone()[0] == 1
            )
        finally:
            conn.close()


class TestCreatedAtIsServerMinted:
    def test_created_at_utc_is_not_accepted_from_the_client(self) -> None:
        """Pins that a client cannot backdate the campaign -- the same
        timestamp becomes the write-once config row's `recorded_at_utc`,
        which is immutable once written."""
        assert "created_at_utc" not in CampaignCreateRequest.model_fields


class TestCreationAndActivationAreSeparate:
    def test_creation_does_not_change_binding_until_explicit_activation(
        self, client: TestClient, tmp_path: Path
    ) -> None:
        body = _body() | {"symbol": "EURUSD", "timeframe": "H1"}
        created = client.post("/campaigns", json=body).json()

        assert created["activated"] is False
        assert created["spec"]["symbol"] == "EURUSD"
        assert created["spec"]["timeframe"] == "H1"
        assert client.get("/research/binding").json()["campaign_id"] is None

        activated = client.post(f"/campaigns/{_CAMPAIGN_ID}/bind")
        assert activated.status_code == 200
        assert activated.json()["open_session_cannot_be_updated"] is True

        binding = client.get("/research/binding").json()
        assert binding["campaign_id"] == _CAMPAIGN_ID
        assert binding["symbol"] == "EURUSD"
        assert binding["period"] == "H1"
        # THE WINDOW IS THE CAMPAIGN'S OWN TRAINING PERIOD, which is
        # disjoint from its out-of-sample by construction -- so the
        # launcher's startup check cannot refuse what this wrote.
        assert binding["from_date"] == body["train_start_utc"][:10]
        assert binding["to_date"] == body["train_end_utc"][:10]

    def test_a_campaign_that_names_neither_is_reported_not_guessed(
        self, client: TestClient
    ) -> None:
        """No symbol means no binding. Inventing one would point the
        smoke and diagnostic adapters at whatever was picked."""
        created = client.post("/campaigns", json=_body()).json()

        assert created["activated"] is False
        assert client.get("/research/binding").json()["campaign_id"] is None

    def test_a_colliding_declaration_is_REFUSED_not_resolved(self, client: TestClient) -> None:
        """UPDATED, and what decided it: a first version let the explicit
        field win, on the reasoning that the form presents it and a
        reader would assume it authoritative.

        `spec_json` is WRITE-ONCE and `rtb.storage` has no rename path,
        so quietly keeping one of two contradicting declarations records
        the disagreement permanently. `python -m rtb.reporting
        robustness` sets the precedent: it refuses rather than renders
        when two records of the same fact disagree. Nothing legitimate is
        lost -- an honest request either agrees or names the field once.
        """
        body = _body() | {"symbol": "EURUSD", "timeframe": "H1"}
        body["spec"] = {**body["spec"], "symbol": "XAUUSD"}

        response = client.post("/campaigns", json=body)

        assert response.status_code == 422
        assert "disagree" in response.json()["detail"]
        # AND NOTHING WAS PERSISTED: the refusal precedes the INSERT.
        assert client.get(f"/campaigns/{_CAMPAIGN_ID}").status_code == 404

    def test_agreeing_declarations_are_accepted(self, client: TestClient) -> None:
        """The discrimination, so the refusal above is not simply "never
        name it twice"."""
        body = _body() | {"symbol": "EURUSD", "timeframe": "H1"}
        body["spec"] = {**body["spec"], "symbol": "EURUSD"}

        assert client.post("/campaigns", json=body).status_code == 201

    def test_screening_opt_in_is_explicit_and_default_remains_opt_out(
        self, client: TestClient
    ) -> None:
        opted_in_body = _body(campaign_id="20260804-screening-in")
        opted_in_body["screening_opt_in"] = True
        opted_in_body["execution_fidelity"] = json.loads(ExecutionFidelityPolicy().canonical_json())
        opted_in = client.post("/campaigns", json=opted_in_body)
        opted_out = client.post(
            "/campaigns", json=_body(campaign_id="20260804-screening-out")
        )

        assert opted_in.status_code == opted_out.status_code == 201
        assert opted_in.json()["screening_opt_in"] is True
        assert opted_out.json()["screening_opt_in"] is False


def test_creation_requires_an_explicit_oos_promotion_policy(
    client: TestClient, db_path: Path
) -> None:
    body = _body(campaign_id="20260831-oos-omitted-001")
    del body["oos_promotion_policy"]

    response = client.post("/campaigns", json=body)

    assert response.status_code == 422
    with db.connect(db_path) as conn:
        assert conn.execute("SELECT COUNT(*) FROM campaigns").fetchone()[0] == 0


def test_creation_persists_explicit_none_and_professional_oos_policy(
    client: TestClient, db_path: Path
) -> None:
    assert client.post(
        "/campaigns", json=_body(campaign_id="20260831-oos-none-001")
    ).status_code == 201
    professional = _body(
        campaign_id="20260831-oos-professional-001",
        oos_promotion_policy="professional",
    )
    assert client.post("/campaigns", json=professional).status_code == 201

    with db.connect(db_path) as conn:
        repository = OOSPromotionPolicyRepository(conn)
        none = repository.get(CampaignRepository(conn).get("20260831-oos-none-001").id)
        policy = repository.get(
            CampaignRepository(conn).get("20260831-oos-professional-001").id
        )
    assert none is not None and none.policy_json == '{"name":"none","version":1}'
    assert policy is not None
    # A NEW campaign pins the current professional version (v4).
    assert policy.policy_json == OOSPromotionPolicy.current_professional().canonical_json()


class TestDeclaredRiskPolicyRequest:
    """The request model accepts the versioned policy strictly (T2a)."""

    # Test-only operational values, never program defaults.
    _POLICY = {
        "version": 1, "max_drawdown_pct": 12.5, "drawdown_percentile": 80,
        "min_profit_p10_pct": 1.0, "ruin_enabled": False,
        "ruin_critical_loss_pct": None, "ruin_max_frequency_pct": None,
    }

    def test_an_absent_policy_stays_absent(self) -> None:
        request = MonteCarloConfigRequest(per_trade_cost=0)
        assert "risk_policy" not in request.model_dump(exclude_unset=True)
        assert request.to_config().risk_policy is None

    def test_a_declared_policy_reaches_the_engine_config(self) -> None:
        config = MonteCarloConfigRequest(risk_policy=self._POLICY).to_config()
        assert dataclasses.asdict(config.risk_policy) == self._POLICY

    @pytest.mark.parametrize(
        "change",
        [{"extra": 1}, {"version": "1"}, {"ruin_enabled": 0}, {"max_drawdown_pct": "12.5"}],
        ids=repr,
    )
    def test_malformed_policy_shapes_are_refused(self, change: dict[str, object]) -> None:
        from pydantic import ValidationError

        with pytest.raises(ValidationError):
            MonteCarloConfigRequest(risk_policy={**self._POLICY, **change})

    @pytest.mark.parametrize("key", sorted(_POLICY))
    def test_every_policy_value_is_required(self, key: str) -> None:
        from pydantic import ValidationError

        with pytest.raises(ValidationError):
            MonteCarloConfigRequest(
                risk_policy={name: value for name, value in self._POLICY.items() if name != key}
            )


class TestGuidedCostDeclaration:
    """T4.3: a declaration assembled only from the published descriptors is the
    existing canonical `cost_stress`; a protocol-only shell is still refused."""

    _PREFIX = "robustness_config.monte_carlo.cost_stress."

    def _descriptors(self, client: TestClient) -> dict[str, dict]:
        fields = client.get("/campaigns/creation-schema").json()["fields"]
        return {item["path"][len(self._PREFIX):]: item for item in fields
                if item["path"].startswith(self._PREFIX)}

    def test_a_declaration_built_from_the_descriptors_is_pinned_canonically(
        self, client: TestClient, db_path: Path
    ) -> None:
        descriptors = self._descriptors(client)
        assert set(descriptors) == set(TEST_COST_STRESS)
        declared = {
            name: item["fixed"] if "fixed" in item else TEST_COST_STRESS[name]
            for name, item in descriptors.items()
        }
        robustness = json.loads(json.dumps(_ROBUSTNESS_CONFIG))
        robustness["monte_carlo"]["cost_stress"] = declared
        body = _body(campaign_id="20260804-guided-cost", robustness_config=robustness)
        response = client.post("/campaigns", json=body)
        assert response.status_code == 201, response.text
        with db.connect(db_path) as conn:
            campaign = CampaignRepository(conn).get("20260804-guided-cost")
            pinned = CampaignRobustnessConfigRepository(conn).get(campaign.id)
        assert json.loads(pinned.monte_carlo_json)["cost_stress"] == TEST_COST_STRESS

    def test_a_protocol_only_shell_is_refused_before_any_write(
        self, client: TestClient, db_path: Path
    ) -> None:
        descriptors = self._descriptors(client)
        shell = {name: item["fixed"] for name, item in descriptors.items() if "fixed" in item}
        assert shell == {"version": 1, "clock_basis": "broker_server"}
        robustness = json.loads(json.dumps(_ROBUSTNESS_CONFIG))
        robustness["monte_carlo"]["cost_stress"] = shell
        body = _body(campaign_id="20260804-guided-shell", robustness_config=robustness)
        with db.connect(db_path) as conn:
            before = chr(10).join(conn.iterdump())
        assert client.post("/campaigns", json=body).status_code == 422
        with db.connect(db_path) as conn:
            assert chr(10).join(conn.iterdump()) == before
