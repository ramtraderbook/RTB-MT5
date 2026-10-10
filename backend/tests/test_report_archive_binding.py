"""Local archive identity is bounded byte evidence, never execution authority."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from rtb.report_archive_binding import (
    InvalidArchiveBinding,
    encode_binding,
    make_binding,
    read_binding,
)


def _bound_report(tmp_path: Path) -> tuple[Path, Path, bytes, dict]:
    root = tmp_path / "reports"
    report = root / "candidate-a" / "in-sample-one.html"
    report.parent.mkdir(parents=True)
    raw = b"<html>one</html>"
    report.write_bytes(raw)
    identity = {key: None for key in (
        "candidate_id", "campaign_id", "design_id", "code_sha256", "symbol", "period",
        "stage", "window_from", "window_to", "in_sample_from", "in_sample_to",
        "out_of_sample_from", "out_of_sample_to",
    )}
    identity.update(candidate_id="candidate-a", stage="in-sample")
    return root, report, raw, make_binding(root, report, raw, identity)


def test_binding_round_trip_and_missing_sidecar_stays_legacy(tmp_path: Path) -> None:
    root, report, raw, binding = _bound_report(tmp_path)
    assert read_binding(root, report, raw) is None
    report.with_suffix(".identity.json").write_text(encode_binding(binding), encoding="utf-8")
    assert read_binding(root, report, raw) == binding
    assert binding["role"] is binding["run_identity"] is binding["attempt_identity"] is None


@pytest.mark.parametrize("mutation", [
    '"version":1,"version":1',
    '"version":2',
    '"path":"../in-sample-one.html"',
    '"size":true',
    '"sha256":"0"',
])
def test_present_invalid_binding_never_becomes_legacy(tmp_path: Path, mutation: str) -> None:
    root, report, raw, binding = _bound_report(tmp_path)
    text = encode_binding(binding)
    if mutation.startswith('"version":1,'):
        text = text.replace('"version":1', mutation)
    else:
        key = mutation.split('":', 1)[0] + '"'
        old = json.dumps(binding[key.strip('"')], separators=(",", ":"))
        text = text.replace(f'{key}:{old}', mutation)
    report.with_suffix(".identity.json").write_text(text, encoding="utf-8")
    with pytest.raises(InvalidArchiveBinding):
        read_binding(root, report, raw)


def test_stale_binding_and_oversized_metadata_refuse(tmp_path: Path) -> None:
    root, report, raw, binding = _bound_report(tmp_path)
    sidecar = report.with_suffix(".identity.json")
    sidecar.write_text(encode_binding(binding), encoding="utf-8")
    with pytest.raises(InvalidArchiveBinding):
        read_binding(root, report, raw + b"changed")
    sidecar.write_bytes(b" " * (8 * 1024 + 1))
    with pytest.raises(InvalidArchiveBinding):
        read_binding(root, report, raw)


def test_candidate_directory_disagreement_refuses(tmp_path: Path) -> None:
    root, report, raw, binding = _bound_report(tmp_path)
    binding["identity"]["candidate_id"] = "other-candidate"
    with pytest.raises(InvalidArchiveBinding):
        make_binding(root, report, raw, binding["identity"])
