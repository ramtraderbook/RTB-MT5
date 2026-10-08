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
