"""Strategy Tester launch guard — the single fail-closed choke point.

`approve()` is the ONLY way to obtain permission to launch a research
terminal's process (compile or backtest). It resolves the target via
`rtb.registry` (Phase 1 code, consumed read-only, never modified),
refuses any terminal whose declared mode is not `research` — including
`audit_readonly` (demo or real), with no override path — and applies a
research-path-prefix defense-in-depth check on top of the mode check
(risk-review finding `rtb-mt5/phase2-tester-safety-constraint`: a
spawned terminal process bypasses every control in the Python-API
safety stack, so this guard is the ONLY control that stands between a
launch request and a live/audit_readonly terminal).

`ApprovedTarget` is the token `approve()` emits on success. A future
launcher (a later PR's `process.py`) will require one of these to spawn
anything — see `backend/tests/test_tester_structural_guard.py` for the
standing structural gate that keeps every spawn confined to that single
future module.

Hardening pass (2026-07-19, adversarial-review finding
`rtb-mt5/phase2-guard-hardening`, applied BEFORE PR2's launcher was
built): the prefix check now runs on a LEXICALLY CANONICALIZED path
(`os.path.normpath`, never touching the filesystem — a research
terminal may legitimately be uninstalled) so a `..` segment cannot
walk a research-mode entry's path out of the research tree and past
the raw `startswith` check; `ApprovedTarget` also now genuinely
raises on any post-construction attribute assignment instead of only
claiming to via `__slots__`.
"""

from __future__ import annotations

import os

from rtb.registry.models import Mode, TerminalConfig
from rtb.tester.errors import GuardRefusal

__all__ = [
    "DEFAULT_RESEARCH_PREFIX",
    "ApprovedTarget",
    "approve",
    "assert_write_destination_approved",
    "resolve_research_prefix",
]

# Default research-terminal path prefix (design's "Path defense"
# decision). Physically separates research terminals
# (`C:\MT5\Research-*`) from demo/real (`C:\MT5\Darwinex-*`), the same
# terminal-isolation guardrail as the rest of the architecture. Forward
# slashes here — `_normalize_for_comparison()` below accepts either
# separator.
DEFAULT_RESEARCH_PREFIX = "C:/MT5/Research-"


def _canonicalize(path: str) -> str:
    """Collapse `.`/`..` path segments and normalize separators
    LEXICALLY, without touching the filesystem — `os.path.normpath`,
    never `os.path.realpath`/`Path.resolve()`, because a registered
    terminal may legitimately be uninstalled (no path to stat).

    This MUST run before any prefix comparison. Comparing an
    UN-canonicalized path against `research_prefix` lets a `..`
    segment walk out of the research tree while the raw string still
    starts with the prefix substring — e.g. a research folder path
    followed by `/../Darwinex-Real/<terminal executable>` passes a raw
    `startswith("C:/MT5/Research-")` check even though it resolves
    onto a live/demo terminal (fixed 2026-07-19, adversarial-review
    finding `rtb-mt5/phase2-guard-hardening`; see
    `backend/tests/test_tester_guard.py::TestPathTraversalCannotBypassPrefix`
    for the concrete exploit path)."""
    return os.path.normpath(path)


def _normalize_for_comparison(path: str) -> str:
    """Normalize an already-CANONICALIZED path fragment for prefix
    comparison: backslash to forward slash, then casefold (Windows
    paths are case-insensitive). Callers MUST canonicalize first —
    this function alone does not defeat traversal."""
    return path.replace("\\", "/").casefold()


def _is_within_research_prefix(canonical_path: str, research_prefix: str) -> bool:
    """Path-aware prefix check comparing normalized CANONICAL path
    parts, never raw/un-canonicalized strings.

    `research_prefix` is intentionally a substring prefix rather than
    a full path component (design's "Path defense" decision matches
    every numbered research folder — `Research-01`, `Research-02`,
    ...), so this compares normalized-and-casefolded canonical
    strings rather than requiring a full `os.path.commonpath`
    component match, which would reject that intentional multi-folder
    prefix. Canonicalizing BOTH sides upstream is what defeats
    traversal: once `..`/`.` segments are lexically collapsed, no
    string can straddle outside the prefix while still starting with
    it."""
    canonical_prefix = _normalize_for_comparison(_canonicalize(research_prefix))
    return _normalize_for_comparison(canonical_path).startswith(canonical_prefix)


