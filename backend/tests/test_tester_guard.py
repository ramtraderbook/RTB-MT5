"""Tests for the Strategy Tester fail-closed launch guard (PR1, Phase 2).

Covers spec `tester-launch-guard` scenarios: only research-mode
terminals are authorized, `audit_readonly` (demo and real) is refused
unconditionally, unknown/unresolvable terminals and registry lookup
errors fail closed, the research path-prefix defense-in-depth check,
and that `ApprovedTarget` cannot be minted to bypass the guard.

Uses in-memory `rtb.registry.TerminalRegistry`/`TerminalConfig`
fixtures only — Phase 1 registry code is read-only here, never
modified.

These are the MANDATORY RED tests (tasks 2.1-2.3): written before
`rtb.tester.guard` existed, they fail at collection/import time until
`guard.py` is implemented (task 2.4).
"""

from __future__ import annotations

import os

import pytest

from rtb.registry.loader import TerminalRegistry
from rtb.registry.models import Mode, TerminalConfig
from rtb.tester.errors import GuardRefusal
from rtb.tester.guard import (
    DEFAULT_RESEARCH_PREFIX,
    ApprovedTarget,
    approve,
    resolve_research_prefix,
)


def _terminal(
    terminal_id: str,
    mode: Mode,
    *,
    path: str = "C:/MT5/Research-01/terminal64.exe",
) -> TerminalConfig:
    return TerminalConfig(id=terminal_id, path=path, mode=mode, installed=True)


def _registry(*terminals: TerminalConfig) -> TerminalRegistry:
    return TerminalRegistry(list(terminals))


class _ExplodingRegistry:
    """A registry double whose `.get` raises something other than
    `KeyError` — proves the guard fails closed on ANY registry lookup
    error, not just an unknown id (spec scenario "GIVEN registry
    lookup errors ... THEN refused, never defaults to authorized")."""

    def get(self, terminal_id: str) -> TerminalConfig:
        raise RuntimeError(f"registry backend unavailable for {terminal_id!r}")


class TestResearchModeAuthorized:
    """Spec scenario: research authorized."""

    def test_research_terminal_within_prefix_is_approved(self) -> None:
        research_01 = _terminal(
            "research_01", Mode.RESEARCH, path="C:/MT5/Research-01/terminal64.exe"
        )
        registry = _registry(research_01)

        approved = approve(registry, "research_01", research_prefix="C:/MT5/Research-")

        assert isinstance(approved, ApprovedTarget)
        assert approved.terminal_id == "research_01"
        assert approved.mode is Mode.RESEARCH
        # `.path` holds the CANONICALIZED form (os.path.normpath), not
        # the raw registry string — see TestPathTraversalCannotBypassPrefix.
        assert approved.path == os.path.normpath("C:/MT5/Research-01/terminal64.exe")


class TestAuditReadonlyRefused:
    """Spec scenarios: audit_readonly demo refused, audit_readonly real
    refused — unconditionally, no override path."""

    def test_audit_readonly_demo_refused(self) -> None:
        darwinex_demo = _terminal(
            "darwinex_demo",
            Mode.AUDIT_READONLY,
            path="C:/MT5/darwinex_demo/terminal64.exe",
        )
        registry = _registry(darwinex_demo)

        with pytest.raises(GuardRefusal, match="darwinex_demo"):
            approve(registry, "darwinex_demo")

    def test_audit_readonly_real_refused(self) -> None:
        darwinex_real = _terminal(
            "darwinex_real",
            Mode.AUDIT_READONLY,
            path="C:/MT5/darwinex_real/terminal64.exe",
        )
        registry = _registry(darwinex_real)

        with pytest.raises(GuardRefusal, match="darwinex_real"):
            approve(registry, "darwinex_real")

    def test_no_approved_target_emitted_on_refusal(self) -> None:
        """No `ApprovedTarget` is ever produced on the refusal path —
        the guard either raises or returns an `ApprovedTarget`, never a
        `None`/falsy stand-in."""
        darwinex_demo = _terminal(
            "darwinex_demo",
            Mode.AUDIT_READONLY,
            path="C:/MT5/darwinex_demo/terminal64.exe",
        )
        registry = _registry(darwinex_demo)

        try:
            result = approve(registry, "darwinex_demo")
        except GuardRefusal:
            pass
        else:
            pytest.fail(f"expected GuardRefusal, got a return value instead: {result!r}")


class TestUnknownTerminalRefused:
    """Spec scenario: unknown/unregistered identifier refused."""

    def test_unregistered_terminal_id_refused(self) -> None:
        registry = _registry()

        with pytest.raises(GuardRefusal, match="unknown"):
            approve(registry, "does_not_exist")

    def test_empty_terminal_id_refused(self) -> None:
        registry = _registry(_terminal("research_01", Mode.RESEARCH))

        with pytest.raises(GuardRefusal):
            approve(registry, "")


