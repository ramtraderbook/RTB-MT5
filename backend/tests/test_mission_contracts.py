"""Mission authorization compatibility contracts."""

import hashlib
import json

from rtb.mission import MissionAuthorization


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