def assert_write_destination_approved(
    destination: str | os.PathLike[str], approved: object
) -> None:
    """Refuse to write at `destination` unless its FILESYSTEM-RESOLVED
    path lies under the research prefix `approved` was approved with.

    Call this immediately before creating or writing anything whose path
    derives from `approved.path`. `approve()` above is deliberately
    LEXICAL -- a registered terminal may be uninstalled, so there is no
    path to `stat` -- which means a directory junction or symlink can
    satisfy it while resolving into a demo or live terminal's tree, and
    junctions need no elevation on Windows.

    THE DESTINATION, NEVER THE TERMINAL ROOT. An earlier attempt at this
    guard resolved `approved.path`'s own parent and checked THAT, which
    closes only a junction sitting at the terminal root. A junction one
    level down -- at `<terminal>/MQL5`, `MQL5/Profiles`, `MQL5/Experts`
    -- redirects the write just as effectively while the executable's
    own realpath remains genuinely in-prefix, so the root check passed,
    and so did `process.launch()`'s spawn-time check for the same
    reason. Both blind judges caught it. Resolving the destination
    subsumes junctions at EVERY depth, and is the simpler rule.

    Equally important: the destination must be compared against the
    PREFIX, not against some root derived from the same possibly-
    redirected path. `rtb.flow.adapters` previously compared a resolved
    staging directory against a staging root computed from the same
    terminal directory -- both move together under a junction, so the
    comparison passed vacuously.

    Lives here, in the boundary module, rather than being imported from
    `rtb.tester.process`: that module's own equivalent is private, and
    `rtb.tester.compile` deliberately duplicates the logic locally with
    a docstring stating it "must not reach into it". A shared PUBLIC
    helper is what that convention was missing.

    `approved` is typed loosely to keep this defined before
    `ApprovedTarget` itself; every caller passes one."""
    resolved = os.path.realpath(os.fspath(destination))
    prefix = approved.research_prefix  # type: ignore[attr-defined]
    if not _is_within_research_prefix(_canonicalize(resolved), prefix):
        raise GuardRefusal(
            f"refusing to write at {os.fspath(destination)!r}: it resolves to "
            f"{resolved!r}, which is NOT under the research prefix {prefix!r} that "
            f"terminal {approved.terminal_id!r} was approved with. "  # type: ignore[attr-defined]
            "`approve()` checks the path lexically, so a junction or symlink "
            "anywhere along this destination can satisfy it while resolving "
            "elsewhere -- refused BEFORE the write, so nothing lands in a tree "
            "that is not the research one."
        )


