"""Tests for `rtb.audit.window` (change `phase-8a-api-hardening`, Phase 1):
behavior-preserving extraction of canonical-UTC window-bound parsing out
of `rtb.audit.runner`'s private surface into a shared public module both
`rtb.audit.runner` and `rtb.api.models` consume (spec `web-api`,
requirement "Window-Parsing Refactor Is Behavior-Preserving")."""

from __future__ import annotations

from pathlib import Path

import pytest

from rtb.audit.window import CANONICAL_UTC_FORMAT, InvalidWindowBoundError, parse_canonical_utc


class TestParseCanonicalUtc:
    def test_accepts_canonical_utc_instant(self) -> None:
        parsed = parse_canonical_utc("2020-01-01T00:00:00Z")
        assert parsed.strftime(CANONICAL_UTC_FORMAT) == "2020-01-01T00:00:00Z"

    def test_accepts_non_canonical_explicit_zero_offset_spelling(self) -> None:
        """Bugfix, `jd-fix-round-1` FIX-C: `parse_canonical_utc()`
        intentionally accepts the explicit `+00:00` zero-UTC-offset
        spelling (rejected only when the offset is NON-zero, per
        `test_rejects_non_utc_offset` below) -- proven directly here,
        rather than only transitively via a `run_audit()`-level test,
        that it normalizes to the exact same canonical rendering as the
        `...Z` spelling."""
        parsed = parse_canonical_utc("2020-01-01T00:00:00+00:00")
        assert parsed.strftime(CANONICAL_UTC_FORMAT) == "2020-01-01T00:00:00Z"

    def test_accepts_non_canonical_space_separated_spelling(self) -> None:
        """Bugfix, `jd-fix-round-1` FIX-C: `datetime.fromisoformat()`
        (which `parse_canonical_utc()` delegates to) also accepts a
        space separator in place of the `T` -- as long as the rest of
        the instant is still an exact, zero-offset UTC value, this is
        accepted and normalizes identically to the canonical spelling."""
        parsed = parse_canonical_utc("2020-01-01 00:00:00Z")
        assert parsed.strftime(CANONICAL_UTC_FORMAT) == "2020-01-01T00:00:00Z"

    def test_rejects_naive_datetime(self) -> None:
        with pytest.raises(InvalidWindowBoundError):
            parse_canonical_utc("2020-01-01T00:00:00")

    def test_rejects_non_utc_offset(self) -> None:
        with pytest.raises(InvalidWindowBoundError):
            parse_canonical_utc("2020-01-01T00:00:00+02:00")

    def test_rejects_sub_second_precision(self) -> None:
        with pytest.raises(InvalidWindowBoundError):
            parse_canonical_utc("2020-01-01T00:00:00.123456Z")

    def test_rejects_malformed_text(self) -> None:
        with pytest.raises(InvalidWindowBoundError):
            parse_canonical_utc("not-a-timestamp")

    def test_error_is_a_value_error(self) -> None:
        assert issubclass(InvalidWindowBoundError, ValueError)


class TestModelsDoesNotReachIntoRunnerPrivates:
    """Structural scan: `rtb.api.models` must consume the shared public
    `rtb.audit.window` module directly, never `rtb.audit.runner`'s
    private parser (spec `web-api`, requirement "Window-Parsing Refactor
    Is Behavior-Preserving")."""

    def test_models_source_has_no_runner_import_or_private_symbol(self) -> None:
        models_path = Path(__file__).resolve().parents[1] / "src" / "rtb" / "api" / "models.py"
        source = models_path.read_text(encoding="utf-8")
        assert "rtb.audit.runner" not in source
        assert "_parse_canonical_utc" not in source
