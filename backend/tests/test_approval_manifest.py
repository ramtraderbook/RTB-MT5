"""Tests for `rtb.campaign.manifest` (Phase 6 PR1, change
`phase-6-approved-package-freezing`).

Mandatory RED tests: written before `rtb/campaign/manifest.py` existed.
At that point every test in this file failed at collection
(`ModuleNotFoundError: No module named 'rtb.campaign.manifest'`). They
now pass against the implementation.

The oracle tests below are deliberately HAND-DERIVED, not golden-only
(the Monte-Carlo lesson, Engram `rtb-mt5/gate-aggregate-trust-
hardening`): `_EXPECTED_CANONICAL_JSON` is a literal string typed out
by hand from the fixture values below, field by field, in the
alphabetical key order `json.dumps(..., sort_keys=True)` produces --
never computed by calling `canonical_manifest_json()` on the builder's
own output and asserting it equals itself. `_EXPECTED_SHA256` is
likewise computed independently, via stdlib `hashlib.sha256()` against
that SAME hand-typed literal -- never via `package_sha256()` reflexively
checked against its own input.
"""

from __future__ import annotations

import dataclasses
import hashlib
import json

import pytest

from rtb.campaign.manifest import (
    MANIFEST_VERSION,
    build_manifest,
    canonical_manifest_json,
    hash_ea_source,
    package_sha256,
    validate_code_sha256,
)
from rtb.storage.campaigns import (
    Campaign,
    Candidate,
    MonteCarloResultRecord,
    OOSResult,
    SensitivityResultRecord,
    WalkForwardResultRecord,
)
from rtb.storage.repositories import Strategy

_VALID_CODE_SHA256 = "a" * 64


def _strategy() -> Strategy:
    return Strategy(
        id=1,
        strategy_id="strat_a",
        version=1,
        magic_number=1001,
        symbol="EURUSD",
        timeframe="M15",
        created_at_utc="2020-01-01T00:00:00Z",
    )


def _campaign() -> Campaign:
    return Campaign(
        id=1,
        campaign_id="camp_a",
        spec_json="{}",
        limits_json="{}",
        train_start_utc="2020-01-01T00:00:00Z",
        train_end_utc="2021-01-01T00:00:00Z",
        validation_start_utc="2021-01-01T00:00:00Z",
        validation_end_utc="2021-06-01T00:00:00Z",
        oos_start_utc="2021-06-01T00:00:00Z",
        oos_end_utc="2022-01-01T00:00:00Z",
        state="ACTIVE",
        created_at_utc="2020-01-01T00:00:00Z",
    )


def _candidate() -> Candidate:
    return Candidate(
        id=1,
        campaign_id=1,
        candidate_id="cand_a",
        state="MONTE_CARLO_PASSED",
        params_json='{"period":14}',
        lineage_strategy_id="strat_a",
        generation=1,
        optimization_passes=2,
        parameter_count=5,
        complexity_score=1.5,
        created_at_utc="2020-01-02T00:00:00Z",
    )


def _oos() -> OOSResult:
    return OOSResult(
        id=1,
        campaign_id=1,
        candidate_id=1,
        backtest_id=None,
        passed=True,
        metrics_json="{}",
        recorded_at_utc="2020-01-03T00:00:00Z",
    )


def _walk_forward() -> WalkForwardResultRecord:
    return WalkForwardResultRecord(
        id=1,
        candidate_id=1,
        fold_windows_json="[]",
        fold_metrics_json="[]",
        profitable_fold_fraction=0.8,
        max_fold_profit_share=0.3,
        passed=True,
        provenance_json="{}",
        provenance_sha256=hashlib.sha256(b"{}").hexdigest(),
        recorded_at_utc="2020-01-04T00:00:00Z",
    )


def _sensitivity() -> SensitivityResultRecord:
    return SensitivityResultRecord(
        id=1,
        candidate_id=1,
        base_params_json="{}",
        grid_points_json="[]",
        grid_metrics_json="[]",
        robust_point_fraction=0.9,
        baseline_net_profit=100.0,
        evaluation_from_utc="2020-01-01",
        evaluation_to_utc="2020-05-31",
        passed=True,
        recorded_at_utc="2020-01-05T00:00:00Z",
    )


def _monte_carlo() -> MonteCarloResultRecord:
    return MonteCarloResultRecord(
        id=1,
        candidate_id=1,
        backtest_id=None,
        passed=True,
        real_max_drawdown=50.0,
        result_json="{}",
        recorded_at_utc="2020-01-06T00:00:00Z",
    )


