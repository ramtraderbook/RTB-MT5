"""EA references report retained authoring/link evidence, never execution claims."""

from copy import deepcopy

import pytest

import rtb.reporting.pipeline_summary as reporting

CONTEXT = {
    "design_id": "design-001", "candidate_id": "candidate-001", "campaign_id": "campaign-001",
    "source_relpath": "expert.mq5", "source_bytes": 9,
}
DECLARATION = {"version_id": "version-001", "expected_manifest_sha256": "a" * 64}


def response(stage, tool, payload):
    return {"event": "response", "stage": stage, "tool": tool, "payload": payload}


def publication(status):
    return {
        "status": status, "design_id": CONTEXT["design_id"],
        "campaign_id": CONTEXT["campaign_id"], "candidate_id": CONTEXT["candidate_id"],
        "library_strategy_id": "strategy-design-001", "version_id": "version-001",
        "manifest_sha256": "a" * 64,
        "evaluation_link_id": "reuse-design-001-candidate-candidate-001",
    }


def write(**changes):
    return response("write", "write_project_file", {
        "ok": True, "relpath": "expert.mq5", "bytes_written": 9, **changes,
    })


def mint(status, **changes):
    return response("mint", "freeze_and_mint", {
        "ok": True, "candidate_state": "GENERATED", "publication": {
            **publication(status), **changes,
        },
    })


def materialize(**changes):
    return response("materialize", "materialize_strategy_version", {
        "ok": True, "outcome": "materialized", "design_id": CONTEXT["design_id"],
        "campaign_id": CONTEXT["campaign_id"], "library_strategy_id": "original-ea",
        "version_id": "version-001", "manifest_sha256": "a" * 64,
        "source_sha256": "b" * 64, "bytes_written": 9, **changes,
    })


@pytest.mark.parametrize(("events", "declaration", "expected"), [
    ([], None, "unavailable"),
    ([], DECLARATION, "unavailable"),
    ([write()], None, "authored design-001 (source written; publication not recorded)"),
    ([write(ok=False, error="CatalogueIndexUnavailable", source_written=True,
            catalogue_visibility="unavailable")], None,
     "authored design-001 (source written; catalogue indexing unavailable)"),
    ([mint("registration_pending")], None,
     "strategy-design-001 (publication pending; not qualified by this reference)"),
    ([mint("published")], None,
     "strategy-design-001 / version-001 (published; not demo approval)"),
    ([materialize()], DECLARATION,
     "library original-ea / version-001 (materialized; candidate link not recorded)"),
    ([mint("linked", library_strategy_id="original-ea")], DECLARATION,
     "reused original-ea / version-001 (candidate link recorded)"),
    ([mint("linked", candidate_id="another-candidate")], DECLARATION, "unavailable"),
    ([materialize(ok=False)], DECLARATION, "unavailable"),
    ([materialize(version_id="another-version")], DECLARATION, "unavailable"),
    ([write(bytes_written=True)], None, "unavailable"),
    ([write(relpath="wrong.mq5")], None, "unavailable"),
    ([mint("published", library_strategy_id="SECRET/foreign")], None, "unavailable"),
])
def test_reference_uses_confirmed_native_identity_without_mutating_evidence(
    events, declaration, expected
):
    evidence = {"status": "success", "events": events}
    before = deepcopy(evidence)
    assert reporting.render_ea_reference(
        evidence, **CONTEXT, library_declaration=declaration,
    ) == f"EA reference: {expected}\nEA catalogue: /strategies"
    assert evidence == before
