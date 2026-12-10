"""Single strategy-tester backtest run (PR4, Phase 2; runner fixes,
PR2, Phase 4c `phase-4c-real-terminal-compat`).

`run_backtest()` is the ONLY public entry point this module adds. Like
`compile.py` (PR3), it never spawns a process directly — this module
imports no `subprocess`/`os.system`/`os.startfile`/..., and contains
no research-terminal or MetaEditor executable-name literal (standing
structural no-unguarded-spawn gate,
`backend/tests/test_tester_structural_guard.py`). Every actual spawn
goes through `rtb.tester.process.launch()`, completely unmodified by
this PR — the exact same choke-point pattern PR3 established for
compilation.

## Flow

`run_backtest()` requires a pre-minted `guard.ApprovedTarget` (spec
`backtest-single-run`, requirement "Backtest passes through the
guard") — obtain one via `guard.approve(registry, terminal_id)` first.
A caller with only an `audit_readonly` (or any other non-research)
terminal id can never construct a valid `approved` in the first place,
so it never reaches this function at all, and the research terminal's
executable is never launched.

Given `approved`, this function:

1. Creates an isolated per-job working directory (`cwd`, or a fresh
   `jobs_root/<uuid4>` if `cwd` is omitted — same pattern as
   `process.launch()` itself and `compile.py`), always made ABSOLUTE
   (see "Real-terminal compatibility fixes" below).
2. Relativizes `ex5_path` against the terminal's own `MQL5\\Experts`
   directory (see "Real-terminal compatibility fixes").
3. Builds a `config_gen.BacktestConfig` and writes a tester-section-only
   `.ini` (`config_gen.write_tester_ini()`) into the job directory.
   Writes a `.set` with ordinary EA inputs and the program-owned namespace
   (`config_gen.write_ea_set_file()`) — see "EA inputs (`.set`) wiring"
   below for WHERE, which is NOT the job directory.
4. Calls `process.launch(approved, args=["/config:<ini>"], ...)`.
   Unlike PR3's MetaEditor, the research terminal's exit code in
   tester mode IS a meaningful success/failure signal (donor
   convention) — this call uses `launch()`'s default
   `check_exit_code=True`, so a non-zero exit already raises
   `ProcessLaunchError` inside `launch()` itself.
5. Catches `ProcessLaunchError` and re-raises it as this module's own
   typed failure, so callers never have to know about `process.py`'s
   internal error types (spec requirement: timeout/non-zero exit
   "surfaced" as a clear backtest error, not swallowed). The mapping is
   SPLIT by whether the process ever ran: a `ProcessRanError` (non-zero
   exit, or a timeout — both of which a candidate EA can cause) becomes
   the base `BacktestError`, while a never-started condition becomes
   `BacktestLaunchError`, a `BacktestError` subclass a caller may catch
   first to tell an environment fault from a candidate defect. Follows
   `compile_ea()`'s own `CompileLaunchError` mapping; those two are the
   only places in `rtb` that MAP a `ProcessLaunchError` onto a domain
   error (`rtb.mcp.verification` also catches the type, but to render
   it, not to re-raise it as something else).
6. Independently verifies the expected report file actually exists on
   disk before returning its path — never trusts the exit code alone
   for that (design's "Success detection" decision, same discipline as
   PR3's `.ex5` check): a `0` exit code with no report is STILL a
   failure, raised as `BacktestError` (spec `backtest-single-run`,
   requirement "Successful run verifies report produced").

   That verification is a BOUNDED WAIT, not a single look (change
   `backtest-restart-safe-report`). Process exit and report production
   are not the same event: with an MT5 LiveUpdate pending, the spawned
   terminal hands off to an updater and exits 0 without running the
   tester, and a restarted build writes the report seconds later. A
   report already present when the process exits is returned
   immediately at no cost; only its ABSENCE starts the wait. See
   `DEFAULT_REPORT_WAIT_SECONDS` and `_await_report()`. The wait can
   only ever DELAY a failure — it never converts one into a success
   that would not otherwise have occurred.

## Real-terminal compatibility fixes (Phase 4c, PR2)

A real-terminal validation run surfaced three runner bugs, all traced
to incident Engram `rtb-mt5/terminal-isolation-process-kill`:

1. **`Expert=` must be relative to `MQL5\\Experts`, never absolute.**
   MT5 always prepends `Experts\\` itself when resolving `Expert=`, so
   an absolute (or differently-rooted) value double-prefixes and the
   EA is never found. `ex5_path` is relativized against
   `<terminal_dir>/MQL5/Experts` (`terminal_dir` derived from
   `os.path.realpath(approved.path)`'s own parent directory — the same
   computation `process.launch()` performs internally at spawn time,
   so both agree on where the terminal actually lives). A path that is
   not under that directory fails closed with `BacktestError` BEFORE
   the research terminal is ever launched — never silently truncated
   or guessed at.
2. **Report location.** `Report=` is now written as a BARE, unique
   name (`report_<uuid8>`, no path, no extension) — a portable-install
   terminal (`process.launch()`'s `/portable` flag, PR2) writes
   `<name>.htm` relative to ITS OWN data directory, which for a
   portable install IS the install directory
   (`os.path.realpath(approved.path).parent` — the same `terminal_dir`
   used for `Expert=` relativization above), never the job's working
   directory and never an absolute `Report=` value (MT5 does not
   honor one). After a successful run, this module independently
   verifies `<terminal_dir>/<name>.htm` actually exists (never trusts
   the exit code alone — same discipline as `.ex5` verification),
   copies it into the job directory as `report.htm`, and copies any
   sibling `<name>*.png` chart artifacts alongside it. A missing
   report still fails closed as `BacktestError`, exactly as before —
   only WHERE it looks changed. This report-location resolution ONLY
   works for a portable-install terminal: `run_backtest()` fails
   closed with a clear `BacktestError` BEFORE ever launching when
   `portable=False` is passed (phase-4c review backlog, CONFIRMED-
   SEVERE fix) — a non-portable terminal writes `Report=` relative to
   the shared per-user MT5 data directory instead, whose location this
   module does not resolve. Once the report and PNGs are safely
   copied into the job directory, this module also ATTEMPTS to delete
   the originals out of `terminal_dir` (phase-4c review backlog,
   WARNING fix) — otherwise the terminal install directory accumulates
   an unbounded `.htm`+PNG set for every backtest ever run against it.
   The report copy and every PNG copy are wrapped so an `OSError`
   during COPY surfaces as a typed `BacktestError` with context, never
   a raw, unannotated exception — the copy is what the caller depends
   on. Cleanup of the ORIGINALS afterward is BEST-EFFORT ONLY
   (phase-4c softening-pass fix): a transient failure to unlink an
   original (e.g. a Windows AV/indexer file lock) is swallowed per
   file, never raised as `BacktestError` — the copy already succeeded,
   so a successful backtest is never reported as failed over
   after-the-fact housekeeping.
3. **Absolute paths.** The job directory and the `.ini` path built from
   it are always absolute (job directory made absolute the same way
   `process.launch()` does — see that module's docstring), so the
   `/config:<ini_path>` argument handed to the terminal is never
   relative.

## EA inputs (`.set`) wiring (fix `phase-2-tester-hardening`, F1)

MT5's Strategy Tester loads EA inputs ONLY via an `ExpertParameters=
<setfilename>` key inside the tester `.ini`, resolved relative to the
terminal data directory's `MQL5\\Profiles\\Tester\\` folder — never the
job's own working directory. A prior version of this module wrote a
`.set` file into the job directory but never emitted
`ExpertParameters=` at all, so every backtest silently ran with
compiled EA defaults regardless of `inputs=`.

For every run, `run_backtest()` writes the `.set` file
to `<terminal_dir>/MQL5/Profiles/Tester/<unique_name>.set` (parents
created as needed; `<unique_name>` is a fresh `rtb_<uuid8>` per run, so
concurrent runs against the same terminal can never collide) and sets
`BacktestConfig.expert_parameters` to that bare filename, so
`config_gen._build_tester_ini_lines()` emits the `ExpertParameters=`
line. Every run now writes a `.set`, even with empty ordinary inputs,
to inject the program-owned `InpRTBPendingNamespace`. It binds the job's
resolved path, encoded ordinary inputs, effective tester configuration and
expert digest; scratch report/set filenames do not affect it. Caller
substitution is refused before artifacts or dispatch. Nonkernel experts may
ignore this input. This is not attestation and changes no receipt identity.
After the run (success or failure), the written `Profiles\\Tester` `.set` file is
best-effort deleted (`unlink(missing_ok=True)`, same discipline as the
report-artifact cleanup above) — it is scratch state for a single run,
not something that should accumulate in the terminal's own directory.
"""

from __future__ import annotations