class TestRegistryLookupErrorsFailClosed:
    """Spec scenario: registry lookup errors — refused, never defaults
    to authorized."""

    def test_registry_raising_a_non_key_error_is_refused(self) -> None:
        with pytest.raises(GuardRefusal, match="rogue_terminal"):
            approve(_ExplodingRegistry(), "rogue_terminal")


class TestPathPrefixDefenseInDepth:
    """Spec scenario: research-mode entry with out-of-prefix path
    refused citing path-prefix mismatch even though mode passed."""

    def test_research_mode_outside_prefix_refused(self) -> None:
        rogue_research = _terminal(
            "rogue_research",
            Mode.RESEARCH,
            path="C:/MT5/darwinex_demo/terminal64.exe",
        )
        registry = _registry(rogue_research)

        with pytest.raises(GuardRefusal, match="prefix"):
            approve(registry, "rogue_research", research_prefix="C:/MT5/Research-")

    def test_default_research_prefix_is_the_documented_default(self) -> None:
        assert DEFAULT_RESEARCH_PREFIX == "C:/MT5/Research-"


class TestApprovedTargetCannotBypassGuard:
    """Mandatory RED test: `ApprovedTarget` cannot be constructed to
    bypass the guard. `ApprovedTarget.__init__` re-runs the exact same
    mode + path-prefix validation `approve()` uses (defense in depth,
    mirroring `rtb.permissions.factory.ToolSet`'s re-validation
    pattern) — there is no way to mint a valid `ApprovedTarget` for a
    terminal that would not also pass `approve()`."""

    def test_direct_construction_with_audit_readonly_terminal_refused(self) -> None:
        darwinex_demo = _terminal(
            "darwinex_demo",
            Mode.AUDIT_READONLY,
            path="C:/MT5/darwinex_demo/terminal64.exe",
        )

        with pytest.raises(GuardRefusal, match="darwinex_demo"):
            ApprovedTarget(darwinex_demo, research_prefix="C:/MT5/Research-")

    def test_direct_construction_outside_prefix_refused(self) -> None:
        rogue_research = _terminal(
            "rogue_research",
            Mode.RESEARCH,
            path="C:/MT5/darwinex_demo/terminal64.exe",
        )

        with pytest.raises(GuardRefusal, match="prefix"):
            ApprovedTarget(rogue_research, research_prefix="C:/MT5/Research-")

    def test_direct_construction_with_valid_research_terminal_succeeds(self) -> None:
        """Sanity: direct construction with an entry that WOULD also
        pass `approve()` still succeeds — this gate validates bypass
        attempts, not direct construction as such."""
        research_01 = _terminal(
            "research_01", Mode.RESEARCH, path="C:/MT5/Research-01/terminal64.exe"
        )

        approved = ApprovedTarget(research_01, research_prefix="C:/MT5/Research-")

        assert approved.terminal_id == "research_01"


class TestPathTraversalCannotBypassPrefix:
    """CRITICAL fix (adversarial-review finding
    `rtb-mt5/phase2-guard-hardening`, before PR2's launcher): the
    original `_normalize()` only swapped separators + casefolded, it
    never canonicalized `..` — so a research-mode entry with a path
    like `C:/MT5/Research-01/../Darwinex-Real/terminal64.exe` passed
    the raw `startswith` prefix check and the RAW (uncanonicalized)
    path was stored in `ApprovedTarget`. Prefix comparison MUST run
    on the path AFTER lexical canonicalization (`os.path.normpath`),
    and the CANONICAL form MUST be what gets stored — a downstream
    launcher trusts `approved.path` verbatim (spawns
    `os.path.realpath(approved.path)`), so a `..` segment surviving
    into that string would resolve to the demo/real terminal at
    spawn time even though the guard "approved" a research path."""

    def test_research_mode_traversal_out_of_prefix_refused(self) -> None:
        traversal = _terminal(
            "traversal",
            Mode.RESEARCH,
            path="C:/MT5/Research-01/../Darwinex-Real/terminal64.exe",
        )
        registry = _registry(traversal)

        with pytest.raises(GuardRefusal, match="prefix"):
            approve(registry, "traversal", research_prefix="C:/MT5/Research-")

    def test_direct_construction_traversal_refused(self) -> None:
        traversal = _terminal(
            "traversal",
            Mode.RESEARCH,
            path="C:/MT5/Research-01/../Darwinex-Real/terminal64.exe",
        )

        with pytest.raises(GuardRefusal, match="prefix"):
            ApprovedTarget(traversal, research_prefix="C:/MT5/Research-")

    def test_approved_target_stores_canonicalized_path_not_raw(self) -> None:
        """Even a traversal that stays INSIDE the prefix after
        canonicalization (e.g. a legitimate multi-hop relative
        segment) must be stored CANONICALIZED, never with a raw `..`
        left in it — the launcher (PR2) will trust `approved.path`
        verbatim."""
        nested = _terminal(
            "nested",
            Mode.RESEARCH,
            path="C:/MT5/Research-01/sub/../terminal64.exe",
        )
        registry = _registry(nested)

        approved = approve(registry, "nested", research_prefix="C:/MT5/Research-")

        assert ".." not in approved.path
        assert approved.path == os.path.normpath(
            "C:/MT5/Research-01/sub/../terminal64.exe"
        )


