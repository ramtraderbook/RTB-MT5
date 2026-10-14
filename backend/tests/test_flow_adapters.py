"""Regression tests for `rtb.flow.adapters` (change
`rtb-flow-slice2-loop-adapters-hardening`, design.md § D1 -- Unit 2,
closing ledger IDs C1, M1a, M1b, W1, W2).

Every test here constructs an `ApprovedTarget` rooted under `tmp_path`
(never the fixed `C:/MT5/Research-*` prefix), mirroring
`test_tester_backtest.py`'s own `_research_terminal_under()` pattern --
no real terminal, MetaEditor, or research-mode process is ever spawned.
`rtb.tester.compile.compile_ea`/`rtb.tester.backtest.run_backtest` are
monkeypatched directly on the `rtb.flow.adapters` module namespace where
a test needs to observe or short-circuit them, exactly like this
module's own docstring describes for the one gated `@real_terminal`
test -- these unit tests instead prove the SAME staging/cleanup contract
completely offline."""

from __future__ import annotations

import codecs
import os
from datetime import date, timedelta
from pathlib import Path

import pytest

import rtb.flow.adapters as adapters_module
from rtb.flow.adapters import (
    _safe_rmtree,
    _snapshot_log,
    _stage_ex5_for_backtest,
    diagnostic_log_text_for_this_run,
    make_real_compile_fn,
    make_real_diagnostic_fn,
    make_real_smoke_fn,
)
from rtb.flow.errors import GenerationConfigError
from rtb.registry.models import Mode, TerminalConfig
from rtb.tester.backtest import _relativize_expert
from rtb.tester.errors import CompileError
from rtb.tester.guard import ApprovedTarget


def _research_terminal_under(tmp_path: Path, *, terminal_id: str = "research_01") -> ApprovedTarget:
    """Mirrors `test_tester_backtest.py::_research_terminal_under()`:
    builds an `ApprovedTarget` rooted at `tmp_path`, never the fixed
    `C:/MT5/Research-*` prefix, so every test below stays fully
    contained under pytest's own tmp directory."""
    terminal_root = tmp_path / "Research-01"
    exe_path = terminal_root / "terminal64.exe"
    terminal = TerminalConfig(
        id=terminal_id, path=str(exe_path), mode=Mode.RESEARCH, installed=True
    )
    return ApprovedTarget(terminal, research_prefix=str(tmp_path))


