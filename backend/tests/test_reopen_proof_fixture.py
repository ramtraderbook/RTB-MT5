from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts" / "reopen_proof_fixture.py"


def fixture_module():
    spec = importlib.util.spec_from_file_location("reopen_proof_fixture_under_test", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_proof_loader_provenance_excludes_same_named_api_payload_locals() -> None:
    module = fixture_module()
    source = """
function capturedApiDto() { return JSON.parse(readFileSync(apiPath, "utf8")); }
function capturedProof() { return JSON.parse(readFileSync(proofPath, "utf8")); }

describe("api", () => {
  it("reads a DTO", () => {
    const payload = capturedApiDto();
    expect(payload.candidate_id).toBeTruthy();
    const alias = payload.dto;
    expect(alias.candidate_id).toBeTruthy();
  });
});

describe("proof", () => {
  it("reads the proof", () => {
    const payload = capturedProof();
    const capture = payload.capture;
    expect(capture.source).toBe("proof");
    const nested = capture.role_snapshots;
    expect(nested.roles).toHaveLength(3);
  });
});
"""

    references = module.derive_references_from_text("synthetic.test.mjs", source)

    assert set(references.top_level) == set()
    assert set(references.capture) == {"source", "role_snapshots"}
    assert references.loaders["synthetic.test.mjs"] == ["capturedApiDto", "capturedProof"]
    assert "candidate_id" not in references.top_level
    assert "dto" not in references.capture


def test_proof_loader_keeps_real_leaf_and_rejects_missing_leaf(tmp_path: Path) -> None:
    module = fixture_module()
    source_text = """
function capturedProof() { return JSON.parse(readFileSync(path, "utf8")); }
const proof = capturedProof();
const capture = proof.capture;
const cases = capture.role_snapshots;
const roles = cases.roles;
expect(roles).toHaveLength(3);
"""
    references = module.derive_references_from_text("synthetic.test.mjs", source_text)
    assert set(references.capture) == {"role_snapshots"}

    module.CONSUMERS = ("synthetic.test.mjs",)
    module.ROOT = tmp_path
    consumer = tmp_path / "synthetic.test.mjs"
    consumer.write_text(source_text, encoding="utf-8")
    try:
        with pytest.raises(module.Refused, match="capture.role_snapshots.roles"):
            module.extract({"capture": {"role_snapshots": {}}})
    finally:
        consumer.unlink()


def test_proof_loader_refuses_missing_root_leaf(tmp_path: Path) -> None:
    module = fixture_module()
    source_text = """
function capturedProof() { return JSON.parse(readFileSync(path, "utf8")); }
const proof = capturedProof();
const metric = proof.zero_metric;
const value = metric.value;
expect(value).toBe(0);
expect(proof.capture.source).toBeTruthy();
"""
    module.CONSUMERS = ("synthetic.test.mjs",)
    module.ROOT = tmp_path
    consumer = tmp_path / "synthetic.test.mjs"
    consumer.write_text(source_text, encoding="utf-8")
    try:
        with pytest.raises(module.Refused, match="root.zero_metric.value"):
            module.extract({"zero_metric": {}, "capture": {"source": "proof"}})
    finally:
        consumer.unlink()


def test_proof_loader_refuses_missing_heavy_section_and_malformed_proof(tmp_path: Path) -> None:
    module = fixture_module()
    source_text = """
function capturedProof() { return JSON.parse(readFileSync(path, "utf8")); }
const proof = capturedProof();
expect(proof.capture.pages).toBeTruthy();
"""
    references = module.derive_references_from_text("synthetic.test.mjs", source_text)
    assert "pages" in references.capture

    module.CONSUMERS = ("synthetic.test.mjs",)
    module.ROOT = tmp_path
    consumer = tmp_path / "synthetic.test.mjs"
    consumer.write_text(source_text, encoding="utf-8")
    try:
        with pytest.raises(module.Refused, match="capture.pages"):
            module.extract({"capture": {}})
        with pytest.raises(module.Refused, match="no `capture` object"):
            module.extract({"candidate_id": "candidate"})
    finally:
        consumer.unlink()


def test_unrelated_shadow_invalidates_outer_proof_binding() -> None:
    module = fixture_module()
    source = """
function capturedProof() { return JSON.parse(readFileSync(path, "utf8")); }
function unrelatedValue() { return { dto_only: true }; }
function proofCase() {
  const payload = capturedProof();
  {
    const payload = unrelatedValue();
    expect(payload.dto_only).toBeTruthy();
  }
  expect(payload.capture.source).toBeTruthy();
}
"""
    references = module.derive_references_from_text("synthetic.test.mjs", source)
    assert "dto_only" not in references.top_level
    assert "source" in references.capture


def test_scoped_alias_does_not_leak_between_same_named_bindings() -> None:
    module = fixture_module()
    source = """
function capturedApiDto() { return JSON.parse(readFileSync(apiPath, "utf8")); }
function capturedProof() { return JSON.parse(readFileSync(proofPath, "utf8")); }
function apiCase() {
  const payload = capturedApiDto();
  expect(payload.dto.candidate_id).toBeTruthy();
}
function proofCase() {
  const payload = capturedProof();
  const view = payload.capture;
  expect(view.narrative_blocks).toBeTruthy();
}
"""
    references = module.derive_references_from_text("synthetic.test.mjs", source)
    assert set(references.top_level) == set()
    assert set(references.capture) == {"narrative_blocks"}


def test_dto_alias_never_becomes_a_proof_leaf_requirement(tmp_path: Path) -> None:
    """A complete capture stays extractable when an UNRELATED loader field is read.

    Two loaders in one consumer is the shape that made the real accepted capture
    unextractable: the API DTO yielded a top-level leaf path (`capital`) while the proof
    reference yielded the capture leaves. A leaf requirement must carry the SAME loader
    provenance the sibling maps already carry, and a genuine proof nested leaf must stay
    a requirement. `extract()` itself is the entry point exercised here.
    """
    module = fixture_module()
    source_text = """
function capturedApiDto() { return JSON.parse(readFileSync(dtoPath, "utf8")); }
function capturedProof() { return JSON.parse(readFileSync(proofPath, "utf8")); }
const dto = capturedApiDto();
const dtoCapital = dto.capital;
const proof = capturedProof();
const view = proof.capture;
const roles = view.roles;
const items = roles.items;
export function render() { return [dtoCapital, items]; }
"""
    references = module.derive_references_from_text("synthetic.test.mjs", source_text)
    assert set(references.top_level) == set()
    assert set(references.top_level_leaf_paths) == set()
    assert set(references.capture) == {"roles"}
    assert set(references.capture_leaf_paths) == {(), ("roles",), ("roles", "items")}

    module.CONSUMERS = ("synthetic.test.mjs",)
    module.ROOT = tmp_path
    consumer = tmp_path / "synthetic.test.mjs"
    consumer.write_text(source_text, encoding="utf-8")
    try:
        core, _, _, _ = module.extract({"capture": {"roles": {"items": [1]}}})
        assert core == {"capture": {"roles": {"items": [1]}}}
        # The genuine proof nested leaf is still required, by its exact path.
        with pytest.raises(module.Refused, match=r"capture\.roles\.items"):
            module.extract({"capture": {"roles": {}}})
    finally:
        consumer.unlink()


def test_nonproof_binding_cannot_add_a_capture_leaf_requirement(tmp_path: Path) -> None:
    """A capture-rooted leaf that no PROOF loader produced is not a requirement.

    The contamination control for the other leaf map: here a binding with no loader
    provenance at all reads a `.capture.<leaf>` shape. It must not make `capture.roles`
    a demand, while the proof loader's own `source` leaf must remain one.
    """
    module = fixture_module()
    source_text = """
function capturedProof() { return JSON.parse(readFileSync(proofPath, "utf8")); }
const dtoBlock = { capture: { roles: [{ role: "initial_is" }] } };
const dtoView = dtoBlock.capture;
const dtoRoles = dtoView.roles;
const proof = capturedProof();
const view = proof.capture;
const source = view.source;
export function render() { return [dtoRoles, source]; }
"""
    references = module.derive_references_from_text("synthetic.test.mjs", source_text)
    assert set(references.top_level) == set()
    assert set(references.capture) == {"source"}
    assert set(references.capture_leaf_paths) == {(), ("source",)}

    module.CONSUMERS = ("synthetic.test.mjs",)
    module.ROOT = tmp_path
    consumer = tmp_path / "synthetic.test.mjs"
    consumer.write_text(source_text, encoding="utf-8")
    try:
        core, _, _, _ = module.extract({"capture": {"source": "real_three_role_driver_capture"}})
        assert core == {"capture": {"source": "real_three_role_driver_capture"}}
        with pytest.raises(module.Refused, match=r"capture\.source"):
            module.extract({"capture": {}})
    finally:
        consumer.unlink()