def _build(**overrides: object) -> dict[str, object]:
    kwargs: dict[str, object] = {
        "strategy": _strategy(),
        "campaign": _campaign(),
        "candidate": _candidate(),
        "code_sha256": _VALID_CODE_SHA256,
        "oos": _oos(),
        "walk_forward": _walk_forward(),
        "sensitivity": _sensitivity(),
        "monte_carlo": _monte_carlo(),
    }
    kwargs.update(overrides)
    return build_manifest(**kwargs)  # type: ignore[arg-type]


# Hand-typed, field-by-field, alphabetical-key literal for the fixture
# above -- see the module docstring for why this is independent of
# `canonical_manifest_json()`'s own implementation.
_EXPECTED_CANONICAL_JSON = (
    '{"candidate":{"campaign_id":"camp_a","candidate_id":"cand_a",'
    '"complexity_score":"1.5","created_at_utc":"2020-01-02T00:00:00Z",'
    '"generation":1,"optimization_passes":2,"parameter_count":5,'
    '"params_json":"{\\"period\\":14}"},'
    '"code_sha256":"' + _VALID_CODE_SHA256 + '",'
    '"evidence":{'
    '"monte_carlo":{"passed":1,"real_max_drawdown":"50.0",'
    '"recorded_at_utc":"2020-01-06T00:00:00Z","result_json":"{}"},'
    '"oos":{"metrics_json":"{}","passed":1,'
    '"recorded_at_utc":"2020-01-03T00:00:00Z"},'
    '"sensitivity":{"base_params_json":"{}","baseline_net_profit":"100.0",'
    '"evaluation_from_utc":"2020-01-01","evaluation_to_utc":"2020-05-31",'
    '"grid_metrics_json":"[]","grid_points_json":"[]","passed":1,'
    '"recorded_at_utc":"2020-01-05T00:00:00Z","robust_point_fraction":"0.9"},'
    '"walk_forward":{"fold_metrics_json":"[]","fold_windows_json":"[]",'
    '"max_fold_profit_share":"0.3","passed":1,'
    '"profitable_fold_fraction":"0.8",'
    '"recorded_at_utc":"2020-01-04T00:00:00Z"}'
    '},'
    '"identity":{"magic_number":1001,"strategy_id":"strat_a","symbol":"EURUSD",'
    '"timeframe":"M15","version":1},'
    '"manifest_version":1}'
)

_EXPECTED_SHA256 = hashlib.sha256(_EXPECTED_CANONICAL_JSON.encode("utf-8")).hexdigest()


class TestHandDerivedOracle:
    """Task 2.1: byte-for-byte canonical JSON and sha256, checked
    against an INDEPENDENTLY hand-typed literal, never the builder's own
    output reflexively re-serialized."""

    def test_canonical_json_matches_hand_derived_literal(self) -> None:
        manifest = _build()
        assert canonical_manifest_json(manifest) == _EXPECTED_CANONICAL_JSON

    def test_package_sha256_matches_independent_hashlib_oracle(self) -> None:
        manifest = _build()
        canonical = canonical_manifest_json(manifest)
        assert package_sha256(canonical.encode("utf-8")) == _EXPECTED_SHA256
        # Sanity: the literal used to derive the oracle is itself exactly
        # what the builder produces (proven above) -- this assertion
        # re-confirms hashlib.sha256 applied to that literal is the SAME
        # digest as hashlib.sha256 applied to a fresh json.dumps() of an
        # independently-constructed equal dict, i.e. the oracle is not
        # accidentally pinned to some other string.
        rebuilt = json.dumps(
            json.loads(_EXPECTED_CANONICAL_JSON), sort_keys=True, separators=(",", ":")
        )
        assert hashlib.sha256(rebuilt.encode("utf-8")).hexdigest() == _EXPECTED_SHA256

    def test_manifest_version_is_one(self) -> None:
        assert MANIFEST_VERSION == 1
        assert _build()["manifest_version"] == 1


class TestDeterminism:
    """Task 2.2: same inputs -> byte-identical output, repeated calls
    and shuffled dict insertion order alike; any single field change ->
    a different hash."""

    def test_repeated_calls_are_byte_identical(self) -> None:
        first = canonical_manifest_json(_build())
        second = canonical_manifest_json(_build())
        assert first == second
        assert package_sha256(first.encode("utf-8")) == package_sha256(second.encode("utf-8"))

    def test_shuffled_manifest_dict_insertion_order_is_byte_identical(self) -> None:
        manifest = _build()
        shuffled = {key: manifest[key] for key in reversed(list(manifest.keys()))}
        assert canonical_manifest_json(manifest) == canonical_manifest_json(shuffled)

    @pytest.mark.parametrize(
        "override",
        [
            {"code_sha256": "b" * 64},
            {"candidate": dataclasses.replace(_candidate(), generation=99)},
        ],
    )
    def test_field_change_produces_a_different_hash(self, override: dict[str, object]) -> None:
        baseline = package_sha256(canonical_manifest_json(_build()).encode("utf-8"))
        changed = package_sha256(canonical_manifest_json(_build(**override)).encode("utf-8"))
        assert baseline != changed