class TestRealAdapterStagingResolvesUnderExperts:
    """C1 (design.md ledger, cross-agent Judgment Day round 1): the
    WORKSPACE `.ex5` `make_real_smoke_fn`/`make_real_diagnostic_fn` used
    to hand `run_backtest()` never resolves under `<terminal_dir>/MQL5/
    Experts` -- `rtb.tester.backtest._relativize_expert()` (invoked
    BEFORE any process is spawned) fails closed with `BacktestError`
    for exactly that shape, so the real adapter path could never reach
    SMOKE/SEMANTIC/GENERATED against a real terminal. Proven here by
    calling the REAL `_relativize_expert()` from inside a monkeypatched
    `run_backtest()` -- exactly the check the real function performs
    before ever spawning anything."""

    def test_smoke_fn_hands_run_backtest_a_path_relativize_expert_accepts(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        approved = _research_terminal_under(tmp_path)
        terminal_dir = Path(approved.path).parent

        workspace_ex5 = tmp_path / "workspace" / "cand-c1" / "Experts" / "strat-c1.ex5"
        workspace_ex5.parent.mkdir(parents=True)
        workspace_ex5.write_bytes(b"fake-workspace-ex5-bytes")

        captured: dict[str, object] = {}

        def _fake_run_backtest(approved_arg, ex5_path, **kwargs):
            # This is EXACTLY what the real `run_backtest()` does at
            # `backtest.py:250`, before ever spawning a process -- if the
            # handed-in `ex5_path` does not resolve under
            # `<terminal_dir>/MQL5/Experts`, this raises `BacktestError`
            # fail-closed.
            captured["relative"] = _relativize_expert(ex5_path, terminal_dir)
            report_path = tmp_path / "report.htm"
            report_path.write_bytes(b"<html></html>")
            return report_path

        class _FakeMetrics:
            total_trades = 5

        class _FakeReport:
            metrics = _FakeMetrics()

        monkeypatch.setattr(adapters_module, "run_backtest", _fake_run_backtest)
        monkeypatch.setattr(adapters_module, "parse_report", lambda path: _FakeReport())

        smoke_fn = make_real_smoke_fn(
            approved,
            symbol="EURUSD",
            period="M15",
            from_date=date.today() - timedelta(days=1),
            to_date=date.today(),
            min_trades=1,
        )

        report = smoke_fn(workspace_ex5, {})

        assert report.passed is True
        # Staged under `rtb-generation/<candidate_id>/` (round 3, #6:
        # keyed on `candidate_id`, NOT the `.ex5` stem/`strategy_id` --
        # see `_stage_ex5_for_backtest`'s own docstring).
        assert captured["relative"] == "rtb-generation\\cand-c1\\strat-c1.ex5"
        # The staged copy never survives past the call (the shared
        # `rtb-generation` staging PARENT may legitimately remain --
        # `_safe_rmtree` only ever removes the per-run candidate
        # subdirectory).
        assert not (terminal_dir / "MQL5" / "Experts" / "rtb-generation" / "cand-c1").exists()

    def test_diagnostic_fn_hands_run_backtest_a_path_relativize_expert_accepts(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        approved = _research_terminal_under(tmp_path)
        terminal_dir = Path(approved.path).parent

        workspace_ex5 = tmp_path / "workspace" / "cand-c1-diag" / "Experts" / "strat-c1-diag.ex5"
        workspace_ex5.parent.mkdir(parents=True)
        workspace_ex5.write_bytes(b"fake-workspace-ex5-bytes")

        captured: dict[str, object] = {}

        def _fake_run_backtest(approved_arg, ex5_path, **kwargs):
            captured["relative"] = _relativize_expert(ex5_path, terminal_dir)
            log_dir = terminal_dir / "Tester" / "logs"
            log_dir.mkdir(parents=True, exist_ok=True)
            log_path = log_dir / (date.today().strftime("%Y%m%d") + ".log")
            log_path.write_bytes(b"RTB|diagnostic evidence\n")

        monkeypatch.setattr(adapters_module, "run_backtest", _fake_run_backtest)

        diagnostic_fn = make_real_diagnostic_fn(
            approved,
            symbol="EURUSD",
            period="M15",
            from_date=date.today() - timedelta(days=1),
            to_date=date.today(),
        )

        text = diagnostic_fn(workspace_ex5, {})

        assert text == "RTB|diagnostic evidence\n"
        assert captured["relative"] == "rtb-generation\\cand-c1-diag\\strat-c1-diag.ex5"
        assert not (terminal_dir / "MQL5" / "Experts" / "rtb-generation" / "cand-c1-diag").exists()


class TestCompileStagingCopytreeFailureCleansUp:
    """M1a (design.md ledger): `shutil.copytree()` used to run OUTSIDE
    the `try`/`finally` that removes the staged copy -- a copytree that
    fails PARTWAY (disk full, one unreadable file among many) left a
    PARTIAL staged copy behind with no cleanup at all, since the
    exception propagated before `finally` was ever entered."""

    def test_partial_copytree_failure_still_removes_the_staged_copy(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        approved = _research_terminal_under(tmp_path)
        staging_root = Path(approved.path).parent

        project_dir = tmp_path / "workspace" / "cand-m1a"
        (project_dir / "Experts").mkdir(parents=True)
        mq5_path = project_dir / "Experts" / "strat-m1a.mq5"
        mq5_path.write_text("// source\n", encoding="utf-8")

        staged_project_dir_holder: dict[str, Path] = {}

        def _partial_then_failing_copytree(src, dst, *args, **kwargs):
            # Simulates a copytree that gets partway through before
            # failing -- creates SOME content at `dst`, then raises.
            Path(dst).mkdir(parents=True, exist_ok=True)
            (Path(dst) / "partial-file.txt").write_text("partial copy\n", encoding="utf-8")
            staged_project_dir_holder["path"] = Path(dst)
            raise OSError("disk full mid-copy (simulated)")

        monkeypatch.setattr(adapters_module.shutil, "copytree", _partial_then_failing_copytree)

        compile_fn = make_real_compile_fn(approved, staging_root)

        with pytest.raises(OSError, match="disk full mid-copy"):
            compile_fn(mq5_path)

        staged_project_dir = staged_project_dir_holder["path"]
        assert not staged_project_dir.exists(), (
            "M1a: a copytree failure must still trigger cleanup of the partially-staged copy"
        )


class TestCompileStagingRejectsEmptyCandidateName:
    """M1b (design.md ledger): `project_dir.name == ""` (a `.mq5` two
    levels directly under a filesystem root) collapses
    `staged_project_dir` onto `dedicated_staging_root` ITSELF --
    `dedicated_staging_root / ""` IS `dedicated_staging_root`. The
    pre-existing containment check (`is_relative_to`) passes VACUOUSLY
    (a path is always relative to itself), so `_safe_rmtree(
    staged_project_dir, owned_root=dedicated_staging_root)` goes on to
    wipe the OWNED ROOT ITSELF -- destroying every OTHER candidate's
    staged copy concurrently in progress under the same
    `dedicated_staging_root`.

    `compile_ea` is monkeypatched to raise immediately (never actually
    compiling anything), and `shutil.copytree` to a safe no-op that
    never reads its `src` argument -- this test proves the `_safe_rmtree`
    wipe specifically, and stays filesystem-safe regardless of whether
    the guard it exercises is present (this test's OWN RED run, with the
    guard absent, would otherwise reach a `shutil.copyfile()` call
    targeting a REAL path outside `tmp_path` -- e.g. `<drive>:\\Experts\\
    x.ex5` -- if `compile_ea`/`copytree` were not both stubbed out)."""

    def test_empty_candidate_name_does_not_wipe_the_staging_root(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        approved = _research_terminal_under(tmp_path)
        staging_root = Path(approved.path).parent

        def _fake_copytree(src, dst, *args, **kwargs):
            # Deliberately ignores `src` -- this test's `mq5_path` below
            # has a `project_dir` at the filesystem root, and this stub
            # must never actually attempt to read from it.
            Path(dst).mkdir(parents=True, exist_ok=True)

        def _fake_compile_ea_short_circuits(*args, **kwargs):
            raise CompileError("fake compile short-circuit for M1b test safety")

        monkeypatch.setattr(adapters_module.shutil, "copytree", _fake_copytree)
        monkeypatch.setattr(adapters_module, "compile_ea", _fake_compile_ea_short_circuits)

        compile_fn = make_real_compile_fn(approved, staging_root)

        dedicated_staging_root = staging_root.resolve() / "rtb-generation"
        dedicated_staging_root.mkdir(parents=True)
        sibling_marker = dedicated_staging_root / "sibling-candidate-marker.txt"
        sibling_marker.write_text("must survive", encoding="utf-8")

        drive_root = Path(staging_root.resolve().anchor)
        empty_name_mq5_path = drive_root / "Experts" / "x.mq5"
        assert empty_name_mq5_path.parent.parent.name == "", (
            "fixture assumption: mq5_path.parent.parent must be a bare filesystem root"
        )

        with pytest.raises(GenerationConfigError):
            compile_fn(empty_name_mq5_path)

        assert sibling_marker.is_file(), (
            "M1b: an empty candidate directory name must never wipe the shared staging root"
        )
        assert sibling_marker.read_text(encoding="utf-8") == "must survive"


class TestSafeRmtreeRemovesStrayFile:
    """W2 (design.md ledger): `_safe_rmtree()` used to check only
    `resolved_path.is_dir()` -- a stray FILE (not a directory) sitting at
    the staged path was silently left in place, so a caller relying on
    that slot being GONE afterward (`make_real_compile_fn`'s own
    "clear this slot before `copytree()`" use) would go on to hit a raw,
    untyped `FileExistsError` from `shutil.copytree()` outside this
    module's documented taxonomy."""

    def test_stray_file_at_the_staged_path_is_removed(self, tmp_path: Path) -> None:
        owned_root = tmp_path / "rtb-generation"
        owned_root.mkdir()
        stray_file = owned_root / "cand-w2"
        stray_file.write_bytes(b"a file sitting where a directory was expected")

        _safe_rmtree(stray_file, owned_root=owned_root)

        assert not stray_file.exists()

    def test_stray_file_outside_owned_root_is_still_refused(self, tmp_path: Path) -> None:
        """Control: W2 widens what gets REMOVED inside `owned_root`; it
        must not weaken the pre-existing out-of-tree refusal."""
        owned_root = tmp_path / "rtb-generation"
        owned_root.mkdir()
        outside_file = tmp_path / "outside-file.txt"
        outside_file.write_bytes(b"must never be touched")

        with pytest.raises(GenerationConfigError):
            _safe_rmtree(outside_file, owned_root=owned_root)

        assert outside_file.is_file()


class TestDiagnosticLogRunCorrelation:
    """W1 (design.md ledger): the candidate diagnostic log used to be
    chosen by DATE ALONE, with no correlation to THIS run -- a stale log
    already on disk from an EARLIER run (same symbol/period/day) could
    be returned as if it were this run's own evidence."""

    def test_stale_preexisting_log_is_never_returned_when_run_backtest_does_not_touch_it(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        approved = _research_terminal_under(tmp_path)
        terminal_dir = Path(approved.path).parent
        log_dir = terminal_dir / "Tester" / "logs"
        log_dir.mkdir(parents=True)
        today_name = date.today().strftime("%Y%m%d") + ".log"
        stale_log = log_dir / today_name
        stale_log.write_bytes(b"RTB|stale evidence from an EARLIER run\n")
        # Force a definitively OLDER mtime so this run's own (absent)
        # write can never accidentally land at or before it.
        import os as _os

        old_time = stale_log.stat().st_mtime - 3600
        _os.utime(stale_log, (old_time, old_time))

        def _fake_run_backtest_does_not_touch_the_log(approved_arg, ex5_path, **kwargs):
            # Simulates a run that produced NO diagnostic log at all
            # (or wrote it somewhere this adapter's guess never finds) --
            # the pre-existing stale log is left completely untouched.
            return None

        monkeypatch.setattr(
            adapters_module, "run_backtest", _fake_run_backtest_does_not_touch_the_log
        )

        workspace_ex5 = tmp_path / "workspace" / "cand-w1" / "Experts" / "strat-w1.ex5"
        workspace_ex5.parent.mkdir(parents=True)
        workspace_ex5.write_bytes(b"fake-workspace-ex5-bytes")

        diagnostic_fn = make_real_diagnostic_fn(
            approved,
            symbol="EURUSD",
            period="M15",
            from_date=date.today() - timedelta(days=1),
            to_date=date.today(),
        )

        with pytest.raises(
            GenerationConfigError, match="THAT WAS WRITTEN BY THIS RUN|no diagnostic"
        ):
            diagnostic_fn(workspace_ex5, {})

    def test_a_freshly_written_log_is_returned(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Control: a log genuinely written DURING this run (a strictly
        newer mtime than any pre-existing candidate) is still returned
        normally."""
        approved = _research_terminal_under(tmp_path)
        terminal_dir = Path(approved.path).parent
        log_dir = terminal_dir / "Tester" / "logs"
        log_dir.mkdir(parents=True)
        today_name = date.today().strftime("%Y%m%d") + ".log"
        log_path = log_dir / today_name

        def _fake_run_backtest_writes_the_log(approved_arg, ex5_path, **kwargs):
            log_path.write_bytes(b"RTB|fresh evidence from THIS run\n")

        monkeypatch.setattr(adapters_module, "run_backtest", _fake_run_backtest_writes_the_log)

        workspace_ex5 = tmp_path / "workspace" / "cand-w1-fresh" / "Experts" / "strat-w1-fresh.ex5"
        workspace_ex5.parent.mkdir(parents=True)
        workspace_ex5.write_bytes(b"fake-workspace-ex5-bytes")

        diagnostic_fn = make_real_diagnostic_fn(
            approved,
            symbol="EURUSD",
            period="M15",
            from_date=date.today() - timedelta(days=1),
            to_date=date.today(),
        )

        text = diagnostic_fn(workspace_ex5, {})

        assert text == "RTB|fresh evidence from THIS run\n"


class TestStageEx5ForBacktestHelper:
    """Direct unit coverage for the shared `_stage_ex5_for_backtest()`
    staging helper both `make_real_smoke_fn`/`make_real_diagnostic_fn`
    reuse (D1)."""

    def test_stages_under_terminal_experts_and_returns_owning_dir(self, tmp_path: Path) -> None:
        approved = _research_terminal_under(tmp_path)
        terminal_dir = Path(approved.path).parent
        workspace_ex5 = tmp_path / "workspace" / "cand-stage" / "Experts" / "strat-stage.ex5"
        workspace_ex5.parent.mkdir(parents=True)
        workspace_ex5.write_bytes(b"fake-bytes")

        staged_ex5_path, staged_candidate_dir = _stage_ex5_for_backtest(workspace_ex5, approved)

        # Round 3, #6: keyed on `candidate_id` (`cand-stage`), not the
        # `.ex5` stem (`strat-stage`).
        expected_root = terminal_dir / "MQL5" / "Experts" / "rtb-generation" / "cand-stage"
        assert staged_candidate_dir.resolve() == expected_root.resolve()
        assert staged_ex5_path.is_file()
        assert staged_ex5_path.read_bytes() == b"fake-bytes"

        _safe_rmtree(staged_candidate_dir, owned_root=staged_candidate_dir.parent)
        assert not staged_candidate_dir.exists()


class TestStageEx5CleansUpAfterItsOwnFailure:
    """#5 (round 3, cross-agent Judgment Day, parent-verification
    follow-up -- M1a reintroduced): `_stage_ex5_for_backtest()` used to
    `mkdir(parents=True)` under `<terminal>/MQL5/Experts` then
    `copyfile()` with NO `try`/`finally` of its own -- both callers
    (`make_real_smoke_fn`/`make_real_diagnostic_fn`) only enter THEIR
    OWN `try:` block AFTER this function already returns, so a failure
    INSIDE this function (a missing source `.ex5`, a permission error
    mid-copy) leaked the just-created staging directory into the REAL
    terminal tree with nothing to ever clean it up."""

    def test_missing_source_ex5_leaves_nothing_behind_in_the_real_terminal_tree(
        self, tmp_path: Path
    ) -> None:
        approved = _research_terminal_under(tmp_path)
        terminal_dir = Path(approved.path).parent
        experts_root = terminal_dir / "MQL5" / "Experts"

        # Never actually created -- `shutil.copyfile()` raises a genuine
        # `FileNotFoundError` (an `OSError`), exactly like the reported
        # control. The candidate directory and the strategy stem share
        # the SAME name deliberately, so this assertion holds regardless
        # of which segment the staging directory is keyed on (`candidate_
        # id` after `#6`'s fix, or `strategy_id`/stem before it).
        missing_ex5 = tmp_path / "workspace" / "gone" / "Experts" / "gone.ex5"

        before = list(experts_root.rglob("*")) if experts_root.exists() else []
        assert before == []

        with pytest.raises(OSError):
            _stage_ex5_for_backtest(missing_ex5, approved)

        # The shared `rtb-generation` staging root persisting EMPTY is
        # expected (mirrors `make_real_compile_fn`'s own
        # `dedicated_staging_root` -- a persistent shared parent, never
        # itself removed by a per-candidate cleanup) -- what must NEVER
        # survive is the per-candidate leaf directory this failed staging
        # attempt created (the coordinator's own reproduction: `[
        # 'rtb-generation', 'rtb-generation\\gone-strategy']` -- the
        # SECOND entry is the leak this fix closes).
        leaked_candidate_dir = experts_root / "rtb-generation" / "gone"
        assert not leaked_candidate_dir.exists(), "leaked into the real terminal tree"


class TestStagingKeyedOnCandidateIdNotStrategyId:
    """#6 (round 3, cross-agent Judgment Day, parent-verification
    follow-up -- staging key collision): `_stage_ex5_for_backtest()` used
    to key its staging directory on `Path(ex5_path).stem` (=
    `strategy_id`), NOT `candidate_id` -- two DIFFERENT candidates of the
    SAME strategy (a routine case: the same design re-attempted across
    `candidate_id`s) shared ONE staging directory and stomped each
    other's binary, so one candidate's SMOKE/SEMANTIC evidence could
    silently come from ANOTHER candidate's `.ex5`."""

    def test_two_candidates_sharing_a_strategy_id_do_not_collide(self, tmp_path: Path) -> None:
        approved = _research_terminal_under(tmp_path)

        ex5_a = tmp_path / "workspace" / "candidate-a" / "Experts" / "shared-strategy.ex5"
        ex5_a.parent.mkdir(parents=True)
        ex5_a.write_bytes(b"candidate-A-bytes")

        ex5_b = tmp_path / "workspace" / "candidate-b" / "Experts" / "shared-strategy.ex5"
        ex5_b.parent.mkdir(parents=True)
        ex5_b.write_bytes(b"candidate-B-bytes")

        staged_a_path, staged_a_dir = _stage_ex5_for_backtest(ex5_a, approved)
        assert staged_a_path.read_bytes() == b"candidate-A-bytes"

        staged_b_path, staged_b_dir = _stage_ex5_for_backtest(ex5_b, approved)
        assert staged_b_path.read_bytes() == b"candidate-B-bytes"

        assert staged_a_dir != staged_b_dir
        # A's own staged copy must still read A's own bytes -- staging B
        # must never have stomped it.
        assert staged_a_path.read_bytes() == b"candidate-A-bytes"

        _safe_rmtree(staged_a_dir, owned_root=staged_a_dir.parent)
        _safe_rmtree(staged_b_dir, owned_root=staged_b_dir.parent)


class TestStageEx5RejectsReservedWindowsDeviceName:
    """#7 (round 3, cross-agent Judgment Day, parent-verification
    follow-up): D6 (the Windows-reserved-device-name guard) was never
    wired into this staging path -- a `candidate_id` shaped like a
    reserved device name (`con`, `nul`, ...) reached `mkdir()` and
    crashed with a raw, untyped `NotADirectoryError` instead of this
    module's own documented `GenerationConfigError`."""

    def test_reserved_device_name_candidate_id_is_refused_typed(self, tmp_path: Path) -> None:
        approved = _research_terminal_under(tmp_path)
        # `con` is ITSELF refused by Windows as a real directory name (the
        # OS raises before this module's own code ever runs) -- this
        # guard is lexical (checked BEFORE any filesystem access), so the
        # `ex5_path` below is deliberately never created on disk; the
        # refusal must fire from the PATH SHAPE alone.
        ex5_path = tmp_path / "workspace" / "con" / "Experts" / "strat.ex5"

        with pytest.raises(GenerationConfigError):
            _stage_ex5_for_backtest(ex5_path, approved)


class TestDiagnosticLogFreshnessPredicateIsSound:
    """#8 (round 3, cross-agent Judgment Day, parent-verification
    follow-up -- W1's freshness predicate was unsound): the ORIGINAL
    round-2 W1 fix compared `st_mtime` alone (`current_mtime >
    previous_mtime`) -- on a host where a same-tick rewrite leaves
    `st_mtime`/`st_mtime_ns` UNCHANGED, that predicate DISCARDS this
    run's own fresh log as if it were stale. Size growth is independent
    evidence of a rewrite even when mtime granularity cannot prove one."""

    def test_size_growth_alone_correlates_a_fresh_log_when_mtime_does_not_advance(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        approved = _research_terminal_under(tmp_path)
        terminal_dir = Path(approved.path).parent
        log_dir = terminal_dir / "Tester" / "logs"
        log_dir.mkdir(parents=True)
        today_name = date.today().strftime("%Y%m%d") + ".log"
        log_path = log_dir / today_name

        stale_content = b"RTB|old short content\n"
        log_path.write_bytes(stale_content)
        frozen_mtime_ns = log_path.stat().st_mtime_ns

        def _fake_run_backtest_rewrites_without_advancing_mtime(
            approved_arg, ex5_path, **kwargs
        ) -> None:
            fresh_content = b"RTB|fresh evidence from THIS run, strictly longer than before\n"
            log_path.write_bytes(fresh_content)
            # #8 repro: force the mtime back to what it was BEFORE the
            # rewrite -- simulating a host/filesystem where a same-tick
            # rewrite leaves `st_mtime_ns` unchanged.
            os.utime(log_path, ns=(frozen_mtime_ns, frozen_mtime_ns))

        monkeypatch.setattr(
            adapters_module, "run_backtest", _fake_run_backtest_rewrites_without_advancing_mtime
        )

        workspace_ex5 = tmp_path / "workspace" / "cand-w1-sametick" / "Experts" / "strat.ex5"
        workspace_ex5.parent.mkdir(parents=True)
        workspace_ex5.write_bytes(b"fake-workspace-ex5-bytes")

        diagnostic_fn = make_real_diagnostic_fn(
            approved,
            symbol="EURUSD",
            period="M15",
            from_date=date.today() - timedelta(days=1),
            to_date=date.today(),
        )

        text = diagnostic_fn(workspace_ex5, {})

        assert text == "RTB|fresh evidence from THIS run, strictly longer than before\n"

    def test_stale_log_with_unchanged_size_and_mtime_is_still_rejected(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Control: a log that is genuinely untouched (same size, same
        mtime_ns) must still be refused -- #8 widens what counts as
        FRESH, it must not accept a truly stale log."""
        approved = _research_terminal_under(tmp_path)
        terminal_dir = Path(approved.path).parent
        log_dir = terminal_dir / "Tester" / "logs"
        log_dir.mkdir(parents=True)
        today_name = date.today().strftime("%Y%m%d") + ".log"
        log_path = log_dir / today_name
        log_path.write_bytes(b"RTB|stale evidence from an earlier run\n")

        def _fake_run_backtest_does_not_touch_the_log(approved_arg, ex5_path, **kwargs) -> None:
            return None

        monkeypatch.setattr(
            adapters_module, "run_backtest", _fake_run_backtest_does_not_touch_the_log
        )

        workspace_ex5 = tmp_path / "workspace" / "cand-w1-truly-stale" / "Experts" / "strat.ex5"
        workspace_ex5.parent.mkdir(parents=True)
        workspace_ex5.write_bytes(b"fake-workspace-ex5-bytes")

        diagnostic_fn = make_real_diagnostic_fn(
            approved,
            symbol="EURUSD",
            period="M15",
            from_date=date.today() - timedelta(days=1),
            to_date=date.today(),
        )

        with pytest.raises(GenerationConfigError, match="could not be correlated|no diagnostic"):
            diagnostic_fn(workspace_ex5, {})


class TestDiagnosticLogAttributesOnlyThisRunsRecords:
    """The pre-run snapshot proves the log was TOUCHED by this run; it
    never proved every record in it CAME from this run. On the "grew"
    branch the adapter used to return the whole file, and MT5 names its
    tester log by date and APPENDS to it -- so the second and every later
    diagnostic run on the same calendar day inherited every earlier run's
    records as its own evidence.

    Measured against a real `research_01` terminal (2026-07-29): two
    identical consecutive runs over the same 30-day EURUSD M15 window
    reported `records_observed` `13056` then `15168` -- a growth of
    exactly `2112`, which is the window's own bar count (22 trading days
    x 96 M15 bars). One run's real evidence is 2112 records; the rest was
    carried in.

    The carried-in records come from whatever EA ran earlier, usually a
    DIFFERENT design -- so this could verify a design on evidence it
    never earned, refute one on a bar it never produced, and attribute
    another run's structural violations to it."""

    def test_an_appended_log_yields_only_the_bytes_this_run_added(self, tmp_path: Path) -> None:
        log_path = tmp_path / "20260729.log"
        earlier_run = b"RTB|1.4.0|SIGNAL_EVAL|bar_time=A;end=1\n"
        log_path.write_bytes(earlier_run)
        before = _snapshot_log(log_path)

        this_run = b"RTB|1.4.0|SIGNAL_EVAL|bar_time=B;end=1\n"
        with log_path.open("ab") as handle:
            handle.write(this_run)

        text = diagnostic_log_text_for_this_run(log_path, before)

        assert text == this_run.decode("utf-8")
        assert "bar_time=A" not in text

    def test_a_log_rewritten_longer_yields_the_whole_file(self, tmp_path: Path) -> None:
        """The guard against over-correcting: growth alone does not mean
        "appended". A rewrite that happens to be longer also grows, and
        there the prefix IS this run's output -- slicing it off would
        discard real evidence and hand the parser a fragment."""
        log_path = tmp_path / "20260729.log"
        log_path.write_bytes(b"stale\n")
        before = _snapshot_log(log_path)

        rewritten = b"RTB|1.4.0|SIGNAL_EVAL|bar_time=B;end=1\nand more from this run\n"
        log_path.write_bytes(rewritten)

        assert diagnostic_log_text_for_this_run(log_path, before) == rewritten.decode("utf-8")

    def test_an_appended_utf16_log_decodes_its_tail_with_the_files_own_codec(
        self, tmp_path: Path
    ) -> None:
        """The tail starts past the BOM, so sniffing it in isolation
        would mis-detect the encoding. It must be decoded with the codec
        the FILE's own BOM established."""
        log_path = tmp_path / "20260729.log"
        earlier_run = "RTB|1.4.0|SIGNAL_EVAL|bar_time=A;end=1\n"
        log_path.write_bytes(codecs.BOM_UTF16_LE + earlier_run.encode("utf-16-le"))
        before = _snapshot_log(log_path)

        this_run = "RTB|1.4.0|SIGNAL_EVAL|bar_time=B;end=1\n"
        with log_path.open("ab") as handle:
            handle.write(this_run.encode("utf-16-le"))

        text = diagnostic_log_text_for_this_run(log_path, before)

        assert text == this_run
        assert "bar_time=A" not in text

    def test_an_untouched_log_is_not_attributed_to_this_run(self, tmp_path: Path) -> None:
        log_path = tmp_path / "20260729.log"
        log_path.write_bytes(b"RTB|1.4.0|SIGNAL_EVAL|bar_time=A;end=1\n")
        before = _snapshot_log(log_path)

        assert diagnostic_log_text_for_this_run(log_path, before) is None

    def test_a_log_created_by_this_run_yields_the_whole_file(self, tmp_path: Path) -> None:
        log_path = tmp_path / "20260729.log"
        created = b"RTB|1.4.0|SIGNAL_EVAL|bar_time=B;end=1\n"
        log_path.write_bytes(created)

        assert diagnostic_log_text_for_this_run(log_path, None) == created.decode("utf-8")

    def test_an_appended_bomless_utf16_log_is_not_mis_decoded_as_utf8(
        self, tmp_path: Path
    ) -> None:
        """A BOM-less UTF-16LE log encodes ASCII as `X\x00`, and a NUL
        byte is valid UTF-8 -- so a tail sniffed in ISOLATION decodes as
        UTF-8 successfully, yielding a NUL-riddled string with no
        exception to fall back from. The codec must be resolved against
        the WHOLE file, whose bytes do not decode as UTF-8."""
        log_path = tmp_path / "20260729.log"
        # The non-ASCII byte lives ONLY in the prefix, and the tail is
        # PURE ASCII. That split is what makes this test discriminate:
        # `\u00c5` encodes to `C5 00`, which is INVALID UTF-8, so a tail
        # containing it would make even a buggy isolation-sniff raise and
        # fall back to utf-16-le -- passing the test while the bug is
        # present. A pure-ASCII UTF-16LE tail instead decodes as UTF-8
        # SUCCESSFULLY (into NULs), with no exception to fall back from,
        # so only resolving the codec from the WHOLE file gets it right.
        earlier_run = "RTB|1.4.0|SIGNAL_EVAL|bar_time=\u00c5;end=1\n"
        log_path.write_bytes(earlier_run.encode("utf-16-le"))
        before = _snapshot_log(log_path)

        this_run = "RTB|1.4.0|SIGNAL_EVAL|bar_time=B;end=1\n"
        with log_path.open("ab") as handle:
            handle.write(this_run.encode("utf-16-le"))

        text = diagnostic_log_text_for_this_run(log_path, before)

        assert text == this_run
        assert "\x00" not in text

    def test_an_mtime_touch_without_a_content_change_is_not_this_runs_evidence(
        self, tmp_path: Path
    ) -> None:
        """An advanced mtime at the same size used to be trusted on its
        own. A metadata-only touch (antivirus, a backup or indexing pass
        -- all routine on this Windows host) then re-imported an earlier
        run's records as this run's, reaching the very defect this class
        exists to close through the mtime path instead of the size path.
        The digest is what separates a real rewrite from a bare touch."""
        log_path = tmp_path / "20260729.log"
        earlier_run = b"RTB|1.4.0|SIGNAL_EVAL|bar_time=A;end=1\n"
        log_path.write_bytes(earlier_run)
        before = _snapshot_log(log_path)

        touched_ns = before[1] + 1_000_000_000
        os.utime(log_path, ns=(touched_ns, touched_ns))
        assert log_path.stat().st_mtime_ns > before[1]
        assert log_path.read_bytes() == earlier_run

        assert diagnostic_log_text_for_this_run(log_path, before) is None

    def test_a_same_size_rewrite_with_different_content_is_this_runs_evidence(
        self, tmp_path: Path
    ) -> None:
        """The other side of the digest check: a genuine in-place rewrite
        that happens to land at the SAME byte length must still be
        attributed to this run, or the fix would discard real evidence."""
        log_path = tmp_path / "20260729.log"
        log_path.write_bytes(b"RTB|1.4.0|SIGNAL_EVAL|bar_time=A;end=1\n")
        before = _snapshot_log(log_path)

        rewritten = b"RTB|1.4.0|SIGNAL_EVAL|bar_time=B;end=1\n"
        assert len(rewritten) == before[0]
        log_path.write_bytes(rewritten)
        touched_ns = before[1] + 1_000_000_000
        os.utime(log_path, ns=(touched_ns, touched_ns))

        assert diagnostic_log_text_for_this_run(log_path, before) == rewritten.decode("utf-8")

    def test_a_same_size_same_tick_rewrite_is_still_this_runs_evidence(
        self, tmp_path: Path
    ) -> None:
        """Evidence loss the metadata signals could not see. An
        equal-length rewrite moves neither size nor mtime when it lands
        in the SAME timer-resolution tick -- a host condition
        `_snapshot_log`'s own docstring records as CONFIRMED here. Gating
        on those signals therefore DISCARDED this run's real output and
        raised `GenerationConfigError`. Only the content digest sees it."""
        log_path = tmp_path / "20260729.log"
        log_path.write_bytes(b"RTB|1.4.0|SIGNAL_EVAL|bar_time=A;end=1\n")
        before = _snapshot_log(log_path)

        rewritten = b"RTB|1.4.0|SIGNAL_EVAL|bar_time=B;end=1\n"
        assert len(rewritten) == before[0]
        log_path.write_bytes(rewritten)
        # Force BOTH metadata signals back to their pre-run values, so
        # the digest is the only thing left that can tell them apart.
        os.utime(log_path, ns=(before[1], before[1]))
        assert log_path.stat().st_size == before[0]
        assert log_path.stat().st_mtime_ns == before[1]

        assert diagnostic_log_text_for_this_run(log_path, before) == rewritten.decode("utf-8")


class TestAuthoringCapital:
    @pytest.mark.parametrize("with_root", [False, True])
    def test_smoke_and_diagnostic_forward_an_explicit_deposit_unchanged(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, with_root: bool,
    ) -> None:
        approved = _research_terminal_under(tmp_path)
        terminal_dir = Path(approved.path).parent
        ex5_path = tmp_path / "workspace" / "candidate-capital" / "Experts" / "strategy.ex5"
        ex5_path.parent.mkdir(parents=True)
        ex5_path.write_bytes(b"fake-ex5")
        from dataclasses import replace

        from rtb.tester import pending_registry
        from tests.test_professional_evidence import _profile

        custody = {}
        if with_root:
            root = tmp_path / "common"
            (root / "Files").mkdir(parents=True)
            monkeypatch.setattr(pending_registry, "_observe_custody", lambda path: None)
            custody["pending_registry_authority"] = (
                pending_registry.PendingRegistryAuthority.from_profile(
                    replace(_profile(), deposit=25_000.0, commondata_path=str(root))
                )
            )
        deposits: list[object] = []

        def _fake_run_backtest(_approved, _ex5_path, **kwargs):
            assert ("pending_registry_authority" in kwargs) is with_root
            if with_root:
                assert kwargs["pending_registry_authority"] is custody["pending_registry_authority"]
            deposits.append(kwargs["deposit"])
            if len(deposits) == 2:
                log_dir = terminal_dir / "Tester" / "logs"
                log_dir.mkdir(parents=True, exist_ok=True)
                (log_dir / "20240102.log").write_text("diagnostic evidence", encoding="utf-8")
            report_path = tmp_path / "report.htm"
            report_path.write_bytes(b"<html></html>")
            return report_path

        monkeypatch.setattr(adapters_module, "run_backtest", _fake_run_backtest)
        monkeypatch.setattr(
            adapters_module,
            "parse_report",
            lambda _path: type(
                "Report", (), {"metrics": type("Metrics", (), {"total_trades": 1})()}
            )(),
        )
        smoke = make_real_smoke_fn(
            approved, symbol="EURUSD", period="H1", from_date=date(2024, 1, 1),
            to_date=date(2024, 1, 2), min_trades=1, deposit=25_000.0, **custody,
        )
        diagnostic = make_real_diagnostic_fn(
            approved, symbol="EURUSD", period="H1", from_date=date(2024, 1, 1),
            to_date=date(2024, 1, 2), deposit=25_000.0, **custody,
        )

        assert smoke(ex5_path, {}).passed is True
        assert diagnostic(ex5_path, {}) == "diagnostic evidence"
        assert deposits == [25_000.0, 25_000.0]

    @pytest.mark.parametrize("deposit", (0.0, -1.0, float("nan"), float("inf")))
    def test_invalid_deposit_is_refused_before_any_tester_call(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, deposit: float
    ) -> None:
        approved = _research_terminal_under(tmp_path)
        monkeypatch.setattr(
            adapters_module,
            "run_backtest",
            lambda *_args, **_kwargs: pytest.fail("tester must not be called"),
        )

        with pytest.raises(GenerationConfigError, match="deposit"):
            make_real_smoke_fn(
                approved, symbol="EURUSD", period="H1", from_date=date(2024, 1, 1),
                to_date=date(2024, 1, 2), min_trades=1, deposit=deposit,
            )
        with pytest.raises(GenerationConfigError, match="deposit"):
            make_real_diagnostic_fn(
                approved, symbol="EURUSD", period="H1", from_date=date(2024, 1, 1),
                to_date=date(2024, 1, 2), deposit=deposit,
            )

    def test_legacy_factory_calls_continue_to_use_the_documented_default_deposit(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        approved = _research_terminal_under(tmp_path)
        ex5_path = tmp_path / "workspace" / "candidate-legacy-capital" / "Experts" / "strategy.ex5"
        ex5_path.parent.mkdir(parents=True)
        ex5_path.write_bytes(b"fake-ex5")
        captured: dict[str, object] = {}

        def _fake_run_backtest(_approved, _ex5_path, **kwargs):
            captured["deposit"] = kwargs["deposit"]
            report_path = tmp_path / "report.htm"
            report_path.write_bytes(b"<html></html>")
            return report_path

        monkeypatch.setattr(adapters_module, "run_backtest", _fake_run_backtest)
        monkeypatch.setattr(
            adapters_module,
            "parse_report",
            lambda _path: type(
                "Report", (), {"metrics": type("Metrics", (), {"total_trades": 1})()}
            )(),
        )
        smoke = make_real_smoke_fn(
            approved, symbol="EURUSD", period="H1", from_date=date(2024, 1, 1),
            to_date=date(2024, 1, 2), min_trades=1,
        )

        assert smoke(ex5_path, {}).passed is True
        assert captured["deposit"] == 10_000.0


class TestExplicitAuthoringInputs:
    def test_smoke_forwards_the_explicit_design_input_map_unchanged(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        approved = _research_terminal_under(tmp_path)
        ex5_path = tmp_path / "workspace" / "candidate-inputs" / "Experts" / "strategy.ex5"
        ex5_path.parent.mkdir(parents=True)
        ex5_path.write_bytes(b"fake-ex5")
        explicit_inputs = {"InpRiskPerTrade": 50.0, "InpDiagnosticMode": False}
        captured: dict[str, object] = {}

        def _fake_run_backtest(_approved, _ex5_path, **kwargs):
            captured["inputs"] = kwargs["inputs"]
            report_path = tmp_path / "report.htm"
            report_path.write_bytes(b"<html></html>")
            return report_path

        class _Metrics:
            total_trades = 1

        monkeypatch.setattr(adapters_module, "run_backtest", _fake_run_backtest)
        monkeypatch.setattr(
            adapters_module,
            "parse_report",
            lambda _path: type("Report", (), {"metrics": _Metrics()})(),
        )

        smoke = make_real_smoke_fn(
            approved,
            symbol="XAUUSD",
            period="H1",
            from_date=date(2024, 1, 1),
            to_date=date(2024, 1, 2),
            min_trades=1,
        )

        assert smoke(ex5_path, explicit_inputs).passed is True
        assert captured["inputs"] is explicit_inputs

    def test_diagnostic_forces_its_flag_while_preserving_explicit_design_inputs(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        approved = _research_terminal_under(tmp_path)
        terminal_dir = Path(approved.path).parent
        ex5_path = (
            tmp_path / "workspace" / "candidate-diagnostic-inputs" / "Experts" / "strategy.ex5"
        )
        ex5_path.parent.mkdir(parents=True)
        ex5_path.write_bytes(b"fake-ex5")
        explicit_inputs = {"InpRiskPerTrade": 50.0, "InpDiagnosticMode": False}
        captured: dict[str, object] = {}

        def _fake_run_backtest(_approved, _ex5_path, **kwargs):
            captured["inputs"] = kwargs["inputs"]
            log_dir = terminal_dir / "Tester" / "logs"
            log_dir.mkdir(parents=True, exist_ok=True)
            (log_dir / "20240102.log").write_text("diagnostic evidence", encoding="utf-8")
            return tmp_path / "report.htm"

        monkeypatch.setattr(adapters_module, "run_backtest", _fake_run_backtest)
        diagnostic = make_real_diagnostic_fn(
            approved,
            symbol="XAUUSD",
            period="H1",
            from_date=date(2024, 1, 1),
            to_date=date(2024, 1, 2),
        )

        assert diagnostic(ex5_path, explicit_inputs) == "diagnostic evidence"
        assert captured["inputs"] == {"InpRiskPerTrade": 50.0, "InpDiagnosticMode": True}
