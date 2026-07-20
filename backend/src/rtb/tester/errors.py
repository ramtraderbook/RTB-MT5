"""Strategy Tester error types.

`TesterError` is the base for every typed error raised by `rtb.tester`.
`GuardRefusal` is the fail-closed refusal raised by `guard.approve()`
(and by `guard.ApprovedTarget.__init__` itself, defense in depth) — it
is the ONLY way a launch is denied. There is no boolean/falsy return
path a caller could ignore instead: a caller either receives a valid
`ApprovedTarget` or an exception propagates (spec
`tester-launch-guard`, requirement "Only research-mode terminals may be
launched").

`CompileError`, `BacktestError`, and `ReportParseError` are declared
here now (task 1.1) so later PRs (compilation, backtest, report
parsing) can import a stable error hierarchy without touching this
module again; they are not raised anywhere yet in this PR1 slice.

`ProcessLaunchError` is added in PR2 (`rtb.tester.process`) — raised by
the generic guarded launcher itself on a timeout or (when the caller
has not opted out via `check_exit_code=False`) a non-zero exit code.
"""

from __future__ import annotations

__all__ = [
    "BacktestError",
    "CompileError",
    "ConfigError",
    "GuardRefusal",
    "ProcessLaunchError",
    "ReportParseError",
    "TesterError",
]


class TesterError(Exception):
    """Base class for every typed error raised by `rtb.tester`."""


class ConfigError(TesterError):
    """Raised by `rtb.tester.config_gen` when a caller-supplied config
    field (a `BacktestConfig` string field, or a `write_ea_set_file()`
    key/value) contains a newline (`\\r`/`\\n`) or other control
    character. Fail-closed defense against CRLF/INI injection: such a
    field, if ever written verbatim into an `.ini`/`.set` line, could
    inject additional lines/sections (e.g. a forged `[Common]` block
    carrying `Login`/`Password`/`Server`) that bypass the per-line
    `_assert_tester_only_keys()` allowlist check, which can only ever
    validate the lines this module intentionally builds — not lines
    smuggled inside a single field's value."""


class GuardRefusal(TesterError):
    """Raised whenever the launch guard refuses to authorize a launch.

    Fail closed: raised for every refusal path — unknown/unresolvable
    terminal id, a registry lookup error, a non-`research` mode
    (including `audit_readonly`, demo or real), or a research-mode
    terminal whose resolved path lies outside the configured research
    path prefix. There is no override path and no partial/default
    "approved" object returned instead of raising (spec
    `tester-launch-guard`).
    """


class CompileError(TesterError):
    """Raised when EA compilation fails or its output cannot be
    verified (wired in a later PR — EA compilation)."""


class ProcessLaunchError(TesterError):
    """Raised by `rtb.tester.process.launch()` when the underlying
    `ProcessRunner` reports a timeout, or (unless the caller passes
    `check_exit_code=False`) a non-zero exit code. Never swallowed —
    every timeout and every non-zero exit is surfaced through this
    exception, carrying the exit code and captured stdout/stderr (spec
    `tester-process-control`, requirements "Timeout enforced" and
    "Non-zero exit surfaced, not swallowed")."""


class BacktestError(TesterError):
    """Raised when a backtest run fails or its report cannot be
    verified (wired in a later PR — backtest single run)."""


class ReportParseError(TesterError):
    """Raised when a tester report cannot be parsed (wired in a later
    PR — backtest report parsing). Never returns a partial or
    default-filled result instead of raising."""