def resolve_research_prefix(approved: object, research_prefix: str) -> str:
    """Return THE research boundary for `approved` — the one its token
    was approved against — refusing a caller argument that denotes a
    DIFFERENT boundary.

    Exists because `run_backtest()`/`compile_ea()`/`launch()` each take a
    `research_prefix` PARAMETER while the token they are handed already
    carries its own (`ApprovedTarget.research_prefix`, added by change
    `tester-write-containment`), and the two were checked independently:
    `run_backtest()` validated the `.set` destination against the TOKEN's
    prefix (`assert_write_destination_approved`) and then handed
    `launch()` the PARAMETER, which is what the spawned executable's
    realpath was re-checked against. Every caller in this codebase passes
    the same value for both, so the split was latent rather than
    exploited — but nothing MADE them agree, and an invariant that holds
    only while every caller behaves is not an invariant. A caller that
    approved against `C:/MT5/Research-` and then passed
    `research_prefix="C:/"` would have had its writes confined to the
    research tree and its SPAWN allowed from anywhere under `C:/`.

    Resolving instead of merely comparing is the point: the return value
    is the TOKEN's own string, so a caller that threads it downstream
    (both `run_backtest()` and `compile_ea()` do) has exactly one source
    for the boundary from that line on.

    The comparison is SEMANTIC, never raw string equality — the same
    canonicalize-then-normalize the prefix checks themselves use. A
    caller passing `C:\\MT5\\Research-` for a token approved with
    `C:/MT5/Research-` denotes the identical boundary, and refusing it
    would be an outage rather than caution. What is refused is a
    genuinely different boundary — wider OR narrower. Narrower is
    harmless on its own, but it is still two sources disagreeing about
    one fact, and there is no legitimate caller that needs it.

    `approved` is typed loosely for the same reason
    `assert_write_destination_approved` above is: to keep this defined
    before `ApprovedTarget` itself. Every caller passes one."""
    token_prefix: str = approved.research_prefix  # type: ignore[attr-defined]
    if _normalize_for_comparison(_canonicalize(research_prefix)) != _normalize_for_comparison(
        _canonicalize(token_prefix)
    ):
        raise GuardRefusal(
            f"research_prefix {research_prefix!r} was supplied for terminal "
            f"{approved.terminal_id!r}, whose ApprovedTarget was approved against "  # type: ignore[attr-defined]
            f"{token_prefix!r} -- refusing to run with two disagreeing research "
            "boundaries: the write-containment checks read the token's prefix while "
            "the spawn-time re-check reads the argument, so a run under both would "
            "confine its writes and its process launch to different trees. Pass the "
            "prefix the token was approved with, or approve a fresh token for the "
            "boundary you mean."
        )
    return token_prefix


def _validate(terminal: TerminalConfig, *, research_prefix: str) -> str:
    """Raise `GuardRefusal` unless `terminal` is `research`-mode AND its
    CANONICALIZED path lies under `research_prefix`. Shared by
    `approve()` and `ApprovedTarget.__init__` so the same checks run on
    both the normal path and any attempt to construct `ApprovedTarget`
    directly (defense in depth, spec `tester-launch-guard`).

    Returns the canonicalized path so callers store THAT, never the
    raw registry string — a downstream launcher trusts
    `ApprovedTarget.path` verbatim."""
    if terminal.mode is not Mode.RESEARCH:
        raise GuardRefusal(
            f"terminal {terminal.id!r} has mode {terminal.mode!r}; only "
            "research-mode terminals may be launched — audit_readonly "
            "terminals (demo or real) are refused unconditionally, no "
            "override path exists."
        )

    canonical_path = _canonicalize(terminal.path)
    if not _is_within_research_prefix(canonical_path, research_prefix):
        raise GuardRefusal(
            f"terminal {terminal.id!r} resolved path {terminal.path!r} "
            f"(canonicalized: {canonical_path!r}) lies outside the "
            f"configured research path prefix {research_prefix!r}; "
            "refused for path-prefix mismatch even though its declared "
            "mode is research (path-prefix defense-in-depth check)."
        )

    return canonical_path


