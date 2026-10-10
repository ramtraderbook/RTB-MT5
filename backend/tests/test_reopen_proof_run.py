from __future__ import annotations

import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def load_script(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_required_labels_come_from_provenance_aware_fixture_derivation() -> None:
    fixture = load_script(
        "reopen_proof_fixture_for_runner", ROOT / "scripts" / "reopen_proof_fixture.py"
    )
    runner = load_script("reopen_proof_run_under_test", ROOT / "scripts" / "reopen_proof_run.py")

    labels = runner.required_labels(fixture)
    assert {item["section"] for item in labels} == set(fixture.HEAVY_SECTIONS)
    assert len(labels) == 7
    assert {item["label"] for item in labels} >= {
        "renders each captured role's real narrative block from its own payload",
        "renders each captured AC21 population with its own visible counts",
    }