import dataclasses
import hashlib
import json
import math
import os
import secrets
import shutil
import time
import uuid
from collections.abc import Callable, Mapping
from contextlib import contextmanager, suppress
from dataclasses import dataclass, replace
from datetime import UTC, date, datetime
from pathlib import Path
from typing import TYPE_CHECKING

from rtb.operator_jobs.progress import claim_attribution_from_environment
from rtb.tester import process
from rtb.tester.attestation import (
    MarketDivergenceEvidence,
    TickAttestationError,
    TickStreamEvidence,
    ValidMarketDivergence,
    canonical_attestation_frame,
    decode_owned_journal,
    extract_attestation_frames,
    reconstruct_owned_attestation,
)
from rtb.tester.config_gen import (
    BacktestConfig,
    _build_tester_ini_lines,
    write_ea_set_file,
    write_tester_ini,
)
from rtb.tester.errors import (
    BacktestError,
    BacktestJournalSealError,
    BacktestLaunchError,
    ConfigError,
    OwnedJournalSealError,
    ProcessLaunchError,
    ProcessRanError,
    TickDataError,
)
from rtb.tester.guard import (
    DEFAULT_RESEARCH_PREFIX,
    ApprovedTarget,
    assert_write_destination_approved,
    resolve_research_prefix,
)
from rtb.tester.pending_registry import PendingRegistryAuthority, PendingRegistryRefusal
from rtb.tester.profile import TesterExecutionProfile
from rtb.tester.receipt import (
    DatasetAttestation,
    EffectiveRunInputs,
    EffectiveTesterConfiguration,
    PostRunEvidence,
    ReservationIdentity,
    TesterExecutionReceipt,
    hash_report,
)
from rtb.tester.tickdata import (
    EvaluationDatasetManifestV2,
    TickDatasetSnapshot,
    canonical_tick_dataset_json,
    tick_dataset_sha256,
)


def _dataset_probe_identity(value: object) -> tuple[str, int]:
    """Return canonical digest/count for either legacy cache or scoped ticks."""
    from rtb.tester.attestation import TickStreamEvidence

    if isinstance(value, TickStreamEvidence):
        return value.digest, value.count
    if isinstance(value, TickDatasetSnapshot):
        return tick_dataset_sha256(canonical_tick_dataset_json(value)), -1
    raise BacktestError("dataset attestation is unavailable or malformed")

if TYPE_CHECKING:
    from rtb.storage.evidence import ProfessionalAttemptRepository

__all__ = [
    "DEFAULT_REPORT_WAIT_SECONDS",
    "REPORT_WAIT_POLL_SECONDS",
    "AttestedBacktestResult",
    "execute_attested_backtest",
    "execute_attested_diagnostic_backtest",
    "run_backtest",
    "run_attested_backtest",
]

# How long `run_backtest()` keeps waiting for the report AFTER the
# process it spawned has exited, before giving up (change
# `backtest-restart-safe-report`).
#
# WHY A WAIT EXISTS AT ALL: this module's success criterion is the
# report file, but the event it can observe is process exit, and MT5
# separates the two. With a LiveUpdate pending, the spawned research
# terminal hands the job to an updater and exits 0 in ~150 ms
# WITHOUT running the tester; a restarted build then picks the same
# `/config:<ini>` back up seconds later. Measured 2026-07-27 on
# `research_01` (build 5833 -> 6061): exit 0 at 18:51:21.091, restarted
# build up at 18:51:25.175, tester reaching the EA at 18:51:28.416 --
# 7.3 s after the exit this module used to treat as final.
#
# 45 s is a JUDGEMENT, not a derivation. There is exactly one measured
# handoff in-tree (above) and no measurement anywhere of report-write
# latency after tester completion. It sits well clear of that observed
# handoff without letting a genuinely broken run hold a grid point
# hostage for minutes. It is a `run_backtest()` PARAMETER precisely
# because it is a judgement -- callers who know better may say so.
DEFAULT_REPORT_WAIT_SECONDS = 45.0

# Gap between samples once the wait has actually begun. Mirrors
# `process.OWN_TERMINAL_WAIT_POLL_SECONDS`.
REPORT_WAIT_POLL_SECONDS = 1.0

_INI_FILENAME = "tester.ini"
_REPORT_FILENAME = "report.htm"
_EXPERTS_SUBDIR = Path("MQL5") / "Experts"
# Where MT5 actually resolves an `ExpertParameters=<name>.set` `.ini`
# value from — relative to the terminal's OWN data directory, never the
# job's working directory (fix `phase-2-tester-hardening`, F1). The
# job-dir `tester.set` this module previously wrote was NEVER read by
# MT5 at all — `ExpertParameters=` was never emitted in the `.ini` in
# the first place, so every EA `inputs=` value was silently ignored.
_PROFILES_TESTER_SUBDIR = Path("MQL5") / "Profiles" / "Tester"
_PENDING_NAMESPACE_INPUT = "InpRTBPendingNamespace"
_LIMIT_COMPLETION_INPUT = "InpRTBRequireLimitCompletion"


def _checked_pending_inputs(inputs: object) -> dict[str, object] | None:
    if inputs is None:
        return None
    # Validate the actual snapshot handed to the writer, including the pair
    # iterables historically accepted by its dict() conversion.
    try:
        values = dict(inputs)
    except (TypeError, ValueError) as exc:
        raise BacktestError("invalid tester inputs") from exc
    _reject_pending_namespace(values)
    return values


def _reject_pending_namespace(inputs: object) -> None:
    # Authoring adapters call this before staging and preserve the caller's
    # typed mapping; record-level dispatch checks the normalized snapshot.
    if inputs is None:
        return
    if not isinstance(inputs, Mapping):
        raise BacktestError("authoring tester inputs must be a mapping")
    if any(key in inputs for key in (
        _PENDING_NAMESPACE_INPUT, "InpRTBPendingCommonRoot", "InpRTBPendingProfileSha256",
    )):
        raise BacktestError("caller attempted to substitute program-owned pending namespace")
    if _LIMIT_COMPLETION_INPUT in inputs:
        raise BacktestError("caller attempted to substitute program-owned LIMIT mode")


def _bind_profile_pending_authority(profile: TesterExecutionProfile, kwargs: dict) -> None:
    supplied = kwargs.get("pending_registry_authority")
    if supplied is not None:
        if not isinstance(supplied, PendingRegistryAuthority):
            raise PendingRegistryRefusal("pending authority must be profile-derived")
        supplied.require_profile(profile)
    else:
        # Existing no-root custom boundary seams remain unchanged. Any present
        # root still requires the actual validated typed profile, never a duck
        # typed object or caller root string.
        if getattr(profile, "commondata_path", None) is None:
            return
        supplied = PendingRegistryAuthority.from_profile(profile)
        if supplied is not None:
            kwargs["pending_registry_authority"] = supplied


def _pending_expert_hash(ex5_path: str | Path, expected: str | None) -> str:
    if expected is None:
        return hash_report(str(ex5_path))
    try:
        measured = hash_report(str(ex5_path))
    except OSError as exc:
        raise PendingRegistryRefusal("LIMIT verified binary is unavailable") from exc
    if measured != expected:
        raise PendingRegistryRefusal("LIMIT staged binary differs from the verified build")
    return measured


def _inject_pending_namespace(
    path: Path, *, config: BacktestConfig, job_dir: Path, ex5_path: str | Path,
    expected_ex5_sha256: str | None = None,
) -> str:
    """Bind encoded inputs and effective configuration, excluding scratch filenames.

    Use the existing writers' encoding rather than imposing JSON-compatible EA
    value types. Hashing is scope separation, not proof of EA/file persistence.
    """
    encoded = path.read_bytes()
    # Only the writer's physical CRLF separates inputs. Unicode line/paragraph
    # separators are permitted value bytes, not delimiters: splitlines() would
    # erase their distinction and grant different configurations the same scope.
    text = encoded.decode("utf-16-le").removeprefix("\ufeff")
    lines = text.removesuffix("\r\n").split("\r\n") if text else []
    configuration = [
        line for line in _build_tester_ini_lines(config)
        if not line.startswith(("Report=", "ExpertParameters="))
    ]
    payload = json.dumps(
        {"domain": "rtb.pending-namespace.v1", "job": str(job_dir.resolve()),
         "configuration": configuration, "inputs": sorted(lines),
         "expert_sha256": _pending_expert_hash(ex5_path, expected_ex5_sha256)},
        sort_keys=True, separators=(",", ":"), allow_nan=False,
    )
    namespace = hashlib.sha256(payload.encode("utf-8")).hexdigest()
    # Empty ordinary inputs have no BOM; non-empty inputs already have it.
    prefix = encoded or "\ufeff".encode("utf-16-le")
    path.write_bytes(prefix + f"{_PENDING_NAMESPACE_INPUT}={namespace}\r\n".encode("utf-16-le"))
    return namespace