class ApprovedTarget:
    """The only token that grants permission to launch a terminal
    process. Produced by `approve()`.

    Defense in depth (mirrors `rtb.permissions.factory.ToolSet`'s
    re-validation pattern, risk-review finding
    `rtb-mt5/safety-readonly-runtime-enforcement`): `__init__` re-runs
    the exact same mode + path-prefix validation `approve()` uses,
    against the CANONICALIZED path. A caller who tries to construct
    `ApprovedTarget(...)` directly with a hand-picked
    `TerminalConfig`/`research_prefix` combination that would never
    have passed `approve()` fails loudly here too — there is no way to
    mint a valid `ApprovedTarget` for a terminal that would not also
    pass `approve()`. `.path` always holds the canonicalized form, never
    the raw registry string.

    Genuinely immutable (fixed 2026-07-19, adversarial-review finding
    `rtb-mt5/phase2-guard-hardening` — `__slots__` alone restricts
    which attribute NAMES can exist, it does not stop reassignment):
    `__setattr__`/`__delattr__` are overridden to always raise
    `AttributeError` once construction has finished, so no attribute
    can be reassigned or deleted after construction.
    """

    __slots__ = ("_mode", "_path", "_research_prefix", "_terminal_id")

    def __init__(self, terminal: TerminalConfig, *, research_prefix: str) -> None:
        canonical_path = _validate(terminal, research_prefix=research_prefix)
        object.__setattr__(self, "_terminal_id", terminal.id)
        object.__setattr__(self, "_path", canonical_path)
        object.__setattr__(self, "_mode", terminal.mode)
        # Change `tester-write-containment`: the token now REMEMBERS the
        # boundary it was approved against, instead of validating with it
        # and discarding it.
        #
        # Downstream code that writes into the terminal's tree has to
        # re-check that boundary against the FILESYSTEM-RESOLVED path,
        # because `_validate()` above is deliberately LEXICAL only and a
        # junction can satisfy it while resolving elsewhere. Without this
        # field such code had two bad options: assume
        # `DEFAULT_RESEARCH_PREFIX` -- wrong for any caller that approved
        # against a different one, which is every test and any
        # non-default deployment -- or thread the prefix through call
        # chains that otherwise have no interest in it.
        object.__setattr__(self, "_research_prefix", research_prefix)

    def __setattr__(self, name: str, value: object) -> None:
        raise AttributeError(
            f"ApprovedTarget is immutable; cannot set {name!r} after construction"
        )

    def __delattr__(self, name: str) -> None:
        raise AttributeError(
            f"ApprovedTarget is immutable; cannot delete {name!r}"
        )

    @property
    def terminal_id(self) -> str:
        return self._terminal_id

    @property
    def path(self) -> str:
        return self._path

    @property
    def research_prefix(self) -> str:
        """The boundary this token was approved against. Read by the
        write-containment checks in `rtb.tester.backtest.run_backtest`
        and `rtb.flow.adapters`, which must re-verify it against the
        REALPATH before writing into the terminal's tree."""
        return self._research_prefix

    @property
    def mode(self) -> Mode:
        return self._mode

    def __repr__(self) -> str:
        return f"ApprovedTarget(terminal_id={self._terminal_id!r}, path={self._path!r})"


def approve(
    registry: object,
    terminal_id: str,
    *,
    research_prefix: str = DEFAULT_RESEARCH_PREFIX,
) -> ApprovedTarget:
    """Resolve `terminal_id` via `registry` and authorize a launch.

    Fail closed on every path:
    - unknown/unresolvable `terminal_id` (`registry.get` raises
      `KeyError`) → `GuardRefusal`, never a default-approved result;
    - ANY other registry lookup error → `GuardRefusal`, never defaults
      to authorized (spec scenario "registry lookup errors");
    - resolved terminal's mode is not `research` → `GuardRefusal`
      (delegated to `_validate`, shared with `ApprovedTarget`);
    - resolved terminal's path is outside `research_prefix` →
      `GuardRefusal` (delegated to `_validate`).

    Returns an `ApprovedTarget` only when every check above passes.
    `registry` is typed `object` here rather than
    `rtb.registry.TerminalRegistry` so any object implementing `.get`
    (including a test double that raises a non-`KeyError`) can be
    passed — this guard must fail closed regardless of the registry
    implementation's error behavior, not assume `TerminalRegistry`'s
    specific contract.
    """
    if not terminal_id:
        raise GuardRefusal("empty terminal id; refusing to authorize any launch")

    try:
        terminal = registry.get(terminal_id)  # type: ignore[attr-defined]
    except KeyError as exc:
        raise GuardRefusal(
            f"unknown terminal {terminal_id!r}; refusing to authorize any launch"
        ) from exc
    except Exception as exc:  # noqa: BLE001 — fail closed on ANY registry error
        raise GuardRefusal(
            f"registry lookup failed for terminal {terminal_id!r} "
            f"({exc.__class__.__name__}: {exc}); refusing to authorize any "
            "launch — never defaults to authorized on a lookup error."
        ) from exc

    return ApprovedTarget(terminal, research_prefix=research_prefix)
