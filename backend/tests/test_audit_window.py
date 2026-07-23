"""Tests for `rtb.audit.window` (change `phase-8a-api-hardening`, Phase 1):
behavior-preserving extraction of canonical-UTC window-bound parsing out
of `rtb.audit.runner`'s private surface into a shared public module both
`rtb.audit.runner` and `rtb.api.models` consume (spec `web-api`,
requirement "Window-Parsing Refactor Is Behavior-Preserving")."""

from __future__ import annotations

from datetime import UTC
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


class TestParseCanonicalUtcCoverageGaps:
    """`jd-fix-round-9`, G7: additional behaviour coverage for surface
    the original test class above left untested -- boundary years,
    case sensitivity, whitespace, the `+00:00`/`Z` equivalence (already
    partly covered above; re-asserted here alongside its lowercase-`z`
    counterpart for contrast), the space-separator variant (likewise),
    and clearly malformed shapes. Every case asserts accept-vs-reject
    behaviourally (via `InvalidWindowBoundError` or the canonical
    rendering), never an implementation detail of `datetime.fromisoformat()`
    itself."""

    def test_accepts_year_one_boundary(self) -> None:
        """The smallest year `datetime` can represent at all.

        `jd-fix-round-9`, C6: asserts the PARSED instant's fields
        directly rather than a `strftime(CANONICAL_UTC_FORMAT)`-rendered
        string -- C-library `%Y` zero-padding for years < 1000 is
        platform-dependent (glibc renders unpadded, e.g. `1` not
        `0001`), so a rendered-string assertion here would be
        Windows-only and could fail on a Linux runner even though
        `parse_canonical_utc()` itself behaves identically everywhere."""
        parsed = parse_canonical_utc("0001-01-01T00:00:00Z")
        assert parsed.year == 1
        assert parsed.month == 1
        assert parsed.day == 1
        assert parsed.hour == 0
        assert parsed.minute == 0
        assert parsed.second == 0
        assert parsed.microsecond == 0
        assert parsed.tzinfo is UTC

    def test_accepts_small_year_below_four_digits_padded(self) -> None:
        """`jd-fix-round-9`, C6: see `test_accepts_year_one_boundary`'s
        docstring above for why this asserts parsed fields, not a
        rendered string."""
        parsed = parse_canonical_utc("0999-12-31T23:59:59Z")
        assert parsed.year == 999
        assert parsed.month == 12
        assert parsed.day == 31
        assert parsed.hour == 23
        assert parsed.minute == 59
        assert parsed.second == 59
        assert parsed.microsecond == 0
        assert parsed.tzinfo is UTC

    def test_rejects_lowercase_z_suffix(self) -> None:
        """`datetime.fromisoformat()` only recognizes the uppercase `Z`
        UTC designator -- a lowercase `z` is not accepted, and this
        module never lowercases/normalizes it first."""
        with pytest.raises(InvalidWindowBoundError):
            parse_canonical_utc("2020-01-01T00:00:00z")

    def test_rejects_leading_whitespace(self) -> None:
        with pytest.raises(InvalidWindowBoundError):
            parse_canonical_utc(" 2020-01-01T00:00:00Z")

    def test_rejects_trailing_whitespace(self) -> None:
        with pytest.raises(InvalidWindowBoundError):
            parse_canonical_utc("2020-01-01T00:00:00Z ")

    def test_plus_zero_offset_and_z_suffix_normalize_identically(self) -> None:
        """The `+00:00` and `Z` spellings of the exact same UTC instant
        must render to the byte-identical canonical string -- this is
        what makes the two indistinguishable for the membership filter
        and `compute_audit_hash()` downstream."""
        via_z = parse_canonical_utc("2020-06-15T12:30:45Z")
        via_offset = parse_canonical_utc("2020-06-15T12:30:45+00:00")
        assert (
            via_z.strftime(CANONICAL_UTC_FORMAT)
            == via_offset.strftime(CANONICAL_UTC_FORMAT)
            == "2020-06-15T12:30:45Z"
        )

    def test_space_separator_and_t_separator_normalize_identically(self) -> None:
        via_t = parse_canonical_utc("2020-06-15T12:30:45Z")
        via_space = parse_canonical_utc("2020-06-15 12:30:45Z")
        assert (
            via_t.strftime(CANONICAL_UTC_FORMAT)
            == via_space.strftime(CANONICAL_UTC_FORMAT)
            == "2020-06-15T12:30:45Z"
        )

    def test_rejects_empty_string(self) -> None:
        with pytest.raises(InvalidWindowBoundError):
            parse_canonical_utc("")

    def test_rejects_date_only_no_time_component(self) -> None:
        with pytest.raises(InvalidWindowBoundError):
            parse_canonical_utc("2020-01-01")

    def test_rejects_out_of_range_month(self) -> None:
        with pytest.raises(InvalidWindowBoundError):
            parse_canonical_utc("2020-13-01T00:00:00Z")

    def test_rejects_slash_separated_date(self) -> None:
        with pytest.raises(InvalidWindowBoundError):
            parse_canonical_utc("2020/01/01T00:00:00Z")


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