@dataclass(frozen=True, slots=True)
class AttestedBacktestResult:
    report_path: Path
    receipt: TesterExecutionReceipt
    frames: tuple[str, ...] = ()
    diagnostic_log: bytes = b""
    observations: tuple[object, ...] = ()
    market_divergence: MarketDivergenceEvidence | None = None


def make_owned_process_runner(
    *, frame_admission: Callable[[bytes], bool] | None = None, **kwargs: object,
) -> process.OwnedProcessRunner:
    """Construct the reviewed process owner with its journal admission rule."""
    if frame_admission is not None:
        if "journal_ready" in kwargs:
            raise ValueError("journal admission is specified twice")
        kwargs["journal_ready"] = frame_admission
    return process.OwnedProcessRunner(**kwargs)


def _utc_now() -> str:
    return datetime.now(UTC).replace(microsecond=0).strftime("%Y-%m-%dT%H:%M:%SZ")


@contextmanager
def _locked_ex5(path: Path):
    """Attest bytes while Windows denies write/delete/replace but permits MT5 reads."""
    if os.name != "nt":
        raise BacktestError("immutable EX5 execution locking requires Windows")
    try:
        import win32con
        import win32file

        handle = win32file.CreateFile(
            str(path),
            win32con.GENERIC_READ,
            win32con.FILE_SHARE_READ,
            None,
            win32con.OPEN_EXISTING,
            win32con.FILE_ATTRIBUTE_NORMAL,
            None,
        )
    except Exception as exc:
        raise BacktestError("immutable EX5 execution lock could not be established") from exc
    try:
        digest = hashlib.sha256()
        while True:
            _status, chunk = win32file.ReadFile(handle, 64 * 1024)
            if not chunk:
                break
            digest.update(chunk)
        yield digest.hexdigest()
    finally:
        handle.Close()


def _run_locked_ex5(run, path: Path, expected_sha256: str, *args, **kwargs):
    with _locked_ex5(path) as locked_sha256:
        if locked_sha256 != expected_sha256:
            raise BacktestError("EX5 changed before the attested tester boundary")
        return run(*args, **kwargs)


def _prepare_attested_request(
    ex5_path: str | Path,
    *,
    profile: TesterExecutionProfile,
    period: str,
    from_date: date,
    to_date: date,
    pre: object | None,
    effective_probe: Callable[[], EffectiveTesterConfiguration] | None,
    effective_inputs_probe: Callable[[], EffectiveRunInputs] | None,
    reservation_identity: ReservationIdentity,
    decisive: bool,
    inputs: object,
) -> tuple[str, str]:
    if decisive:
        profile.require_decisive()
    if pre is None:
        raise BacktestError("pre-run dataset attestation is unavailable")
    pre_run_sha256, _pre_count = _dataset_probe_identity(pre)
    try:
        from rtb.tester.tickdata import parse_evaluation_dataset_manifest, require_evaluation_window

        manifest: EvaluationDatasetManifestV2 | None = parse_evaluation_dataset_manifest(
            profile.dataset_snapshot_json
        )
    except (TypeError, ValueError, TickDataError):
        manifest = None
    expected_dataset_sha256 = profile.dataset_sha256
    if manifest is not None:
        expected_dataset_sha256 = require_evaluation_window(
            manifest,
            f"{from_date.isoformat()}T00:00:00Z",
            f"{to_date.isoformat()}T00:00:00Z",
        ).tick_sha256
    if pre_run_sha256 != expected_dataset_sha256:
        raise BacktestError("pre-run dataset does not match the requested profile window")
    if effective_probe is None or not callable(effective_probe):
        raise BacktestError("effective tester configuration attestation is unavailable")
    if effective_inputs_probe is None or not callable(effective_inputs_probe):
        raise BacktestError("effective tester input attestation is unavailable")
    if not isinstance(inputs, Mapping):
        raise BacktestError("effective tester parameters are unavailable")
    parameters_json = json.dumps(
        dict(inputs),
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    )
    expected = replace(
        reservation_identity,
        code_sha256=hash_report(str(ex5_path)),
        requested_profile_sha256=profile.canonical_sha256(),
        terminal_id=profile.terminal_id,
        terminal_build=profile.terminal_build,
        dataset_sha256=profile.dataset_sha256,
        model=profile.model,
        requested_period=period,
        requested_parameters_json=parameters_json,
        requested_window_from_utc=f"{from_date.isoformat()}T00:00:00Z",
        requested_window_to_utc=f"{to_date.isoformat()}T00:00:00Z",
    )
    reservation_identity.require_complete()
    if reservation_identity != expected:
        differing = tuple(
            field.name
            for field in dataclasses.fields(ReservationIdentity)
            if getattr(reservation_identity, field.name) != getattr(expected, field.name)
        )
        raise BacktestError(
            "supplied reservation does not match the requested tester run: "
            + ", ".join(differing)
        )
    return pre_run_sha256, parameters_json


def _bind_attestation_refusal(
    exc: TickAttestationError, report: Path | None, reservation_identity: ReservationIdentity,
    owned_evidence_probe: Callable[[], tuple[object, object, str]] | None,
) -> None:
    if report is None or not report.is_file():
        return
    with suppress(OSError):
        binding = {
            "report_path": str(report.resolve()),
            "report_sha256": hash_report(str(report)),
            "reservation_sha256": reservation_identity.canonical_sha256(),
        }
        if owned_evidence_probe is not None:
            from rtb.owned_process import (
                PostRunArtifactEvidence,
                SpawnOriginIdentity,
                owned_artifact_composite_sha256,
            )

            try:
                origin, artifacts, composite = owned_evidence_probe()
                if (
                    isinstance(origin, SpawnOriginIdentity)
                    and isinstance(artifacts, PostRunArtifactEvidence)
                    and origin.lease_sha256 == binding["reservation_sha256"]
                    and artifacts.report_sha256 == binding["report_sha256"]
                    and owned_artifact_composite_sha256(origin, artifacts) == composite
                ):
                    binding.update({
                        "spawn_origin_json": origin.canonical_json(),
                        "artifact_evidence_json": artifacts.canonical_json(),
                        "owned_composite_sha256": composite,
                    })
            except (OSError, TypeError, ValueError):
                pass  # Unsealed evidence cannot authorize recovery.
        exc.report_binding = binding


