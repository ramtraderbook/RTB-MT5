from __future__ import annotations

import json

from rtb.campaign.manifest import build_professional_lineage


def test_professional_manifest_lineage_preserves_all_decision_inputs() -> None:
    lineage = build_professional_lineage(
        instruction="Buy a causal breakout", instruction_sha256="a" * 64,
        request_json='{"version":1}', design_json='{"id":"d-1"}',
        contract_version="1", template_version="3", provider_metadata={"provider": "injected"},
        source_sha256="b" * 64, binary_sha256="c" * 64,
        stage_parameters={"oos": {"risk": 0.01}}, tester_profile_json='{"model":4}',
        tester_receipts_json=("{\"receipt\":1}",), dataset_identities=("d" * 64,),
        trials_json=("{\"ordinal\":1}",), total_search_cost=1,
        robustness_config={"seed": 42}, runtime_versions={"python": "3.14"},
        policy_json='{"version":1}',
    )
    payload = json.loads(lineage)
    assert payload["instruction"]["sha256"] == "a" * 64
    assert payload["trials"]["total_search_cost"] == 1
    assert payload["tester"]["dataset_identities"] == ["d" * 64]