class TestHashEASource:
    """Task 2.3: streamed hash equals a stdlib hashlib.sha256 oracle
    over the same bytes; empty/oversize files fail closed BEFORE any
    read; the file itself is never mutated."""

    def test_hash_matches_hashlib_oracle(self, tmp_path) -> None:
        content = b"//+------------------------------------------------------------------+\n" * 100
        path = tmp_path / "EA.mq5"
        path.write_bytes(content)

        digest = hash_ea_source(path)

        assert digest == hashlib.sha256(content).hexdigest()

    def test_same_file_same_hash(self, tmp_path) -> None:
        path = tmp_path / "EA.mq5"
        path.write_bytes(b"identical content")
        assert hash_ea_source(path) == hash_ea_source(path)

    def test_modified_file_different_hash(self, tmp_path) -> None:
        path = tmp_path / "EA.mq5"
        path.write_bytes(b"version one")
        before = hash_ea_source(path)
        path.write_bytes(b"version two")
        after = hash_ea_source(path)
        assert before != after

    def test_empty_file_fails_closed(self, tmp_path) -> None:
        path = tmp_path / "empty.mq5"
        path.write_bytes(b"")
        with pytest.raises(ValueError, match="empty"):
            hash_ea_source(path)

    def test_oversize_file_fails_closed_before_read(self, tmp_path, monkeypatch) -> None:
        path = tmp_path / "huge.mq5"
        path.write_bytes(b"x")  # tiny real file on disk

        import rtb.campaign.manifest as manifest_module

        monkeypatch.setattr(manifest_module, "_MAX_EA_SOURCE_SIZE_BYTES", 0)

        with pytest.raises(ValueError, match="exceeding"):
            hash_ea_source(path)

    def test_file_growing_past_bound_during_read_fails_closed(self, tmp_path, monkeypatch) -> None:
        """Judgment Day Fix 4: the size bound is race-free -- a file that
        passes the `stat()`-before-open check but whose TOTAL streamed
        bytes exceed `_MAX_EA_SOURCE_SIZE_BYTES` (simulating growth
        after `stat()`, e.g. a concurrent writer) still fails closed, via
        the running cumulative read counter, not just the pre-read
        `stat()` check. `Path.open()` is patched -- for THIS path only --
        to hand back content bigger than `stat()` reported, mirroring
        what a real post-stat() write would produce without depending on
        an actual OS-level race."""
        import io
        from pathlib import Path as PathlibPath

        import rtb.campaign.manifest as manifest_module

        path = tmp_path / "growing.mq5"
        path.write_bytes(b"z" * 10)  # stat() observes only 10 bytes -- within bound

        monkeypatch.setattr(manifest_module, "_MAX_EA_SOURCE_SIZE_BYTES", 20)

        real_open = PathlibPath.open

        def fake_open(self: PathlibPath, *args: object, **kwargs: object) -> object:
            if self == path:
                return io.BytesIO(b"z" * 100)
            return real_open(self, *args, **kwargs)

        monkeypatch.setattr(PathlibPath, "open", fake_open)

        with pytest.raises(ValueError, match="grew past"):
            hash_ea_source(path)

    def test_hash_does_not_mutate_file_mtime_or_content(self, tmp_path) -> None:
        path = tmp_path / "EA.mq5"
        path.write_bytes(b"stable content")
        mtime_before = path.stat().st_mtime_ns
        content_before = path.read_bytes()

        hash_ea_source(path)

        assert path.stat().st_mtime_ns == mtime_before
        assert path.read_bytes() == content_before


class TestCodeSha256FormatGuard:
    """Task 2.4: non-64-hex/uppercase/short strings raise ValueError,
    both directly via `validate_code_sha256()` and through
    `build_manifest()`."""

    @pytest.mark.parametrize(
        "bad_value",
        [
            "A" * 64,  # uppercase
            "a" * 63,  # too short
            "a" * 65,  # too long
            "g" * 64,  # non-hex character
            "",
            "not-a-hash-at-all",
        ],
    )
    def test_validate_code_sha256_rejects_malformed_input(self, bad_value: str) -> None:
        with pytest.raises(ValueError):
            validate_code_sha256(bad_value)

    def test_validate_code_sha256_accepts_well_formed_input(self) -> None:
        validate_code_sha256(_VALID_CODE_SHA256)  # does not raise

    def test_build_manifest_rejects_malformed_code_sha256(self) -> None:
        with pytest.raises(ValueError):
            _build(code_sha256="not-valid")
