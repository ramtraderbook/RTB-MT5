"""Mission authorization compatibility contracts."""

import hashlib
import json

from rtb.api.models import ProfessionalWalkForwardConfigRequest
from rtb.mission import MissionAuthorization, _robustness_payload


def test_legacy_authorization_serialization_preserves_bytes_and_digest():
    legacy = {
        "mission_digest": "a" * 64, "expires_at_utc": "2099-01-01T00:00:00Z",
        "allow_final_oos": False, "prior_family_policy": "stop", "screening_policy": "pause",
        "divergence_policy": "needs_decision", "retry_budget": 0, "execution_budget": None,
    }

    def canonical(value):
        return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode()

    before = canonical(legacy)
    after = canonical(MissionAuthorization.model_validate_json(before).model_dump(mode="json"))
    assert after == before
    assert hashlib.sha256(after).digest() == hashlib.sha256(before).digest()
    model = MissionAuthorization.model_validate(
        {**legacy, "prior_family_unverified_policy": "allow"}
    )
    assert model.prior_family_unverified_policy == "allow"


def test_legacy_robustness_payload_preserves_true_walk_forward_digest():
    historical = {"mode": "ANCHORED", "n_windows": 1, "train_days": 365,
                  "validation_days": 182, "step_days": 182,
                  "min_trades_per_forward_window": None,
                  "min_profitable_fold_fraction": None, "max_fold_profit_share": None}
    parsed = ProfessionalWalkForwardConfigRequest.model_validate(historical)
    before = {"true_walk_forward": historical, "monte_carlo": {}}
    after = _robustness_payload({"true_walk_forward": parsed.model_dump(mode="json"),
                                 "monte_carlo": {}})
    def canonical(value):
        return json.dumps(value, sort_keys=True, separators=(",", ":")).encode()

    assert canonical(after) == canonical(before)
    assert hashlib.sha256(canonical(after)).digest() == hashlib.sha256(canonical(before)).digest()
    enabled = parsed.model_copy(update={"funnel_stage": True})
    assert _robustness_payload({"true_walk_forward": enabled.model_dump()})[
        "true_walk_forward"]["funnel_stage"] is True