class TestApprovedTargetIsImmutable:
    """WARNING fix (adversarial-review finding
    `rtb-mt5/phase2-guard-hardening`): `ApprovedTarget` claimed to be
    "Frozen/slotted" in its docstring, but `__slots__` alone only
    restricts WHICH attribute names can exist — it does not stop
    reassignment. `approved._path = "..."` previously succeeded
    (TOCTOU: a caller could mutate an already-approved token's path
    after the guard ran). It MUST raise instead."""

    def test_mutating_path_after_construction_raises(self) -> None:
        approved = ApprovedTarget(
            _terminal("research_01", Mode.RESEARCH),
            research_prefix="C:/MT5/Research-",
        )

        with pytest.raises(AttributeError):
            approved._path = "C:/MT5/Darwinex-Real/terminal64.exe"

    def test_mutating_terminal_id_after_construction_raises(self) -> None:
        approved = ApprovedTarget(
            _terminal("research_01", Mode.RESEARCH),
            research_prefix="C:/MT5/Research-",
        )

        with pytest.raises(AttributeError):
            approved._terminal_id = "darwinex_real"

    def test_mutating_mode_after_construction_raises(self) -> None:
        approved = ApprovedTarget(
            _terminal("research_01", Mode.RESEARCH),
            research_prefix="C:/MT5/Research-",
        )

        with pytest.raises(AttributeError):
            approved._mode = Mode.AUDIT_READONLY


class TestResolveResearchPrefixIsTheSingleBoundary:
    """Change `tester-single-research-boundary`.

    `run_backtest()` checked its `.set` write destination against the
    boundary the TOKEN was approved with, then handed `process.launch()`
    the caller's `research_prefix` PARAMETER, which is what the spawned
    executable's realpath was re-checked against. Two sources for one
    fact. Every caller in this codebase passed the same value for both,
    so nothing was ever exploited -- but nothing MADE them agree either,
    and this is the safety boundary, so "all current callers behave" is
    not the property to rely on.

    `resolve_research_prefix()` returns the TOKEN's own prefix and
    refuses an argument denoting a different boundary, so the callers
    that thread it downstream have exactly one source from that line on.
    """

    @staticmethod
    def _approved(prefix: str = "C:/MT5/Research-") -> ApprovedTarget:
        return ApprovedTarget(_terminal("research_01", Mode.RESEARCH), research_prefix=prefix)

    def test_the_matching_argument_resolves_to_the_tokens_own_prefix(self) -> None:
        """The return value is the TOKEN's string, not the argument.
        Pinned with an argument that is a VARIANT of the same boundary --
        an identical argument could not tell the two apart, and an
        implementation that returned the caller's value would pass."""
        approved = self._approved("C:/MT5/Research-")

        resolved = resolve_research_prefix(approved, "C:/MT5/Research-/")

        assert resolved == "C:/MT5/Research-"
        assert resolved is approved.research_prefix

    def test_a_separator_and_case_variant_is_the_same_boundary(self) -> None:
        """The discrimination half. The comparison is SEMANTIC -- the
        same canonicalize-then-normalize the prefix checks themselves
        use -- so a caller writing the identical boundary with Windows
        separators (or different case) is NOT refused. Refusing it would
        be an outage, not caution."""
        approved = self._approved("C:/MT5/Research-")

        assert resolve_research_prefix(approved, r"C:\MT5\Research-") == "C:/MT5/Research-"
        assert resolve_research_prefix(approved, "c:/mt5/research-") == "C:/MT5/Research-"

    def test_a_wider_argument_is_refused(self) -> None:
        """The case that made this worth closing: a token confined to
        the research tree, with a spawn-time re-check told `C:/` --
        writes confined, launches not."""
        approved = self._approved("C:/MT5/Research-")

        with pytest.raises(GuardRefusal, match="two disagreeing research boundaries"):
            resolve_research_prefix(approved, "C:/")

    def test_a_narrower_argument_is_refused_too(self) -> None:
        """Narrower is harmless on its own. It is still two sources
        disagreeing about one fact, and no legitimate caller needs it --
        refusing both directions is what makes this an invariant rather
        than a heuristic about which way the mismatch happened to cut."""
        approved = self._approved("C:/MT5/Research-")

        with pytest.raises(GuardRefusal, match="two disagreeing research boundaries"):
            resolve_research_prefix(approved, "C:/MT5/Research-01/")

    def test_the_refusal_names_both_boundaries(self) -> None:
        approved = self._approved("C:/MT5/Research-")

        with pytest.raises(GuardRefusal) as excinfo:
            resolve_research_prefix(approved, "C:/")

        message = str(excinfo.value)
        assert "'C:/'" in message
        assert "'C:/MT5/Research-'" in message
        assert "research_01" in message