def execute_attested_backtest(
    approved: ApprovedTarget,
    ex5_path: str | Path,
    *,
    profile: TesterExecutionProfile,
    period: str,
    from_date: date,
    to_date: date,
    dataset_probe: Callable[[str], TickDatasetSnapshot | None],
    reservation_identity: ReservationIdentity,
    effective_probe: Callable[[], EffectiveTesterConfiguration] | None = None,
    effective_inputs_probe: Callable[[], EffectiveRunInputs] | None = None,
    tester_runner: Callable[..., Path] | None = None,
    owned_evidence_probe: Callable[[], tuple[object, object, str]] | None = None,
    decisive: bool = True,
    _pre_run_snapshot: TickDatasetSnapshot | None = None,
    **kwargs: object,
) -> AttestedBacktestResult:
    """Run once and return observed receipt facts without touching a ledger.

    ``dataset_probe`` is the explicit cache-consumption boundary. It is
    called for ``pre``, ``consumed`` and ``post``; returning ``None`` for
    consumed evidence creates an honest inconclusive receipt rather than
    inferring consumption from a stable cache pin.
    """
    if "inputs" in kwargs:
        kwargs["inputs"] = _checked_pending_inputs(kwargs["inputs"])
    inputs = kwargs.get("inputs", {})
    _bind_profile_pending_authority(profile, kwargs)
    pre = _pre_run_snapshot or dataset_probe("pre")
    pre_run_sha256, requested_parameters_json = _prepare_attested_request(
        ex5_path,
        profile=profile,
        period=period,
        from_date=from_date,
        to_date=to_date,
        pre=pre,
        effective_probe=effective_probe,
        effective_inputs_probe=effective_inputs_probe,
        reservation_identity=reservation_identity,
        decisive=decisive,
        inputs=inputs,
    )
    assert effective_probe is not None and effective_inputs_probe is not None
    requested_window_from_utc = f"{from_date.isoformat()}T00:00:00Z"
    requested_window_to_utc = f"{to_date.isoformat()}T00:00:00Z"
    run: Callable[..., Path] = tester_runner or run_backtest
    execution_ex5 = Path(ex5_path).with_name(f".rtb-{reservation_identity.attempt_nonce}.ex5")
    report: Path | None = None
    try:
        if isinstance(approved, ApprovedTarget):
            assert_write_destination_approved(execution_ex5, approved)
        shutil.copyfile(ex5_path, execution_ex5)
        report = _run_locked_ex5(
            run,
            execution_ex5,
            reservation_identity.code_sha256,
            approved,
            execution_ex5,
            symbol=profile.symbol,
            symbol_suffix=profile.symbol_suffix,
            period=period,
            from_date=from_date,
            to_date=to_date,
            deposit=profile.deposit,
            currency=profile.currency,
            leverage=profile.leverage,
            model=profile.model,
            **kwargs,
        )
        # The boundary itself must be present before spending the run, but its
        # observation is intentionally sampled only after MT5 has completed and
        # the report exists.  Sampling before launch merely echoes requested state
        # and cannot detect a terminal substitution made during execution.
        effective = effective_probe()
        if effective is None:
            raise BacktestError("effective tester configuration attestation is unavailable")
        observed_inputs = effective_inputs_probe()
        if not isinstance(observed_inputs, EffectiveRunInputs):
            raise BacktestError("effective tester input attestation is unavailable")
        observed_inputs.require_canonical()
        if observed_inputs.period != period:
            raise BacktestError(
                f"effective tester period mismatch: expected {period!r}, "
                f"got {observed_inputs.period!r}"
            )
        if observed_inputs.parameters_json != requested_parameters_json:
            raise BacktestError("effective tester parameters mismatch")
        observed_window = (observed_inputs.window_from_utc, observed_inputs.window_to_utc)
        requested_window = (requested_window_from_utc, requested_window_to_utc)
        if observed_window != requested_window:
            raise BacktestError(
                f"effective tester window mismatch: expected {requested_window!r}, "
                f"got {observed_window!r}"
            )
        consumed = dataset_probe("consumed")
        post = dataset_probe("post")
        if post is None:
            raise BacktestError("post-run dataset attestation is unavailable")
        if hash_report(str(execution_ex5)) != reservation_identity.code_sha256:
            raise BacktestError("attested EX5 changed during tester execution")
        report_sha256 = hash_report(str(report))
        consumed_sha256, consumed_count = (
            _dataset_probe_identity(consumed) if consumed is not None else (None, -1)
        )
        post_sha256, post_count = _dataset_probe_identity(post)
        pre_sha256, pre_count = _dataset_probe_identity(pre)
        try:
            from rtb.tester.tickdata import (
                parse_evaluation_dataset_manifest,
                require_evaluation_window,
            )

            scoped_manifest = parse_evaluation_dataset_manifest(profile.dataset_snapshot_json)
            pinned_window = require_evaluation_window(
                scoped_manifest, requested_window_from_utc, requested_window_to_utc
            )
        except (TypeError, ValueError, TickDataError):
            pinned_window = None
        owned_fields: dict[str, str] = {}
        if owned_evidence_probe is not None:
            origin, artifacts, composite = owned_evidence_probe()
            from rtb.owned_process import (
                PostRunArtifactEvidence,
                SpawnOriginIdentity,
                owned_artifact_composite_sha256,
            )

            if (
                not isinstance(origin, SpawnOriginIdentity)
                or not isinstance(artifacts, PostRunArtifactEvidence)
                or owned_artifact_composite_sha256(origin, artifacts) != composite
            ):
                raise BacktestError("owned process evidence is absent or substituted")
            owned_fields = {
                "spawn_origin_json": origin.canonical_json(),
                "artifact_evidence_json": artifacts.canonical_json(),
                "owned_composite_sha256": composite,
            }
        post_run_evidence = PostRunEvidence(
            reservation_sha256=reservation_identity.canonical_sha256(),
            causal_authority_sha256=reservation_identity.causal_authority_sha256,
            effective_parameters_json=observed_inputs.parameters_json,
            terminal_id=effective.terminal_id,
            terminal_build=effective.terminal_build,
            dataset_sha256=(
                profile.dataset_sha256
                if pinned_window is not None
                else consumed_sha256 or ""
            ),
            model=effective.model,
            actual_period=observed_inputs.period,
            actual_window_from_utc=observed_inputs.window_from_utc,
            actual_window_to_utc=observed_inputs.window_to_utc,
            report_sha256=report_sha256,
            **owned_fields,
        )
        receipt = TesterExecutionReceipt.create(
            requested_profile=profile,
            effective=effective,
            dataset=DatasetAttestation(
                pinned_sha256=profile.dataset_sha256,
                pre_run_sha256=pre_run_sha256,
                consumed_sha256=consumed_sha256,
                post_run_sha256=post_sha256,
                window_from_utc=requested_window_from_utc if pinned_window is not None else "",
                window_to_utc=requested_window_to_utc if pinned_window is not None else "",
                pinned_window_sha256=(
                    pinned_window.tick_sha256 if pinned_window is not None else ""
                ),
                pinned_count=(pinned_window.count if pinned_window is not None else -1),
                pre_run_count=pre_count,
                consumed_count=consumed_count,
                post_run_count=post_count,
            ),
            report_sha256=report_sha256,
            recorded_at_utc=_utc_now(),
            reservation_identity=reservation_identity,
            post_run_evidence=post_run_evidence,
        )
        if decisive:
            receipt.require_decisive()
        try:
            execution_ex5.unlink(missing_ok=True)
        except OSError as exc:
            raise BacktestError(
                "attested EX5 cleanup failed "
                f"({type(exc).__name__}); private artifact remains: {execution_ex5.name}"
            ) from exc
        return AttestedBacktestResult(report, receipt)
    except TickAttestationError as exc:
        _bind_attestation_refusal(exc, report, reservation_identity, owned_evidence_probe)
        raise
    finally:
        with suppress(OSError):
            execution_ex5.unlink(missing_ok=True)


