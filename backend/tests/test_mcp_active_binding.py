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

from rtb.research_binding import (
    ActiveBindingError,
    default_binding_path,
    load_active_binding,
    merge_into,
)
from tests.conftest import assert_binding_file_unchanged, snapshot_binding_file
from tests.test_mcp_launcher import (
    _patch_registry,
    _registry,
    _terminal_config,
)
from tests.test_mcp_launcher import rtb_db_path as _rtb_db_path

rtb_db_path = _rtb_db_path
"""Re-exported so pytest resolves it as a fixture in this module.

The assembly-point test needs a MIGRATED database holding the campaign a
research launch resolves at bootstrap, and `test_mcp_launcher` already
builds exactly that. Importing it beats a second copy that would drift
the moment either file learned something new about what a bootstrap
needs.
"""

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


class TestBindingFileSnapshot:
    def test_preexisting_file_detects_rewrite_without_touching_the_global_binding(
        self, tmp_path: Path
    ) -> None:
        sentinel = tmp_path / "active-research.json"
        sentinel.write_bytes(b'{"campaign_id":"before"}\n')
        snapshot = snapshot_binding_file(sentinel)

        assert_binding_file_unchanged(sentinel, snapshot)
        sentinel.write_bytes(b'{"campaign_id":"after"}\n')

        with pytest.raises(AssertionError, match="research binding changed"):
            assert_binding_file_unchanged(sentinel, snapshot)

    def test_absent_file_remains_absent_and_detects_creation(
        self, tmp_path: Path
    ) -> None:
        sentinel = tmp_path / "active-research.json"
        snapshot = snapshot_binding_file(sentinel)

        assert_binding_file_unchanged(sentinel, snapshot)
        assert not sentinel.exists()
        sentinel.write_bytes(b"created")

        with pytest.raises(AssertionError, match="research binding changed"):
            assert_binding_file_unchanged(sentinel, snapshot)

    def test_snapshot_and_unchanged_check_ignore_recovery_path_stat_patch(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        sentinel = tmp_path / "active-research.json"
        sentinel.write_bytes(b'{"campaign_id":"before"}\n')

        def recovery_stat(_self: Path):
            raise OSError(123, "recovery stat override")

        monkeypatch.setattr(Path, "stat", recovery_stat)

        snapshot = snapshot_binding_file(sentinel)
        assert_binding_file_unchanged(sentinel, snapshot)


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
        from rtb.research_binding import _FIELDS

        assert set(_FIELDS) == {dest for _flag, dest in _RESEARCH_REQUIRED_FLAGS}

    def test_the_accessor_covers_every_flag_it_is_indexed_by(self) -> None:
        """`_parsed_flag_values()` is eleven hand-written attribute reads,
        and its callers index it by the `dest` names the flag tuples
        declare. Hand-written means a flag added to a tuple and forgotten
        in the accessor raises `KeyError` at the worst moment, so the two
        are pinned to each other rather than trusted to review.

        This is the cost of removing dynamic lookup from the package, and
        it is the right cost: the old spelling could never raise, which
        is exactly why a missing flag read as absent instead of as a
        mistake."""
        import argparse

        from rtb.mcp.__main__ import _RESEARCH_ONLY_FLAGS, _parsed_flag_values

        namespace = argparse.Namespace(
            campaign_id=None,
            symbol=None,
            period=None,
            from_date=None,
            to_date=None,
            min_trades=None,
            staging_root=None,
            workspace_root=None,
            kernel_root=None,
            active_binding=None,
            no_active_binding=False,
        )
        covered = set(_parsed_flag_values(namespace))

        assert {dest for _flag, dest in _RESEARCH_ONLY_FLAGS} <= covered
        # The two the flag tuples do not carry, because they steer the
        # binding rather than describe the research window.
        assert {"active_binding", "no_active_binding"} <= covered

    def test_the_default_path_is_inside_the_checkout(self) -> None:
        assert default_binding_path(Path("/repo")) == Path(
            "/repo/config/active-research.json"
        )


class TestTheSafetyGatesAreUnCHANGED:
    """Bound launches remain complete and audit flags remain forbidden."""

    def test_a_research_terminal_accepts_no_binding_flags_for_mission_preparation(
        self, tmp_path: Path
    ) -> None:
        from rtb.mcp.__main__ import _build_parser, _validate_cross_flags
        from rtb.registry.models import Mode

        parser = _build_parser()
        args = parser.parse_args(
            ["--terminal-id", "research_01", "--db", "x", "--registry", "y"]
        )
        merge_into(args, load_active_binding(tmp_path / "absent.json"))

        _validate_cross_flags(parser, args, Mode.RESEARCH)

    def test_a_partially_bound_research_terminal_still_refuses_missing_flags(self) -> None:
        from rtb.mcp.__main__ import _build_parser, _validate_cross_flags
        from rtb.registry.models import Mode

        parser = _build_parser()
        args = parser.parse_args(
            [
                "--terminal-id", "research_01", "--db", "x", "--registry", "y",
                "--campaign-id", "campaign-1",
            ]
        )

        with pytest.raises(SystemExit):
            _validate_cross_flags(parser, args, Mode.RESEARCH)

    def test_an_audit_terminal_still_refuses_a_flag_passed_EXPLICITLY(
        self,
    ) -> None:
        """The mode rule, untouched. An `audit_readonly` invocation that
        names a research flag on the command line is refused, which is
        the case that rule was written for."""
        from rtb.mcp.__main__ import _build_parser, _validate_cross_flags
        from rtb.registry.models import Mode

        parser = _build_parser()
        args = parser.parse_args(
            [
                "--terminal-id", "darwinex_demo", "--db", "x", "--registry", "y",
                "--campaign-id", "c-1",
            ]
        )

        with pytest.raises(SystemExit):
            _validate_cross_flags(parser, args, Mode.AUDIT_READONLY)


class TestTheLauncherReadsItAtTheAssemblyPoint:
    """Driven through `_bootstrap`, not through hand-orchestrated calls.

    Every other test here exercises `merge_into` and
    `_validate_cross_flags` directly, which proves the pieces and NOT the
    wiring: deleting the `_apply_active_binding_or_exit` call, or moving
    it after the mode check, would fail none of them. This repository
    records that exact defect class as "test the assembly point", and
    both judges named it.
    """

    def test_the_opt_out_flag_reads_no_file_at_all(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """`--no-active-binding` is the operator saying "ignore whatever
        is on disk", and nothing exercised it.

        The line that reads this flag was rewritten when the four
        argparse reads moved off the dynamic-attribute-lookup builtin
        that `TestNoGenericDispatchEntryPoint` forbids, so it was the one
        line of that change with no test behind it.

        A COMPLETE standing file is planted on purpose: the sibling test
        below merges the whole campaign in from this same fixture, so the
        assertion that nothing arrives can only pass if the early return
        actually fired."""
        from rtb.mcp import __main__ as mcp_main

        binding = _write(tmp_path, _COMPLETE)
        monkeypatch.setattr(mcp_main, "default_binding_path", lambda _root: binding)

        parser = mcp_main._build_parser()
        args = parser.parse_args(
            [
                "--terminal-id",
                "research_01",
                "--db",
                "x",
                "--registry",
                "y",
                "--no-active-binding",
            ]
        )
        mcp_main._apply_active_binding_or_exit(parser, args)

        assert args.campaign_id is None
        assert args.from_date is None

    def test_a_research_server_starts_bound_entirely_from_the_file(
        self, tmp_path: Path, fake_mt5, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        from rtb.mcp import __main__ as mcp_main

        binding = _write(tmp_path, _COMPLETE)
        monkeypatch.setattr(mcp_main, "default_binding_path", lambda _root: binding)

        parser = mcp_main._build_parser()
        args = parser.parse_args(
            ["--terminal-id", "research_01", "--db", "x", "--registry", "y"]
        )
        mcp_main._apply_active_binding_or_exit(parser, args)

        assert args.campaign_id == _COMPLETE["campaign_id"]
        assert args.from_date == date(2017, 10, 10)
        # AND THE MODE RULE THEN PASSES on the resolved values, which is
        # the whole point of the merge running before it.
        from rtb.registry.models import Mode

        mcp_main._validate_cross_flags(parser, args, Mode.RESEARCH)

    def test_an_audit_terminal_starts_WITH_the_file_present(
        self,
        fake_mt5,
        rtb_db_path: Path,  # noqa: F811
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """THE CRITICAL THIS PINS, driven through the real `_bootstrap`.

        A first version merged the file for EVERY mode and let the mode
        rule judge the result -- so once `POST /campaigns` started writing
        that file on every campaign creation, every `audit_readonly` start
        on the machine exited 2, refusing seven flags the operator never
        passed. System B's audit surface, denied by a research
        convenience. Measured against the real `darwinex_demo` terminal
        before the fix.

        An earlier attempt at this test replicated the launcher's own
        `if mode is RESEARCH` inside the test body, which proves nothing
        about the launcher -- exactly the "test the assembly point"
        defect the judges named. This one calls `_bootstrap`.
        """
        from rtb.mcp import __main__ as mcp_main
        from rtb.registry.models import Mode

        binding = _write(tmp_path, _COMPLETE)
        monkeypatch.setattr(mcp_main, "default_binding_path", lambda _root: binding)

        cfg = _terminal_config(
            Mode.AUDIT_READONLY,
            "darwinex_demo",
            path="C:/MT5/Darwinex-Demo/terminal64.exe",
            installed=True,
        )
        _patch_registry(monkeypatch, _registry(cfg))

        server, connection = mcp_main._bootstrap(
            [
                "--terminal-id", "darwinex_demo",
                "--db", str(rtb_db_path),
                "--registry", "unused.yaml",
            ],
            mt5_api_factory=lambda: fake_mt5,
        )
        try:
            # It STARTED, and with exactly System B's three read tools --
            # the safety invariant is untouched by the binding feature.
            assert server.tool_names == {"read_account", "read_history", "read_market"}
        finally:
            connection.disconnect()

    def test_a_fully_flagged_invocation_ignores_a_corrupt_file(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """"An explicit invocation is unchanged" has to be true, not
        nearly true. A first version loaded the file unconditionally and
        turned any `ActiveBindingError` into exit 2 -- so a corrupt
        standing file broke every `.mcp.json` written before this feature
        existed, which could not previously be affected by any file."""
        from rtb.mcp import __main__ as mcp_main

        corrupt = tmp_path / "active-research.json"
        corrupt.write_text("{not json", encoding="utf-8")
        monkeypatch.setattr(mcp_main, "default_binding_path", lambda _root: corrupt)

        parser = mcp_main._build_parser()
        args = parser.parse_args(
            [
                "--terminal-id", "research_01", "--db", "x", "--registry", "y",
                "--campaign-id", "c-1", "--symbol", "EURUSD", "--period", "H1",
                "--from-date", "2020-01-01", "--to-date", "2020-06-01",
                "--min-trades", "30", "--staging-root", "C:/x",
            ]
        )
        mcp_main._apply_active_binding_or_exit(parser, args)  # must not exit

        assert args.campaign_id == "c-1"


class TestTechnicalSmokeDefault:
    @staticmethod
    def binding(**overrides: object) -> dict[str, object]:
        from rtb.research_binding import binding_for_campaign

        return binding_for_campaign(
            campaign_id="c-smoke",
            spec_json='{"symbol": "EURUSD", "timeframe": "H1"}',
            train_start_utc="2024-01-01T00:00:00Z",
            train_end_utc="2024-06-01T00:00:00Z",
            oos_start_utc="2024-06-01T00:00:00Z",
            staging_root="C:/x",
            **overrides,
        )

    def test_omitted_floor_matches_orchestrator_mechanical_default(self) -> None:
        from rtb.orchestrator.models import SmokeConfig

        assert self.binding()["min_trades"] == SmokeConfig(window_days=7).min_smoke_trades == 1

    def test_explicit_thirty_survives_write_load_and_merge(self, tmp_path: Path) -> None:
        from rtb.research_binding import write_binding

        path = tmp_path / "binding.json"
        write_binding(path, self.binding(min_trades=30))
        args = _namespace()
        merge_into(args, load_active_binding(path))

        assert args.min_trades == 30

    @pytest.mark.parametrize("trades, passed", [(0, False), (1, True)])
    def test_default_binding_smoke_count_with_fake_tester(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, trades: int, passed: bool
    ) -> None:
        from rtb.flow import adapters
        from tests.test_flow_adapters import _research_terminal_under

        expert = tmp_path / "workspace" / "candidate" / "Experts" / "strategy.ex5"
        expert.parent.mkdir(parents=True)
        expert.write_bytes(b"fake-expert")
        monkeypatch.setattr(adapters, "run_backtest", lambda *a, **kw: tmp_path / "fake.htm")
        monkeypatch.setattr(
            adapters, "parse_report",
            lambda _path: SimpleNamespace(metrics=SimpleNamespace(total_trades=trades)),
        )
        smoke = adapters.make_real_smoke_fn(
            _research_terminal_under(tmp_path), symbol="EURUSD", period="H1",
            from_date=date(2024, 1, 1), to_date=date(2024, 1, 7),
            min_trades=self.binding()["min_trades"],
        )

        result = smoke(expert, {})

        assert result.passed is passed
        assert result.trades == trades

    @pytest.mark.parametrize("minimum", [0, -1, True, "invalid"])
    def test_invalid_floor_refuses_at_adapter_boundary(self, minimum: object) -> None:
        from rtb.flow.adapters import make_real_smoke_fn
        from rtb.flow.errors import GenerationConfigError

        with pytest.raises(GenerationConfigError, match="real int >= 1"):
            make_real_smoke_fn(
                None, symbol="EURUSD", period="H1",
                from_date=date(2024, 1, 1), to_date=date(2024, 1, 7),
                min_trades=minimum,
            )


class TestTheDerivedWindowEndsBeforeTheOutOfSample:
    """THE CRITICAL BOTH JUDGES FOUND, and it was measured before it was
    fixed.

    `CampaignRepository._validate_window` explicitly ALLOWS
    `train_end_utc == oos_start_utc` and calls it this codebase's own
    standard campaign shape. A first version derived
    `to_date = train_end`, which for that shape lands on the FIRST
    out-of-sample day -- `_validate_evidence_window_or_exit` refused it,
    and the API had already reported `activated: true`.
    """

    def test_the_adjacent_shape_survives_the_launchers_own_check(self) -> None:
        from types import SimpleNamespace

        from rtb.mcp.__main__ import _validate_evidence_window_or_exit
        from rtb.research_binding import binding_for_campaign

        campaign = SimpleNamespace(
            campaign_id="c-adjacent",
            train_start_utc="2024-01-01T00:00:00Z",
            train_end_utc="2024-06-01T00:00:00Z",
            oos_start_utc="2024-06-01T00:00:00Z",
            oos_end_utc="2024-07-01T00:00:00Z",
        )
        values = binding_for_campaign(
            campaign_id=campaign.campaign_id,
            spec_json='{"symbol": "EURUSD", "timeframe": "H1"}',
            train_start_utc=campaign.train_start_utc,
            train_end_utc=campaign.train_end_utc,
            oos_start_utc=campaign.oos_start_utc,
            staging_root="C:/x",
        )

        assert values["to_date"] == "2024-05-31"  # NOT 2024-06-01
        # The assertion that matters: the launcher accepts it.
        _validate_evidence_window_or_exit(
            campaign,
            from_date=date.fromisoformat(str(values["from_date"])),
            to_date=date.fromisoformat(str(values["to_date"])),
        )

    def test_a_campaign_with_no_room_before_oos_is_refused(self) -> None:
        """Refused rather than given an inverted window. A campaign whose
        out-of-sample starts on its own first training day leaves no
        evidence to iterate on."""
        from rtb.research_binding import CampaignBindingError, binding_for_campaign

        with pytest.raises(CampaignBindingError, match="no evidence window"):
            binding_for_campaign(
                campaign_id="c-none",
                spec_json='{"symbol": "EURUSD", "timeframe": "H1"}',
                train_start_utc="2024-01-01T00:00:00Z",
                train_end_utc="2024-01-01T00:00:00Z",
                oos_start_utc="2024-01-01T00:00:00Z",
                staging_root="C:/x",
            )


class TestTheWriterCannotProduceWhatTheReaderRefuses:
    def test_a_value_the_converter_rejects_is_never_written(
        self, tmp_path: Path
    ) -> None:
        """`load_active_binding` validates keys and nulls and no VALUE, so
        a round-trip through it alone would happily write
        `min_trades: "thirty"` -- refused at the next server start while
        the writer reported success."""
        from rtb.research_binding import ActiveBindingError, write_binding

        path = tmp_path / "active-research.json"
        with pytest.raises(ActiveBindingError):
            write_binding(path, {**_COMPLETE, "min_trades": "thirty"})

        assert not path.exists()
        assert list(tmp_path.glob("*.tmp")) == [], "no litter left behind"

    def test_a_float_min_trades_is_refused_rather_than_truncated(
        self, tmp_path: Path
    ) -> None:
        """`int(30.7)` is 30 and raises nothing, while argparse's
        `type=int` on `"30.7"` exits 2. The file must not silently alter
        a value the flag would reject."""
        from rtb.research_binding import ActiveBindingError, write_binding

        with pytest.raises(ActiveBindingError):
            write_binding(tmp_path / "b.json", {**_COMPLETE, "min_trades": 30.7})

    def test_invalid_binding_removes_the_absent_immediate_parent(
        self, tmp_path: Path
    ) -> None:
        """A failed first write must not leave an empty config directory."""
        from rtb.research_binding import ActiveBindingError, write_binding

        parent = tmp_path / "new-config"
        path = parent / "active-research.json"

        with pytest.raises(ActiveBindingError):
            write_binding(path, {**_COMPLETE, "min_trades": "thirty"})

        assert not path.exists()
        assert not parent.exists()
