"""The research binding may come from a file, and what that must not change.

An MCP stdio server is spawned by its CLIENT, which reads `.mcp.json`
once when the agent session opens and holds that argument vector for the
session's life. Measured on this machine: editing the file does nothing
to an open session, and killing the server brings it back from the
CACHED spec, still bound to the old campaign. Four agent sessions were
running bound to a campaign the file had not named for a day.

So the seven research flags may now be omitted and supplied by
`config/active-research.json`, which the server reads at PROCESS START.
These tests are about the boundary of that: what it fills, what it
refuses, and above all what it must NOT weaken -- the mode rule and the
required-flag refusal are safety gates, and "where a value may come
from" must not become "whether a value is required".
"""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path
from types import SimpleNamespace

import pytest

from rtb.mcp.active_binding import (
    ActiveBindingError,
    default_binding_path,
    load_active_binding,
    merge_into,
)

_COMPLETE = {
    "campaign_id": "20260805-eurusd-h1-turtle-donchian-001",
    "symbol": "EURUSD",
    "period": "H1",
    "from_date": "2017-10-10",
    "to_date": "2025-01-01",
    "min_trades": 30,
    "staging_root": "C:/MT5/Research-01/MQL5/Experts",
}


def _namespace(**overrides: object) -> SimpleNamespace:
    values = dict.fromkeys(_COMPLETE, None)
    values.update(overrides)
    return SimpleNamespace(**values)


def _write(tmp_path: Path, document: object) -> Path:
    path = tmp_path / "active-research.json"
    path.write_text(json.dumps(document), encoding="utf-8")
    return path


class TestItFillsWhatTheCommandLineOmitted:
    def test_every_field_is_taken_when_none_was_given(self, tmp_path: Path) -> None:
        args = _namespace()
        taken = merge_into(args, load_active_binding(_write(tmp_path, _COMPLETE)))

        assert set(taken) == set(_COMPLETE)
        assert args.campaign_id == _COMPLETE["campaign_id"]
        assert args.staging_root == _COMPLETE["staging_root"]

    def test_the_command_line_wins(self, tmp_path: Path) -> None:
        """An explicit flag is a statement about THIS invocation; the file
        is a standing default. A file that could override the command
        line would make an explicit run unreproducible."""
        args = _namespace(campaign_id="explicit-on-the-command-line")
        taken = merge_into(args, load_active_binding(_write(tmp_path, _COMPLETE)))

        assert args.campaign_id == "explicit-on-the-command-line"
        assert "campaign_id" not in taken

    def test_a_partial_file_fills_only_what_it_declares(self, tmp_path: Path) -> None:
        """Per-field, not all-or-nothing: pinning the campaign while
        keeping the window on the command line is a reasonable thing to
        want, and what stays REQUIRED is unchanged."""
        args = _namespace()
        taken = merge_into(
            args, load_active_binding(_write(tmp_path, {"campaign_id": "only-this"}))
        )

        assert taken == ("campaign_id",)
        assert args.symbol is None
        assert args.min_trades is None

    def test_a_missing_file_is_not_an_error(self, tmp_path: Path) -> None:
        """The ordinary state of a machine that supplies everything on the
        command line. Distinct from a file that exists and cannot be
        used, which refuses."""
        binding = load_active_binding(tmp_path / "nothing-here.json")
        args = _namespace()

        assert merge_into(args, binding) == ()
        assert args.campaign_id is None


class TestTheValuesGetTheirFlagsOwnConversion:
    """A FILE IS NOT A COMMAND LINE.

    argparse runs `type=date.fromisoformat` on `--from-date` and
    `type=int` on `--min-trades`. A first version of this module set the
    raw JSON value, so the server bound cleanly and then died three
    frames away with `'<=' not supported between instances of 'str' and
    'datetime.date'` inside the evidence-window check -- a message
    naming nothing that would lead a reader here.
    """

    def test_dates_arrive_as_dates(self, tmp_path: Path) -> None:
        args = _namespace()
        merge_into(args, load_active_binding(_write(tmp_path, _COMPLETE)))

        assert args.from_date == date(2017, 10, 10)
        assert args.to_date == date(2025, 1, 1)

    def test_min_trades_arrives_as_an_int(self, tmp_path: Path) -> None:
        args = _namespace()
        merge_into(args, load_active_binding(_write(tmp_path, {"min_trades": "30"})))

        assert args.min_trades == 30

    def test_a_value_the_flag_would_reject_is_refused_here(self, tmp_path: Path) -> None:
        """Refused at the merge, naming the FILE and the FIELD -- rather
        than propagating an unconvertible value into the launcher, where
        the failure surfaces somewhere that mentions neither."""
        args = _namespace()
        binding = load_active_binding(_write(tmp_path, {"from_date": "not-a-date"}))

        with pytest.raises(ActiveBindingError, match="from-date"):
            merge_into(args, binding)