def execute_attested_diagnostic_backtest(
    approved: ApprovedTarget,
    ex5_path: str | Path,
    *,
    log_probe: Callable[[], bytes],
    reservation_identity: ReservationIdentity,
    frame_verifier: Callable[[tuple[str, ...]], TickStreamEvidence] | None = None,
    tester_runner: Callable[..., Path] | None = None,
    independent_observer: object | None = None,
    attestation_attempt_id: str | None = None,
    evaluation_mode: str = "tick",
    **kwargs: object,
) -> AttestedBacktestResult:
    """Capture and bind the exact log append produced by one tester runner call."""
    if "inputs" in kwargs:
        kwargs["inputs"] = _checked_pending_inputs(kwargs["inputs"])
    if "profile" in kwargs:
        _bind_profile_pending_authority(kwargs["profile"], kwargs)
    runner = tester_runner or run_backtest
    if independent_observer is not None and (
        not isinstance(attestation_attempt_id, str) or not attestation_attempt_id
    ):
        raise BacktestError("independent attestation requires an attempt identity")
    captured: list[tuple[bytes, bytes]] = []
    retained_divergence: ValidMarketDivergence | None = None

    def attributed_runner(*run_args: object, **run_kwargs: object) -> Path:
        before = (
            b""
            if independent_observer is not None
            and independent_observer.journal_mode == "replace"
            else log_probe()
        )
        if independent_observer is not None:
            independent_observer.begin(before)
        if attestation_attempt_id is not None:
            supplied = run_kwargs.get("inputs", {})
            if not isinstance(supplied, Mapping):
                raise BacktestError("diagnostic tester inputs are unavailable")
            runtime_inputs = dict(supplied)
            reserved = {
                "InpAttestationAttemptId", "InpAttestationReservationSha256",
                "InpAttestationWindowStartMsc", "InpAttestationWindowEndMsc",
            }
            if reserved & runtime_inputs.keys():
                raise BacktestError("caller attempted to substitute attestation inputs")
            runtime_inputs.update(
                {
                    "InpAttestationAttemptId": attestation_attempt_id,
                    "InpAttestationReservationSha256": reservation_identity.canonical_sha256(),
                    "InpAttestationWindowStartMsc": int(datetime.fromisoformat(
                        reservation_identity.requested_window_from_utc.replace(
                            "Z", "+00:00")).timestamp() * 1000),
                    "InpAttestationWindowEndMsc": int(datetime.fromisoformat(
                        reservation_identity.requested_window_to_utc.replace(
                            "Z", "+00:00")).timestamp() * 1000),
                }
            )
            run_kwargs["inputs"] = runtime_inputs
        report = runner(*run_args, **run_kwargs)
        deadline = time.monotonic() + 5.0
        while True:
            after = log_probe()
            if not after.startswith(before):
                break
            try:
                appended_lines = decode_owned_journal(after[len(before) :]).splitlines()
                appended_frames = extract_attestation_frames(appended_lines)
                if attestation_attempt_id is not None:
                    try:
                        reconstruct_owned_attestation(
                            after[len(before) :], attempt_id=attestation_attempt_id,
                            reservation_sha256=reservation_identity.canonical_sha256(),
                        )
                        owned = tuple(
                            frame for frame in appended_frames
                            if (canonical_attestation_frame(frame).payload.get("attempt_id"),
                                canonical_attestation_frame(frame).payload.get("reservation_sha256"))
                            == (attestation_attempt_id, reservation_identity.canonical_sha256())
                        )
                        start_count = sum(
                            canonical_attestation_frame(frame).payload.get("event") == "START"
                            for frame in owned
                        )
                        end_count = sum(
                            canonical_attestation_frame(frame).payload.get("event") == "END"
                            for frame in owned
                        )
                        if start_count == end_count == 1:
                            break
                    except ValueError:
                        pass
            except ValueError:
                break
            if time.monotonic() >= deadline:
                break
            time.sleep(0.05)
        captured.append((before, after))
        return report

    if independent_observer is not None:
        kwargs["effective_probe"] = independent_observer.effective_configuration

        def effective_inputs_probe() -> object:
            nonlocal retained_divergence
            try:
                return independent_observer.effective_inputs()
            except ValidMarketDivergence as exc:
                if evaluation_mode != "closed_bar":
                    raise
                # `effective_inputs()` verifies expected run inputs before reading
                # independent ticks. Retain only that validated divergence and use
                # expected canonical inputs to complete the receipt without rereading.
                retained_divergence = exc
                return EffectiveRunInputs(
                    period=reservation_identity.requested_period,
                    parameters_json=reservation_identity.requested_parameters_json,
                    window_from_utc=reservation_identity.requested_window_from_utc,
                    window_to_utc=reservation_identity.requested_window_to_utc,
                )

        kwargs["effective_inputs_probe"] = effective_inputs_probe
    result = execute_attested_backtest(
        approved,
        ex5_path,
        reservation_identity=reservation_identity,
        tester_runner=attributed_runner,
        decisive=False,
        **kwargs,
    )
    if len(captured) != 1:
        raise BacktestError("diagnostic runner attribution is not singular")
    before, after = captured[0]
    if not after.startswith(before):
        raise BacktestError("diagnostic log was rewritten during tester execution")
    diagnostic_log = after[len(before) :]
    try:
        lines = decode_owned_journal(diagnostic_log).splitlines()
    except ValueError as exc:
        raise BacktestError("diagnostic log encoding is invalid") from exc
    try:
        frames = extract_attestation_frames(lines)
    except TickAttestationError as exc:
        _bind_attestation_refusal(
            exc, result.report_path, reservation_identity, kwargs.get("owned_evidence_probe"),
        )
        raise
    if attestation_attempt_id is None:
        raise BacktestError("diagnostic attestation identity is unavailable")
    try:
        logical_frames = reconstruct_owned_attestation(
            diagnostic_log, attempt_id=attestation_attempt_id,
            reservation_sha256=reservation_identity.canonical_sha256(),
        )
    except TickAttestationError as exc:
        _bind_attestation_refusal(
            exc, result.report_path, reservation_identity, kwargs.get("owned_evidence_probe"),
        )
        raise
    raw_owned = tuple(
        frame for frame in frames
        if (canonical_attestation_frame(frame).payload.get("attempt_id"),
            canonical_attestation_frame(frame).payload.get("reservation_sha256"))
        == (attestation_attempt_id, reservation_identity.canonical_sha256())
    )
    raw_start_count = sum(
        canonical_attestation_frame(frame).payload.get("event") == "START" for frame in raw_owned
    )
    raw_end_count = sum(
        canonical_attestation_frame(frame).payload.get("event") == "END" for frame in raw_owned
    )
    if raw_start_count != 1 or raw_end_count != 1:
        raise BacktestError("attributed journal lacks one raw START and END")
    if evaluation_mode not in {"tick", "closed_bar"}:
        raise BacktestError("evaluation mode is invalid")
    market_divergence = None
    if independent_observer is not None:
        try:
            observed_frames = independent_observer.frames()
        except TickAttestationError as exc:
            _bind_attestation_refusal(
                exc, result.report_path, reservation_identity, kwargs.get("owned_evidence_probe"),
            )
            raise
        if any(frames.count(frame) != 1 for frame in observed_frames):
            raise BacktestError("observer frames differ from attributed same-spawn append")
        frames = observed_frames
        if retained_divergence is not None:
            market_divergence = retained_divergence.evidence
            evidence, observations = (
                retained_divergence.evidence.independent,
                retained_divergence.observations,
            )
        else:
            try:
                evidence, observations = independent_observer.verify()
            except TickAttestationError as exc:
                if not isinstance(exc, ValidMarketDivergence) or evaluation_mode != "closed_bar":
                    _bind_attestation_refusal(
                        exc, result.report_path, reservation_identity,
                        kwargs.get("owned_evidence_probe"),
                    )
                    raise
                market_divergence = exc.evidence
                evidence, observations = exc.evidence.independent, exc.observations
    else:
        if frame_verifier is None:
            raise BacktestError("diagnostic frame verifier is unavailable")
        try:
            evidence = frame_verifier(logical_frames)
        except TickAttestationError as exc:
            _bind_attestation_refusal(
                exc, result.report_path, reservation_identity, kwargs.get("owned_evidence_probe"),
            )
            raise
        observations = ()
    frame_bytes = b"\n".join(
        canonical_attestation_frame(frame).line.encode("utf-8") for frame in logical_frames
    )
    observed = result.receipt.post_run_evidence
    if observed is None:
        raise BacktestError("diagnostic receipt lacks post-run evidence")
    enriched = replace(
        observed,
        delivered_stream_count=evidence.count,
        delivered_stream_sha256=evidence.digest,
        frame_sha256=hashlib.sha256(frame_bytes).hexdigest(),
    )
    receipt = replace(
        result.receipt,
        schema_version=6 if enriched.owned_composite_sha256 else 5,
        post_run_evidence=enriched,
    )
    receipt.require_decisive()
    return AttestedBacktestResult(
        result.report_path, receipt, frames, diagnostic_log, observations, market_divergence
    )


def run_attested_backtest(
    approved: ApprovedTarget,
    ex5_path: str | Path,
    *,
    profile: TesterExecutionProfile,
    period: str,
    from_date: date,
    to_date: date,
    dataset_probe: Callable[[str], TickDatasetSnapshot | None],
    effective_probe: Callable[[], EffectiveTesterConfiguration] | None = None,
    effective_inputs_probe: Callable[[], EffectiveRunInputs] | None = None,
    attempt_repository: ProfessionalAttemptRepository | None = None,
    candidate_db_id: int | None = None,
    stage: str | None = None,
    ordinal: int | None = None,
    reservation_identity: ReservationIdentity | None = None,
    tester_runner: Callable[..., Path] | None = None,
    decisive: bool = True,
    **kwargs: object,
) -> AttestedBacktestResult:
    """Own one attempt lifecycle around the ledger-free execution primitive."""
    if "inputs" in kwargs:
        kwargs["inputs"] = _checked_pending_inputs(kwargs["inputs"])
    _bind_profile_pending_authority(profile, kwargs)
    if decisive:
        profile.require_decisive()
    pre = dataset_probe("pre")
    if pre is None:
        raise BacktestError("pre-run dataset attestation is unavailable")
    if tick_dataset_sha256(canonical_tick_dataset_json(pre)) != profile.dataset_sha256:
        raise BacktestError("pre-run dataset does not match the requested profile")
    if effective_probe is None or not callable(effective_probe):
        raise BacktestError("effective tester configuration attestation is unavailable")
    if effective_inputs_probe is None or not callable(effective_inputs_probe):
        raise BacktestError("effective tester input attestation is unavailable")
    if (
        attempt_repository is None
        or candidate_db_id is None
        or not stage
        or ordinal is None
        or reservation_identity is None
    ):
        raise BacktestError("professional attempt reservation is unavailable")
    if not attempt_repository.has_authority():
        raise BacktestError("professional PASS evidence authority is unavailable")
    _prepare_attested_request(
        ex5_path,
        profile=profile,
        period=period,
        from_date=from_date,
        to_date=to_date,
        pre=pre,
        effective_probe=effective_probe,
        effective_inputs_probe=effective_inputs_probe,
        reservation_identity=reservation_identity,
        decisive=decisive,
        inputs=kwargs.get("inputs", {}),
    )
    attempt = attempt_repository.reserve_durable(
        candidate_id=candidate_db_id,
        stage=stage,
        ordinal=ordinal,
        identity=reservation_identity,
        dispatched_at_utc=_utc_now(),
    )
    if attempt.identity_json != reservation_identity.canonical_json():
        raise BacktestError("professional attempt is not an exact dispatched reservation")
    claim = secrets.token_hex(32)
    try:
        job_id, owner_name = claim_attribution_from_environment()
        attempt_repository.claim_execution_durable(
            attempt.attempt_id,
            claim_token=claim,
            claimed_at_utc=_utc_now(),
            operator_job_id=job_id,
            owner_name=owner_name,
        )
    except ValueError as exc:
        raise BacktestError("professional execution claim is already owned") from exc
    try:
        result = execute_attested_backtest(
            approved,
            ex5_path,
            profile=profile,
            period=period,
            from_date=from_date,
            to_date=to_date,
            dataset_probe=dataset_probe,
            reservation_identity=reservation_identity,
            effective_probe=effective_probe,
            effective_inputs_probe=effective_inputs_probe,
            tester_runner=tester_runner,
            decisive=decisive,
            _pre_run_snapshot=pre,
            **kwargs,
        )
        attempt_repository.commit(
            attempt.attempt_id,
            outcome_json=json.dumps({"status": "completed"}, sort_keys=True, separators=(",", ":")),
            verdict="PASS" if decisive else "INCONCLUSIVE",
            receipt=result.receipt if decisive else None,
            committed_at_utc=_utc_now(),
            execution_claim_token=claim,
        )
        return result
    except Exception as exc:
        outcome = json.dumps(
            {
                "error": {"message": str(exc), "type": type(exc).__name__},
                "status": "execution_failed",
            },
            sort_keys=True,
            separators=(",", ":"),
        )
        try:
            attempt_repository.commit(
                attempt.attempt_id,
                outcome_json=outcome,
                verdict="INCONCLUSIVE",
                receipt=None,
                committed_at_utc=_utc_now(),
                execution_claim_token=claim,
            )
        except Exception as commit_exc:
            exc.add_note(f"attempt failure could not be committed: {commit_exc}")
        raise


def _size_or_none(path: Path) -> int | None:
    """`path`'s size in bytes, or `None` if it cannot be stat'd at all.

    Deliberately collapses "absent" and "cannot look" into the same
    `None`: both mean "no usable report yet", and `_await_report()`'s
    only response to either is to keep waiting until its bound. This is
    NOT the `stdlib`-predicate hazard of turning an `OSError` into a
    confident "nothing is there" -- the bound still expires and the
    caller still fails closed with the same `BacktestError`."""
    try:
        return path.stat().st_size
    except OSError:
        return None


def _await_report(produced_report: Path, *, bound_seconds: float) -> bool:
    """Bounded poll-wait for `produced_report` to appear and settle.

    Returns `True` once a report is on disk, `False` once
    `bound_seconds` of wall-clock has elapsed without one — the caller
    MUST treat `False` as a failure, exactly as the one-shot
    `.exists()` check this replaces did.

    The two paths below check DIFFERENT things, deliberately: the fast
    path accepts mere existence (including, as before this change, a
    zero-byte file), because it must not be stricter than the one-shot
    check it replaces — tightening it would newly fail runs that used to
    pass, which is not this change's business. The slow path is
    stricter, because only there is an unknown writer still active.

    A `bound_seconds` at or below one `REPORT_WAIT_POLL_SECONDS` cannot
    recover anything: two consecutive samples are needed to settle, and
    there is only time for one. A non-finite bound is refused rather
    than honoured — `inf` would make the loop unbounded, which is the
    one thing a bounded wait must never be.

    FAST PATH, and why it is correct: `process.launch()` has already
    waited for the spawned terminal to exit, so a report present on the
    first look was fully written and its handles closed BEFORE that
    exit. Nothing can still be appending to it, so it is returned
    immediately with no sampling and no sleep. This is the
    overwhelmingly common case and it costs nothing — the wait below is
    only ever paid when something anomalous already happened.

    SLOW PATH: reaching it means the process we waited on exited
    without leaving a report, i.e. the completion event and the success
    criterion came apart (see `DEFAULT_REPORT_WAIT_SECONDS`). Here a
    file that appears IS potentially still being written, by a
    different process we never spawned and must never touch, so
    appearance alone is not enough: two consecutive samples must agree
    on the same non-zero size before the report is handed to
    `shutil.copyfile` and then to the parser. Without that, a truncated
    `.htm` reaches `parse_report`.

    Bounded in genuine WALL-CLOCK time and calls `time.monotonic`/
    `time.sleep` through live module-attribute lookup each iteration
    (not captured defaults), so tests can monkeypatch
    `backtest.time.sleep`/`backtest.time.monotonic` to prove the bound
    terminates without burning real time — the same convention
    `process._wait_for_own_pid_to_free()` established."""
    if produced_report.exists():
        return True
    # `isfinite` is the load-bearing clause and it is FIRST: it catches
    # both `inf` (which would make the loop below unbounded, the one
    # thing a bounded wait must never be) and NaN, short-circuiting
    # before the comparison ever sees them. The `not (x > 0)` phrasing
    # that follows therefore only ever handles ordinary non-positive
    # values; it is written that way rather than `x <= 0` so that it
    # would ALSO refuse NaN if the `isfinite` clause were removed, but
    # on today's code path it never sees one. Same fail-closed
    # discipline `RetryPolicy.__post_init__` applies to its own numeric
    # input.
    if not math.isfinite(bound_seconds) or not bound_seconds > 0:
        return False

    start = time.monotonic()
    last_size: int | None = None
    while time.monotonic() - start < bound_seconds:
        time.sleep(REPORT_WAIT_POLL_SECONDS)
        size = _size_or_none(produced_report)
        if size is not None and size > 0 and size == last_size:
            return True
        last_size = size
    return False


def _relativize_expert(ex5_path: str | Path, terminal_dir: Path) -> str:
    """Relativize `ex5_path` against `terminal_dir/MQL5/Experts`.

    MT5 prepends `Experts\\` to `Expert=` itself — an ABSOLUTE (or
    differently-rooted) value double-prefixes and the EA is never
    found (confirmed real-terminal bug, incident Engram
    `rtb-mt5/terminal-isolation-process-kill`). Fails closed with
    `BacktestError` (never a raw `ValueError`) if `ex5_path` is not
    under that directory."""
    experts_dir = (terminal_dir / _EXPERTS_SUBDIR).resolve()
    resolved_ex5 = Path(ex5_path).resolve()
    try:
        return str(resolved_ex5.relative_to(experts_dir))
    except ValueError as exc:
        raise BacktestError(
            f"expert {ex5_path!r} is not under the terminal's MQL5\\Experts "
            f"directory ({experts_dir}); Expert= must be relative to "
            "MQL5\\Experts — MT5 prepends 'Experts\\' itself, so an "
            "absolute or differently-rooted path is never found by the "
            "terminal."
        ) from exc