class TestItRefusesRatherThanIgnores:
    """A file the operator wrote and this could not honour is a fact they
    are entitled to hear. Silently falling back to "no binding" leaves
    them reading a file that plainly names the campaign while the server
    reports it missing."""

    def test_unparsable_json(self, tmp_path: Path) -> None:
        path = tmp_path / "active-research.json"
        path.write_text("{not json", encoding="utf-8")

        with pytest.raises(ActiveBindingError, match="not valid JSON"):
            load_active_binding(path)

    def test_a_document_that_is_not_an_object(self, tmp_path: Path) -> None:
        with pytest.raises(ActiveBindingError, match="JSON object"):
            load_active_binding(_write(tmp_path, ["campaign_id"]))

    def test_an_unknown_key(self, tmp_path: Path) -> None:
        """THE TYPO CASE, and the reason this is not tolerant. A file
        declaring `campain_id` would otherwise leave the server exiting
        with "requires --campaign-id" while the operator stares at a file
        that names it."""
        with pytest.raises(ActiveBindingError, match="campain_id"):
            load_active_binding(_write(tmp_path, {"campain_id": "x"}))

    def test_a_null_value(self, tmp_path: Path) -> None:
        """`null` is not a value. Omitting the key means "leave it to the
        command line"; writing null looks like a declaration and would
        silently behave as an omission."""
        with pytest.raises(ActiveBindingError, match="null"):
            load_active_binding(_write(tmp_path, {"campaign_id": None}))


class TestTheFieldSetTracksTheFlagSet:
    def test_it_is_exactly_the_research_required_flags(self) -> None:
        """A flag added to `_RESEARCH_REQUIRED_FLAGS` and forgotten here
        would be required on the command line with NO way to declare it,
        which reads to the operator as the file simply not working. Pinned
        rather than trusted to review."""
        from rtb.mcp.__main__ import _RESEARCH_REQUIRED_FLAGS
        from rtb.mcp.active_binding import _FIELDS

        assert set(_FIELDS) == {dest for _flag, dest in _RESEARCH_REQUIRED_FLAGS}

    def test_the_default_path_is_inside_the_checkout(self) -> None:
        assert default_binding_path(Path("/repo")) == Path(
            "/repo/config/active-research.json"
        )


class TestTheSafetyGatesAreUnCHANGED:
    """The point of the whole change is WHERE a value may come from. What
    is required, and which mode may receive it, must not move."""

    def test_a_research_terminal_still_refuses_when_nothing_supplies_a_flag(
        self, tmp_path: Path
    ) -> None:
        from rtb.mcp.__main__ import _build_parser, _validate_cross_flags
        from rtb.registry.models import Mode

        parser = _build_parser()
        args = parser.parse_args(
            ["--terminal-id", "research_01", "--db", "x", "--registry", "y"]
        )
        merge_into(args, load_active_binding(tmp_path / "absent.json"))

        with pytest.raises(SystemExit):
            _validate_cross_flags(parser, args, Mode.RESEARCH)

    def test_an_audit_terminal_still_refuses_a_flag_the_FILE_supplied(
        self, tmp_path: Path
    ) -> None:
        """THE ONE THAT MATTERS MOST. A standing file must not silently
        grant a research-only flag to a terminal whose mode forbids it --
        which is why the merge runs BEFORE the mode check, so the rule
        judges the resolved values rather than the command line alone."""
        from rtb.mcp.__main__ import _build_parser, _validate_cross_flags
        from rtb.registry.models import Mode

        parser = _build_parser()
        args = parser.parse_args(
            ["--terminal-id", "darwinex_demo", "--db", "x", "--registry", "y"]
        )
        merge_into(args, load_active_binding(_write(tmp_path, _COMPLETE)))

        with pytest.raises(SystemExit):
            _validate_cross_flags(parser, args, Mode.AUDIT_READONLY)