def run_backtest(
    approved: ApprovedTarget,
    ex5_path: str | Path,
    *,
    symbol: str,
    period: str,
    from_date: date,
    to_date: date,
    inputs: Mapping[str, object] | None = None,
    deposit: float = 10000.0,
    currency: str = "USD",
    leverage: int = 100,
    model: int = 1,  # MT5 tester Model: 1 == "1-minute OHLC" (see config_gen._VALID_MODELS)
    symbol_suffix: str = "",
    runner: process.ProcessRunner | None = None,
    research_prefix: str = DEFAULT_RESEARCH_PREFIX,
    jobs_root: str | Path = process.DEFAULT_JOBS_ROOT,
    cwd: str | Path | None = None,
    timeout: float = 300,
    portable: bool = True,
    report_wait_seconds: float = DEFAULT_REPORT_WAIT_SECONDS,
    pending_registry_authority: PendingRegistryAuthority | None = None,
    require_limit_completion: bool = False,
    expected_limit_ex5_sha256: str | None = None,
    before_limit_launch: Callable[[], None] | None = None,
) -> Path:
    """Run ONE backtest for `ex5_path` on `symbol`/`period` between
    `from_date` and `to_date`, routed through the guard + the single
    process-control choke point (`process.launch()`).

    `approved` MUST be a `guard.ApprovedTarget` for the RESEARCH
    terminal the backtest runs on — a raw string/path (or any other
    type) is rejected with `TypeError` before anything is touched, the
    same defense-in-depth pattern as `process.launch()` and
    `compile.compile_ea()`.

    Returns the path to the produced report (`<job_dir>/report.htm`)
    on success. Raises `BacktestError` when: `ex5_path` cannot be
    relativized against the terminal's own `MQL5\\Experts` directory
    (fails BEFORE any process is spawned); the run times out; the run
    exits non-zero; or the run completes and no report file appears at
    `<terminal_dir>/<name>.htm` within `report_wait_seconds` — never a
    silent/partial success. An explicitly LIMIT-bearing dispatch sets
    `require_limit_completion=True`: a profile-derived pending journal is
    required before launch and its matching completion seal before copying
    the report. A caller with a verified build may supply its EX5 digest;
    the host checks it before job creation and uses the matched digest when
    deriving the dispatch namespace. A program-owned LIMIT launch guard, if set,
    runs after that preparation and immediately before the native launch seam.
    Only LIMIT calls inject program-owned mode into
    the tester inputs and namespace. Ordinary dispatches stay unchanged.

    `report_wait_seconds` (change `backtest-restart-safe-report`) is how
    long to keep waiting for that report AFTER the spawned process has
    exited. It exists because process exit and report production are
    not the same event when MT5 hands off to a LiveUpdate — see
    `DEFAULT_REPORT_WAIT_SECONDS`. It only ever DELAYS a failure; it can
    never turn one into a success that would not otherwise have
    happened, and a report already present when the process exits is
    returned immediately without waiting at all. Pass `0` to restore the
    original one-shot check (what the tests that pin the no-report
    failure do, so they stay fast).

    Raises `GuardRefusal`, and the RULE rather than a count is what a
    caller should hold on to: every research-PREFIX guard on this path
    raises it unwrapped, and none of them is remapped into
    `BacktestError` (the qualifier is narrow on purpose --
    `_relativize_expert()`'s own containment check, that `ex5_path` sits
    under the terminal's `MQL5\\Experts`, is a different boundary and
    fails closed as a `BacktestError`, as stated further up; note also
    that `process.launch()`'s own
    spawn-time re-check raises `GuardRefusal`, which is NOT a
    `ProcessLaunchError` and so passes straight through the handlers
    below). The guards, in the order they are reached: `approved` was
    never authorized for research mode at all (delegated to
    `guard.approve()`/`ApprovedTarget.__init__`, and therefore raised
    before `run_backtest()` is ever entered); the `research_prefix`
    argument denotes a different boundary than the one `approved` was
    approved against (change `tester-single-research-boundary`, raised
    HERE, before any write or spawn); the per-run `.set` destination
    resolves outside that boundary (`assert_write_destination_approved`,
    immediately before every run's `.set` write); and
    the spawn-time realpath re-check inside `launch()`.

    See this module's docstring, "Real-terminal compatibility fixes",
    for the `Expert=` relativization, report-location resolution, and
    absolute-path details.
    """
    effective_inputs = _checked_pending_inputs(inputs) or {}
    if not isinstance(approved, ApprovedTarget):
        raise TypeError(
            "run_backtest() requires a guard.ApprovedTarget, got "
            f"{type(approved).__name__!r}; obtain one via guard.approve() "
            "first."
        )

    # ONE boundary per token (change `tester-single-research-boundary`),
    # resolved BEFORE the `.set` write below and before `launch()`: this
    # function used to check the write destination against the TOKEN's
    # prefix while handing `launch()` the caller's PARAMETER, so the two
    # halves of the same confinement could be told different things. From
    # here on `research_prefix` IS the token's own, and a caller argument
    # naming a different boundary has already been refused.
    research_prefix = resolve_research_prefix(approved, research_prefix)

    if type(require_limit_completion) is not bool:
        raise PendingRegistryRefusal("LIMIT completion flag must be boolean")
    if require_limit_completion and pending_registry_authority is None:
        raise PendingRegistryRefusal("LIMIT completion requires captured pending custody")
    if before_limit_launch is not None and (
        not require_limit_completion or expected_limit_ex5_sha256 is None
        or not callable(before_limit_launch)
    ):
        raise PendingRegistryRefusal("LIMIT launch guard requires a verified build pin")
    if pending_registry_authority is not None:
        if not isinstance(pending_registry_authority, PendingRegistryAuthority):
            raise PendingRegistryRefusal("pending authority must be profile-derived")
        pending_registry_authority.recheck()
    if expected_limit_ex5_sha256 is not None:
        if (
            not require_limit_completion
            or type(expected_limit_ex5_sha256) is not str
            or len(expected_limit_ex5_sha256) != 64
            or any(c not in "0123456789abcdef" for c in expected_limit_ex5_sha256)
        ):
            raise PendingRegistryRefusal("LIMIT binary pin requires an armed job and a SHA-256")
        _relativize_expert(ex5_path, Path(os.path.realpath(approved.path)).parent)
        _pending_expert_hash(ex5_path, expected_limit_ex5_sha256)

    job_dir = (Path(cwd) if cwd is not None else Path(jobs_root) / str(uuid.uuid4())).absolute()
    job_dir.mkdir(parents=True, exist_ok=True)

    # Same computation `process.launch()` performs internally at spawn
    # time — both this module and `process.py` independently agree on
    # where the terminal actually lives, never trusting a cached/stale
    # value (mirrors the FORWARD CONSTRAINT pattern from
    # `rtb-mt5/phase2-guard-hardening`).
    terminal_dir = Path(os.path.realpath(approved.path)).parent

    expert_relative = _relativize_expert(ex5_path, terminal_dir)

    # Report-location resolution below is BRANCHED on `portable`
    # (phase-4c review backlog, CONFIRMED-SEVERE fix): this module only
    # knows how to find the produced report for a portable-install
    # terminal (`portable=True`, the default) — a bare `Report=<name>`
    # value is only guaranteed to land under `terminal_dir` in that
    # mode (see this module's docstring, "Real-terminal compatibility
    # fixes"). A non-portable terminal instead writes it relative to
    # the SHARED per-user MT5 data directory
    # (`%APPDATA%\MetaQuotes\Terminal\<hash>\`), whose location this
    # module does not resolve. Fail closed BEFORE the terminal is ever
    # launched, with a message that explains WHY report resolution is
    # unsupported here — never a confusing generic "report not found"
    # that would otherwise result from checking the wrong directory and
    # silently reporting a false failure.
    if not portable:
        raise BacktestError(
            f"run_backtest() for {ex5_path!r} on {symbol!r} was called "
            "with portable=False: this function only resolves the "
            "produced report under the terminal's own directory for a "
            "portable-install terminal (portable=True, the default) — a "
            "non-portable terminal writes Report=<bare name> relative to "
            "the shared per-user MT5 data directory instead, whose "
            "location this module does not resolve. Report retrieval "
            "for a non-portable terminal is not supported by "
            "run_backtest(); pass portable=True (the default), or "
            "resolve/copy the report yourself for a non-portable run."
        )

    # A bare, unique name — no path, no extension. A portable-install
    # terminal writes `<name>.htm` relative to ITS OWN data directory
    # (== `terminal_dir` for a portable install), never honoring an
    # absolute `Report=` value.
    report_name = f"report_{uuid.uuid4().hex[:8]}"

    ini_path = job_dir / _INI_FILENAME

    # Keep ordinary caller inputs untouched. Every run needs the kernel's
    # namespace through the same existing ExpertParameters channel.
    if pending_registry_authority is not None:
        effective_inputs.update({
            "InpRTBPendingCommonRoot": str(pending_registry_authority.root),
            "InpRTBPendingProfileSha256": pending_registry_authority.profile_sha256,
        })
    if require_limit_completion:
        effective_inputs[_LIMIT_COMPLETION_INPUT] = True
    profile_set_path: Path | None = None
    verify_limit_completion = None
    expert_parameters: str | None = None
    set_basename = f"rtb_{uuid.uuid4().hex[:8]}"
    profiles_tester_dir = terminal_dir / _PROFILES_TESTER_SUBDIR
    profile_set_path = profiles_tester_dir / f"{set_basename}.set"
    expert_parameters = f"{set_basename}.set"

    try:
        try:
            config = BacktestConfig(
                expert=expert_relative,
                symbol=symbol,
                symbol_suffix=symbol_suffix,
                period=period,
                from_date=from_date,
                to_date=to_date,
                report=report_name,
                deposit=deposit,
                currency=currency,
                leverage=leverage,
                model=model,
                expert_parameters=expert_parameters,
            )
            try:
                write_tester_ini(config, ini_path)
            except OSError as exc:
                # P1 (fix `phase-2-tester-hardening`): `write_tester_ini()`
                # can itself raise a plain `OSError` (permission denied,
                # disk full, an AV/indexer lock on Windows) independently
                # of the `.set` write below — this is its OWN try/except
                # so the resulting `BacktestError` message always names
                # the file that actually failed to write (`ini_path`),
                # never misattributing an `.ini` failure to the `.set`
                # path (which is `None` on a no-inputs run).
                raise BacktestError(
                    f"backtest .ini file for {ex5_path!r} on {symbol!r} "
                    f"could not be written at {ini_path!r}: {exc}"
                ) from exc
            if profile_set_path is not None:
                # Change `tester-write-containment`: the DESTINATION is
                # checked, resolved, immediately before it is created --
                # not the terminal root, which a junction one level down
                # (`MQL5/`, `Profiles/`) leaves genuinely in-prefix while
                # redirecting this very path. `launch()`'s spawn-time
                # check passes for that same reason, so a refusal there
                # would arrive after this write.
                # The FILE, not just its parent. `realpath` resolves the
                # existing chain and appends the leaf, so for a
                # not-yet-created file the two are equivalent -- but a
                # PRE-EXISTING symlink at this exact name would redirect
                # the write while the parent still resolves in-prefix.
                # Unexploitable today (the basename is a fresh uuid), and
                # checking the file closes it for free.
                assert_write_destination_approved(profile_set_path, approved)
                profile_set_path.parent.mkdir(parents=True, exist_ok=True)
                write_ea_set_file(effective_inputs, profile_set_path)
                namespace = _inject_pending_namespace(
                    profile_set_path, config=config, job_dir=job_dir, ex5_path=ex5_path,
                    expected_ex5_sha256=expected_limit_ex5_sha256,
                )
                if pending_registry_authority is not None:
                    if require_limit_completion:
                        verify_limit_completion = (
                            pending_registry_authority.arm_limit_completion(namespace, job_dir)
                        )
                    else:
                        pending_registry_authority.provision(namespace, job_dir)
        except (ConfigError, ValueError) as exc:
            # F5: `BacktestConfig(...)`/`write_tester_ini()`/
            # `write_ea_set_file()` can raise `ConfigError` (CRLF/injection,
            # or an invalid deposit/leverage/model/date field) or a bare
            # `ValueError` (`_assert_tester_only_keys()`'s allowlist check) —
            # previously untyped and able to escape past a caller that only
            # catches `BacktestError`. Re-raised here as this module's own
            # typed failure, same discipline as the `ProcessLaunchError`
            # mapping below. Deliberately narrower than a bare `except
            # Exception` — a `TypeError` (e.g. the `approved` contract check
            # above) must still propagate unwrapped.
            raise BacktestError(
                f"backtest config for {ex5_path!r} on {symbol!r} could not be built: {exc}"
            ) from exc
        except OSError as exc:
            # R2-F1: `profile_set_path.parent.mkdir()`/
            # `write_ea_set_file()` can also raise a plain `OSError`
            # (permission denied, disk full, an AV/indexer lock on
            # Windows) — previously untyped and able to escape past a
            # caller that only catches `BacktestError`, breaking the very
            # contract F5 (above) tightened for every other IO operation
            # in this function. Re-raised here as this module's own typed
            # failure; this whole block now lives inside the SAME outer
            # `try`/`finally` as the launch/report stage below, so its
            # `finally` best-effort cleanup also covers a partially
            # written `.set` file left behind by this failure. P1 (fix
            # `phase-2-tester-hardening`): `write_tester_ini()`'s own
            # `OSError` is now caught and mapped separately above, so this
            # handler only ever fires for the `.set` write below it and
            # `profile_set_path` is always accurate here.
            raise BacktestError(
                f"backtest .set file for {ex5_path!r} on {symbol!r} could "
                f"not be written at {profile_set_path!r}: {exc}"
            ) from exc

        try:
            # Unlike PR3's MetaEditor (whose exit code is a compiled-file
            # COUNT), the research terminal's exit code in tester mode IS
            # a meaningful success/failure signal (donor convention) — the
            # default `check_exit_code=True` is correct here, so a
            # non-zero exit already raises `ProcessLaunchError` below.
            if before_limit_launch is not None:
                before_limit_launch()
            process.launch(
                approved,
                runner=runner,
                args=[f"/config:{ini_path}"],
                cwd=job_dir,
                timeout=timeout,
                research_prefix=research_prefix,
                jobs_root=jobs_root,
                portable=portable,
            )
        except OwnedJournalSealError as exc:
            raise BacktestJournalSealError(
                f"backtest run for {ex5_path!r} on {symbol!r} failed: {exc}"
            ) from exc
        except ProcessRanError as exc:
            # ORDER IS LOAD-BEARING: this narrower case must be caught
            # BEFORE the `ProcessLaunchError` branch below, and it maps to
            # the BASE `BacktestError`, never to `BacktestLaunchError`.
            # A test in each of the two files where the order matters
            # fails if the clauses are swapped.
            #
            # `ProcessRanError` means the process SPAWNED and RAN. Both of
            # its leaves can be the CANDIDATE's fault, so neither may be
            # reported as infrastructure:
            #   - a non-zero exit: this module deliberately leaves
            #     `check_exit_code=True` precisely because the tester's
            #     exit code carries signal, and an EA that crashes the
            #     tester produces one;
            #   - a timeout: `timeout` bounds the WHOLE tester run, so an
            #     EA with a non-terminating loop exhausts it.
            # Calling either an environment fault would tell an operator
            # to retry infrastructure when the candidate is what broke.
            #
            # This is also where the compile side's precedent stops
            # applying. `compile_ea()` launches with
            # `check_exit_code=False`, so it never faces the exit-code
            # question at all, and its own timeout genuinely IS
            # environment-only because it bounds a COMPILE, not the
            # execution of candidate logic.
            raise BacktestError(
                f"backtest run for {ex5_path!r} on {symbol!r} failed: {exc}"
            ) from exc
        except ProcessLaunchError as exc:
            # Everything still reaching here means the process NEVER
            # STARTED -- a spawn failure, a foreign terminal already
            # holding the target, an unverifiable process list. Nothing
            # of the candidate has executed, so these are unambiguously
            # environment faults and they earn the narrower type. That
            # is also exactly what the name says: a LAUNCH error is a
            # failure to launch.
            #
            # It is a SUBCLASS of `BacktestError`, so every existing
            # caller -- including `orchestrator/models.py`'s RETRYABLE
            # tuple -- keeps its current behaviour unchanged.
            #
            # The no-report case below deliberately stays on the base
            # class too; see `BacktestLaunchError`'s own docstring for why
            # that is honest rather than incomplete.
            raise BacktestLaunchError(
                f"backtest run for {ex5_path!r} on {symbol!r} failed: {exc}"
            ) from exc

        produced_report = terminal_dir / f"{report_name}.htm"
        if not _await_report(produced_report, bound_seconds=report_wait_seconds):
            raise BacktestError(
                f"backtest run for {ex5_path!r} on {symbol!r} completed but "
                f"produced no report at {produced_report!r} within "
                f"{report_wait_seconds}s of the process exiting (resolved against "
                "the terminal's own data directory — a portable-install "
                "terminal writes a bare Report= name there, never to an "
                "absolute path or the job's working directory); the exit "
                "code alone is never trusted — this is reported as a "
                "failure, not a silent success."
            )

        if require_limit_completion:
            if verify_limit_completion is None:
                raise PendingRegistryRefusal("LIMIT completion proof was not armed at dispatch")
            verify_limit_completion()
        report_path = job_dir / _REPORT_FILENAME
        try:
            shutil.copyfile(produced_report, report_path)
        except OSError as exc:
            raise BacktestError(
                f"backtest run for {ex5_path!r} on {symbol!r} produced a "
                f"report at {produced_report!r} but it could not be copied "
                f"to {report_path!r}: {exc}"
            ) from exc

        # Sibling chart artifacts (e.g. `<name>-hst.png`, `<name>-mfemae.png`)
        # MT5 writes alongside the report in the same data directory —
        # copied out for the caller's convenience, never parsed as metrics.
        copied_artifacts: list[Path] = []
        for artifact in terminal_dir.glob(f"{report_name}*.png"):
            destination = job_dir / artifact.name
            try:
                shutil.copyfile(artifact, destination)
            except OSError as exc:
                raise BacktestError(
                    f"backtest run for {ex5_path!r} on {symbol!r} produced "
                    f"chart artifact {artifact!r} but it could not be "
                    f"copied to {destination!r}: {exc}"
                ) from exc
            copied_artifacts.append(artifact)
    finally:
        # F1 cleanup: the `Profiles\Tester` `.set` file is per-run
        # scratch state, never meant to accumulate in the terminal's own
        # directory — best-effort ONLY (same discipline as the report/
        # PNG originals cleanup below): a transient failure to remove it
        # (e.g. a Windows AV/indexer lock) must never mask/override
        # whatever this function is already raising or about to return.
        if profile_set_path is not None:
            try:
                profile_set_path.unlink(missing_ok=True)
            except OSError:
                pass

    # Delete the originals out of the terminal's own install/data
    # directory now that they are safely copied into the job dir
    # (phase-4c review backlog, WARNING fix) — BEST-EFFORT ONLY
    # (phase-4c softening-pass fix): the copy above has already
    # succeeded, so this is pure post-success housekeeping, not a new
    # correctness requirement. A transient failure to remove an
    # ORIGINAL (e.g. a Windows AV/indexer file lock) must NEVER turn an
    # otherwise-successful backtest into a reported `BacktestError` —
    # the caller already has a valid, complete `report_path`. Every
    # original (the report AND every copied PNG) is still ATTEMPTED —
    # a per-file `OSError` is swallowed and does not stop the rest of
    # the cleanup — but no cleanup failure is ever raised.
    for original in (produced_report, *copied_artifacts):
        try:
            original.unlink()
        except OSError:
            pass

    return report_path
