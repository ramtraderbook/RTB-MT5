from __future__ import annotations

import base64
import hashlib
import importlib
import json
import sqlite3
import sys
import threading
import time
import uuid
from collections.abc import Callable, Mapping
from datetime import UTC, datetime, timedelta
from decimal import Decimal, InvalidOperation

from rtb.broker_clock import BrokerClock
from rtb.owned_process import OwnedProcessLauncher
from rtb.process_inventory import (
    ProcessInfo,
    list_terminal_processes,
    process_fingerprint,
    same_executable,
)
from rtb.registry import Mode, TerminalConfig
from rtb.storage.campaigns import CampaignExecutionProfileInput, ExecutionProfileRepository
from rtb.storage.db import transaction
from rtb.storage.profile_authority import (
    CONVERSION_ROUTE_FIELD,
    NATIVE_COST_FACT_FIELDS,
    validate_native_cost_fact,
)
from rtb.tester.errors import ProcessLaunchError
from rtb.tester.process import (
    _sanitized_child_environment,
    request_main_window_close,
    require_owned_terminal_lease,
)
from rtb.tester.profile import TesterExecutionProfile
from rtb.tester.provider_diagnostics import (
    MarketDataAcquisitionError,
    MarketDataRetryPolicy,
    acquire_market_data_chunk,
)
from rtb.tester.provider_diagnostics import (
    sanitized_mt5_last_error as _sanitized_mt5_last_error,
)
from rtb.tester.provider_diagnostics import (
    sanitized_provider_text as _sanitized_provider_text,
)

_DECLARED_COMMON = frozenset(("symbol base_symbol model deposit tester_agent commission_per_lot "
                              "slippage_points sessions dataset_snapshot_json "
                              "dataset_sha256").split())
_DECLARED = _DECLARED_COMMON | {"timezone"}
_DECLARED_V2 = _DECLARED_COMMON | {"broker_clock"}
_OBSERVED = frozenset(("currency leverage terminal_build broker data_server account_mode symbol "
                       "symbol_suffix symbol_digits point contract_size volume_min volume_max "
                       "volume_step stops_level_points freeze_level_points spread_points swap_long "
                       "swap_short").split())


TickCopyRetryPolicy = MarketDataRetryPolicy
_DEFAULT_TICK_COPY_RETRY_POLICY = MarketDataRetryPolicy()


def copy_ticks_range_with_retry(
    copy_ticks_range: Callable[[str, datetime, datetime, int], object],
    last_error: Callable[[], object],
    symbol: str,
    start_utc: datetime,
    end_utc: datetime,
    selection_flags: int,
    *,
    policy: TickCopyRetryPolicy = _DEFAULT_TICK_COPY_RETRY_POLICY,
    sleep: Callable[[float], None] = time.sleep,
    symbol_select: Callable[[str, bool], object] = lambda _symbol, _selected: True,
) -> object:
    """Read one exact chunk through the shared owned-market-data policy."""
    if not isinstance(symbol, str) or not symbol or symbol != symbol.strip():
        raise ValueError("tick copy symbol must be non-empty canonical text")
    if (
        not isinstance(start_utc, datetime)
        or not isinstance(end_utc, datetime)
        or start_utc.tzinfo is None
        or end_utc.tzinfo is None
        or start_utc >= end_utc
    ):
        raise ValueError("tick copy bounds must be ordered aware instants")
    if type(selection_flags) is not int or selection_flags not in {-1, 1, 2}:
        raise ValueError("tick copy flags must be an official COPY_TICKS value")
    if not isinstance(policy, MarketDataRetryPolicy):
        raise ValueError("tick copy retry policy is invalid")
    try:
        return acquire_market_data_chunk(
            symbol_select=symbol_select,
            fetch=lambda: copy_ticks_range(symbol, start_utc, end_utc, selection_flags),
            last_error=last_error,
            symbol=symbol,
            start_utc=start_utc,
            end_utc=end_utc,
            selection_name="flags",
            selection_value=selection_flags,
            policy=policy,
            sleep=sleep,
        )
    except MarketDataAcquisitionError as exc:
        raise CaptureBlocked(str(exc)) from exc


def _canonical_v2_identity(
    values: Mapping[str, object],
    provenance: Mapping[str, tuple[str, str, str]],
    captured_at: str,
) -> str:
    payload = {
        field: {
            "value": value, "source_kind": provenance[field][0],
            "source_identity": provenance[field][1], "captured_at": captured_at,
            "verification": provenance[field][2],
        }
        for field, value in values.items()
    }
    return json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False,
                      allow_nan=False)


class CaptureBlocked(RuntimeError):
    def __init__(self, message: str, *, state: str = "blocked") -> None:
        super().__init__(message)
        self.state = state
def _utc_now() -> str:
    return datetime.now(UTC).isoformat().replace("+00:00", "Z")


def capture_budget_microseconds(value: object) -> int:
    """Return one exact finite positive capture budget, bounded to seven days."""
    if isinstance(value, bool):
        raise ValueError("capture wall-clock seconds must be finite and in (0, 604800]")
    try:
        seconds = Decimal(str(value))
        micros = seconds * 1_000_000
    except (InvalidOperation, ValueError) as exc:
        raise ValueError("capture wall-clock seconds must be finite and in (0, 604800]") from exc
    if not seconds.is_finite() or not 0 < seconds <= 604_800 or micros != micros.to_integral():
        raise ValueError(
            "capture wall-clock seconds must be finite microsecond precision in (0, 604800]"
        )
    return int(micros)


def profile_capture_status(
    conn: sqlite3.Connection, operation_id: str, *, now: datetime | None = None
) -> dict[str, object]:
    """Read sanitized durable deadline and bounded progress metadata."""
    row = conn.execute(
        "SELECT o.state,o.created_at_utc,o.finished_at_utc,o.error,a.budget_microseconds,"
        "a.deadline_at_utc,(SELECT COUNT(*) FROM terminal_profile_capture_progress p "
        "WHERE p.operation_id=o.id) FROM terminal_profile_operations o LEFT JOIN "
        "terminal_profile_capture_authorities a ON a.operation_id=o.id WHERE o.id=?",
        (operation_id,),
    ).fetchone()
    if row is None:
        raise KeyError(operation_id)
    state, started, finished, error, budget_us, deadline, progress_count = row
    current = (now or datetime.now(UTC)).astimezone(UTC)
    if finished is not None:
        current = min(
            current, datetime.fromisoformat(str(finished).replace("Z", "+00:00"))
        )
    started_at = datetime.fromisoformat(str(started).replace("Z", "+00:00"))
    return {
        "operation_id": operation_id, "state": state,
        "budget_seconds": None if budget_us is None else budget_us / 1_000_000,
        "started_at_utc": started, "deadline_at_utc": deadline,
        "elapsed_seconds": max(0.0, (current - started_at).total_seconds()),
        "progress_records": progress_count, "finished_at_utc": finished, "error": error,
    }


_MANIFEST_DIAGNOSTIC_PHASES = frozenset(("initialize", "identity", "coverage"))
_MANIFEST_DIAGNOSTIC_MAX_COUNT = (1 << 63) - 1


def _valid_manifest_diagnostic(item: object) -> dict[str, object] | None:
    if (
        not isinstance(item, dict)
        or set(item) != {"kind", "phase", "observed_count"}
        or item.get("kind") != "diagnostic"
        or item.get("phase") not in _MANIFEST_DIAGNOSTIC_PHASES
        or type(item.get("observed_count")) is not int
        or not 0 <= item["observed_count"] <= _MANIFEST_DIAGNOSTIC_MAX_COUNT
    ):
        return None
    return item


def _last_manifest_worker_diagnostic(output: str) -> dict[str, object] | None:
    last: dict[str, object] | None = None
    for line in output.splitlines():
        try:
            item = json.loads(line)
        except json.JSONDecodeError:
            continue
        valid = _valid_manifest_diagnostic(item)
        if valid is not None:
            last = valid
    return last


def _timeout_diagnostic(
    conn: sqlite3.Connection, operation_id: str, *, worker_output: str = ""
) -> str:
    status = profile_capture_status(conn, operation_id)
    latest_progress = conn.execute(
        "SELECT ordinal,window_start_utc,window_end_utc,chunk_index,observed_count,recorded_at_utc "
        "FROM terminal_profile_capture_progress WHERE operation_id=? "
        "ORDER BY ordinal DESC LIMIT 1",
        (operation_id,),
    ).fetchone()
    progress_diagnostic = (
        ""
        if latest_progress is None
        else (
            ", latest_progress=("
            f"ordinal={latest_progress[0]}, window_start_utc={latest_progress[1]}, "
            f"window_end_utc={latest_progress[2]}, chunk_index={latest_progress[3]}, "
            f"observed_count={latest_progress[4]}, recorded_at_utc={latest_progress[5]})"
        )
    )
    last = _last_manifest_worker_diagnostic(worker_output)
    diagnostic = (
        ""
        if last is None
        else f", phase={last['phase']}, phase_observed_count={last['observed_count']}"
    )
    return (
        "owned profile probe timed out "
        f"(budget_seconds={status['budget_seconds']}, started_at_utc={status['started_at_utc']}, "
        f"deadline_at_utc={status['deadline_at_utc']}, "
        f"elapsed_seconds={status['elapsed_seconds']:.3f}, "
        f"progress_records={status['progress_records']}{progress_diagnostic}{diagnostic})"
    )
def _symbol_suffix(exact: str, base: str) -> str:
    if not exact.startswith(base):
        raise ValueError(f"broker symbol {exact!r} does not match base symbol {base!r}")
    return exact[len(base):]
def _finish(conn: sqlite3.Connection, operation_id: str, state: str, error: str | None) -> None:
    conn.execute(
        "UPDATE terminal_profile_operations SET state=?,finished_at_utc=?,error=? WHERE id=?",
        (state, _utc_now(), error, operation_id),
    )
def _reconcile_stale(conn: sqlite3.Connection, terminal_id: str,
                     launcher: OwnedProcessLauncher, timeout: float) -> None:
    cutoff = datetime.now(UTC) - timedelta(seconds=timeout + 30)
    for operation_id, owner_name, created, deadline in conn.execute(
        "SELECT o.id,o.owner_name,o.created_at_utc,a.deadline_at_utc FROM "
        "terminal_profile_operations o LEFT JOIN terminal_profile_capture_authorities a "
        "ON a.operation_id=o.id WHERE o.terminal_id=? AND o.state='active'", (terminal_id,)
    ):
        try:
            stale = (
                datetime.now(UTC) > datetime.fromisoformat(str(deadline).replace("Z", "+00:00"))
                if deadline is not None
                else datetime.fromisoformat(str(created).replace("Z", "+00:00")) < cutoff
            )
        except ValueError:
            stale = False
        if stale and not launcher.owner_exists(str(owner_name)):
            _finish(conn, str(operation_id), "failed", "stale capture owner is absent")


def require_profile_capture_available(
    conn: sqlite3.Connection,
    terminal: TerminalConfig,
    *,
    launcher: OwnedProcessLauncher,
    inventory: Callable[[], tuple[ProcessInfo, ...]] = list_terminal_processes,
    timeout: float = 120.0,
) -> None:
    """Fail before scope derivation when terminal ownership is unavailable."""
    if terminal.mode is not Mode.RESEARCH or not terminal.installed:
        raise CaptureBlocked("capture requires an installed registered research terminal")
    for process in inventory():
        if same_executable(process.executable_path, terminal.path):
            raise CaptureBlocked(f"foreign PID {process.pid} already uses the research terminal")
    _reconcile_stale(conn, terminal.id, launcher, timeout)
    if conn.execute(
        "SELECT 1 FROM terminal_profile_operations WHERE terminal_id=? AND state='active'",
        (terminal.id,),
    ).fetchone() is not None:
        raise CaptureBlocked(f"profile capture is already active for {terminal.id}")


def capture_profile(
    conn: sqlite3.Connection,
    terminal: TerminalConfig,
    declarations: Mapping[str, object],
    *,
    launcher: OwnedProcessLauncher,
    inventory: Callable[[], tuple[ProcessInfo, ...]] = list_terminal_processes,
    observer: Callable[[str, str, str], Mapping[str, object]] | None = None,
    close_main_window: Callable[[int], bool] = request_main_window_close,
    post_observation_dataset_snapshot: Callable[[str, str], str] | None = None,
    timeout: float = 120.0,
    supersedes: int | None = None,
    reason: str | None = None,
    actor: str = "operator",
    operation_id: str | None = None,
    profile_validator: Callable[[TesterExecutionProfile], object] | None = None,
) -> int:
    budget_us = capture_budget_microseconds(timeout)
    if not actor or actor.strip() != actor:
        raise CaptureBlocked("actor must be non-empty and have no surrounding whitespace")
    if "commondata_path" in declarations:
        raise CaptureBlocked("commondata_path must be observed, never declared")
    declared_facts = sorted(set(NATIVE_COST_FACT_FIELDS) & set(declarations))
    if declared_facts:
        raise CaptureBlocked(
            f"{', '.join(declared_facts)} must be observed, never declared"
        )
    corrections = declarations.get("observed_corrections", {})
    if not isinstance(corrections, Mapping) or not corrections.keys() <= _OBSERVED:
        raise CaptureBlocked("observed_corrections must contain only observed profile fields")
    if corrections and (supersedes is None or not reason or not actor):
        raise CaptureBlocked("observed corrections require supersedes, reason, and actor")
    declared_fields = _DECLARED_V2 if "broker_clock" in declarations else _DECLARED
    missing = sorted(declared_fields - declarations.keys())
    if missing:
        raise CaptureBlocked(f"missing required declarations: {', '.join(missing)}")
    incompatible = {"timezone"} if "broker_clock" in declarations else {"broker_clock"}
    if declarations.keys() & incompatible:
        raise CaptureBlocked("declare exactly one of timezone or broker_clock")
    require_profile_capture_available(
        conn, terminal, launcher=launcher, inventory=inventory, timeout=timeout
    )
    operation_id = uuid.uuid4().hex if operation_id is None else operation_id
    if len(operation_id) != 32 or any(char not in "0123456789abcdef" for char in operation_id):
        raise CaptureBlocked("profile capture operation identity is malformed")
    owner_name = f"Global\\RTB-MT5-profile-{terminal.id}-{operation_id}"
    started_at = datetime.now(UTC)
    started_text = started_at.isoformat().replace("+00:00", "Z")
    deadline_text = (started_at + timedelta(microseconds=budget_us)).isoformat().replace(
        "+00:00", "Z"
    )
    try:
        with transaction(conn):
            conn.execute(
                "INSERT INTO terminal_profile_operations VALUES (?,?,?,?,?,?,?)",
                (operation_id, terminal.id, "active", owner_name, started_text, None, None),
            )
            conn.execute(
                "INSERT INTO terminal_profile_capture_authorities VALUES (?,?,?)",
                (operation_id, budget_us, deadline_text),
            )
    except sqlite3.IntegrityError as error:
        raise CaptureBlocked(f"profile capture is already active for {terminal.id}") from error
    owned = None
    settled_snapshot: str | None = None
    try:
        production_observer = observer is None
        observe = observer or _observe_terminal
        argv = (
            (sys.executable, "-m", "rtb.tester.profile_probe", "--child", terminal.path,
             str(declarations["symbol"]), str(declarations["base_symbol"]))
            if production_observer else (terminal.path, "/portable")
        )
        try:
            owned = launcher.start(
                owner_name, argv, environment=_sanitized_child_environment()
            )
            owned.resume()
            monitor_stop = threading.Event()
            monitor_errors: list[Exception] = []
            def monitor_job() -> None:
                while not monitor_stop.wait(0.01):
                    try:
                        owned.poll_tree()
                    except Exception as error:
                        monitor_errors.append(error)
                        return
            monitor = threading.Thread(target=monitor_job, daemon=True)
            monitor.start()
            timed_out = threading.Event()
            remaining = max(0.0, (
                datetime.fromisoformat(deadline_text.replace("Z", "+00:00")) - datetime.now(UTC)
            ).total_seconds())
            timer = threading.Timer(
                remaining, lambda: (timed_out.set(), owned.request_termination())
            )
            timer.start()
            try:
                leased: ProcessInfo | None = None
                if production_observer:
                    if remaining <= 0:
                        raise CaptureBlocked(_timeout_diagnostic(conn, operation_id))
                    observed, leased = _read_profile_worker(
                        conn, operation_id, deadline_text, terminal.path, owned, inventory,
                    )
                else:
                    observed = dict(observe(
                        terminal.path,
                        str(declarations["symbol"]),
                        str(declarations["base_symbol"]),
                    ))
                if post_observation_dataset_snapshot is not None:
                    settled_snapshot = post_observation_dataset_snapshot(
                        operation_id, deadline_text
                    )
                if production_observer:
                    assert leased is not None
                    try:
                        require_owned_terminal_lease(
                            terminal.path, leased, owned, inventory=inventory
                        )
                    except ProcessLaunchError as error:
                        raise CaptureBlocked(str(error)) from error
                    close_deadline = time.monotonic() + 10.0
                    requested_close: set[int] = set()
                    stable_empty_since: float | None = None
                    while time.monotonic() < close_deadline:
                        running = tuple(
                            process
                            for process in inventory()
                            if same_executable(process.executable_path, terminal.path)
                        )
                        if not running:
                            if stable_empty_since is None:
                                stable_empty_since = time.monotonic()
                            elif time.monotonic() - stable_empty_since >= 1.0:
                                break
                        else:
                            stable_empty_since = None
                            for process in running:
                                if (
                                    process_fingerprint(process) != process_fingerprint(leased)
                                    or not owned.authenticates_pid(process.pid)
                                ):
                                    raise CaptureBlocked(
                                        "profile terminal replacement is outside the owned lease"
                                    )
                                if process.pid not in requested_close:
                                    close_main_window(process.pid)
                                    requested_close.add(process.pid)
                        time.sleep(0.1)
                monitor_stop.set()
                monitor.join(2.0)
                if monitor.is_alive() or monitor_errors:
                    raise CaptureBlocked("owned profile Job monitor failed")
                owned.request_termination()
                code, _out, err = owned.communicate_tree(
                    tree_timeout=10.0,
                )
            finally:
                monitor_stop.set()
                monitor.join(2.0)
                timer.cancel()
        except TimeoutError as error:
            if owned is not None:
                owned.request_termination()
            raise CaptureBlocked(_timeout_diagnostic(conn, operation_id)) from error
        except OSError as error:
            raise CaptureBlocked(f"profile probe spawn failed: {error}", state="failed") from error
        if timed_out.is_set():
            raise CaptureBlocked(_timeout_diagnostic(conn, operation_id))
        if code != 0 and not getattr(owned, "termination_applied", False):
            raise CaptureBlocked(f"profile probe child exited {code}: {err.strip()}")
        if not owned.ownership_verified:
            detail = getattr(owned, "ownership_diagnostic", None)
            raise CaptureBlocked(
                "profile probe ownership evidence is incomplete"
                + (f": {detail}" if detail else "")
            )
        if not isinstance(observed, dict):
            raise CaptureBlocked("profile probe returned malformed observation")
        if post_observation_dataset_snapshot is not None:
            if not isinstance(settled_snapshot, str):
                raise CaptureBlocked("post-observation dataset snapshot is malformed")
            try:
                parsed_snapshot = json.loads(settled_snapshot)
            except (TypeError, ValueError) as error:
                raise CaptureBlocked(
                    "post-observation dataset snapshot is malformed"
                ) from error
            canonical_snapshot = json.dumps(
                parsed_snapshot,
                sort_keys=True,
                separators=(",", ":"),
                ensure_ascii=False,
                allow_nan=False,
            )
            if canonical_snapshot != settled_snapshot:
                raise CaptureBlocked(
                    "post-observation dataset snapshot is not canonical"
                )
            declarations = dict(declarations)
            declarations["dataset_snapshot_json"] = settled_snapshot
            declarations["dataset_sha256"] = hashlib.sha256(
                settled_snapshot.encode("utf-8")
            ).hexdigest()
        captured_at = _utc_now()
        values = {key: value for key, value in declarations.items()
                  if key not in {"base_symbol", "observed_corrections"}}
        values.update(observed, schema_version=1, terminal_id=terminal.id)
        values.update(corrections)
        values["sessions"] = tuple(values["sessions"])
        if "broker_clock" in values:
            values["broker_clock"] = BrokerClock.from_mapping(values["broker_clock"])
            values["timezone"] = None
        profile = TesterExecutionProfile(**values)
        if profile_validator is not None:
            profile_validator(profile)
        canonical_values = json.loads(profile.canonical_json())
        provenance = {
            field: (
                ("observed", terminal.id, "verified")
                if post_observation_dataset_snapshot is not None
                and field in {"dataset_snapshot_json", "dataset_sha256"}
                else ("declared", actor,
                      "operator-corrected" if field in corrections else "verified")
                if field in ((_DECLARED | _DECLARED_V2) - {"symbol", "base_symbol"})
                or field in corrections
                else ("observed", terminal.id, "verified")
            )
            for field in canonical_values
        }
        identity_json = _canonical_v2_identity(canonical_values, provenance, captured_at)
        binding = CampaignExecutionProfileInput(
            2, profile.model, identity_json,
            hashlib.sha256(identity_json.encode("utf-8")).hexdigest(),
        )
        with transaction(conn):
            record = ExecutionProfileRepository(conn)._put_once(profile=binding,
                                                                  recorded_at_utc=captured_at)
            expected = [(record.id, field, json.dumps(value, separators=(",", ":")),
                         provenance[field][0], provenance[field][1], captured_at,
                         provenance[field][2])
                        for field, value in canonical_values.items()]
            persisted = conn.execute(
                "SELECT field_name,value_json,source_kind,source_identity,captured_at_utc,"
                "verification "
                "FROM execution_profile_fields WHERE profile_id=? ORDER BY field_name",
                (record.id,),
            ).fetchall()
            comparable = sorted(row[1:] for row in expected)
            if persisted and persisted != comparable:
                raise CaptureBlocked("existing profile provenance does not exactly match capture")
            if not persisted:
                conn.executemany("INSERT INTO execution_profile_fields VALUES (?,?,?,?,?,?,?)",
                                 expected)
            if supersedes is not None:
                if not reason or not actor:
                    raise CaptureBlocked("correction requires a reason and actor declaration")
                conn.execute(
                    "INSERT INTO execution_profile_supersessions VALUES (?,?,?,?,?)",
                    (supersedes, record.id, reason, actor, captured_at),
                )
            _finish(conn, operation_id, "succeeded", None)
        return record.id
    except CaptureBlocked as error:
        _finish(conn, operation_id, error.state, str(error))
        raise
    except Exception as error:
        _finish(conn, operation_id, "failed", str(error))
        raise
    finally:
        if owned is not None:
            owned.close()
def _native_cost_facts(contract: object) -> dict[str, object]:
    """Optional native symbol facts, carried verbatim when the SDK exposes them.

    An absent attribute, an empty currency or an enumeration value this code
    does not support stays missing; it is never replaced by a default. A
    present value of the wrong type is a malformed observation and blocks.
    """
    facts: dict[str, object] = {}
    for name in NATIVE_COST_FACT_FIELDS:
        value = getattr(contract, name, None)
        if value is None:
            continue
        if name in {"currency_profit", "currency_margin"}:
            if not isinstance(value, str):
                raise CaptureBlocked("native currency_profit must be text")
            if not value:
                continue
            if value.strip() != value or value != value.upper():
                raise CaptureBlocked("native currency_profit must be trimmed uppercase text")
        elif type(value) is not int:
            raise CaptureBlocked(f"native {name} must be an integer enumeration")
        try:
            validate_native_cost_fact(name, value)
        except ValueError:
            continue  # unsupported value: left missing, never guessed
        facts[name] = value
    return facts


def _observed_conversion_route(mt5: object, observed: Mapping[str, object]) -> list | None:
    """FX4a: the FX1 route from the broker's own symbol catalog, inside this session.

    Read only when the observed profit currency differs from the account
    currency. An unavailable catalog or a mistyped entry blocks the capture (a
    collection error); an empty or unsupported value leaves that symbol out, and
    no connecting metadata leaves the route absent, never guessed.
    """
    profit, account = observed.get("currency_profit"), observed.get("currency")
    if not isinstance(profit, str) or profit == account:
        return None
    from rtb.robustness.conversion import (
        RouteInstrument,
        is_currency_code,
        observed_route_capability,
    )

    catalog = mt5.symbols_get()  # type: ignore[attr-defined]
    if catalog is None:
        raise CaptureBlocked("native symbol catalog is unavailable for the conversion route")
    instruments: dict[str, RouteInstrument] = {}
    for item in catalog:
        name = getattr(item, "name", None)
        base = getattr(item, "currency_base", None)
        quote = getattr(item, "currency_profit", None)
        mode = getattr(item, "trade_calc_mode", None)
        if any(value is None for value in (name, base, quote, mode)):
            continue
        if (not all(isinstance(value, str) for value in (name, base, quote))
                or type(mode) is not int):
            raise CaptureBlocked("native symbol catalog entry is malformed")
        if (not name or name.strip() != name or base == quote
                or not all(is_currency_code(value) for value in (base, quote))):
            continue  # unsupported value: left out, never guessed
        if name in instruments:
            raise CaptureBlocked("native symbol catalog lists a symbol twice")
        instruments[name] = RouteInstrument(name, base, quote, mode)
    return observed_route_capability(
        tuple(instruments.values()), profit_currency=profit, account_currency=str(account),
        profile_symbol=str(observed["symbol"]),
        preferred_suffix=str(observed.get("symbol_suffix", "")),
    )


def _observe_terminal(
    path: str, symbol: str, base_symbol: str, *,
    after_initialize: Callable[[], None] | None = None,
) -> Mapping[str, object]:
    mt5 = importlib.import_module("MetaTrader5")
    if not mt5.initialize(path=path, portable=True, timeout=120_000):
        raise CaptureBlocked("MetaTrader5 profile observation session could not initialize")
    try:
        if after_initialize is not None:
            after_initialize()
        account, terminal = mt5.account_info(), mt5.terminal_info()
        contract = mt5.symbol_info(symbol)
        if None in (account, terminal, contract):
            raise CaptureBlocked("MetaTrader5 profile observation is incomplete")
        # terminal_info exposes this optional native field. Never derive it from
        # environment/declared paths; older SDK objects may omit it entirely.
        root = getattr(terminal, "commondata_path", None)
        if root is not None and not isinstance(root, str):
            raise CaptureBlocked("native commondata_path must be text")
        if isinstance(root, str) and root and root.strip() != root:
            raise CaptureBlocked("native commondata_path must have no surrounding whitespace")
        observed = {
            "currency": account.currency, "leverage": account.leverage,
            "terminal_build": terminal.build, "broker": account.company,
            "data_server": account.server,
            "account_mode": "hedging" if account.margin_mode == 2 else "netting",
            "symbol": contract.name,
            "symbol_suffix": _symbol_suffix(contract.name, base_symbol),
            "symbol_digits": contract.digits, "point": contract.point,
            "contract_size": contract.trade_contract_size, "volume_min": contract.volume_min,
            "volume_max": contract.volume_max, "volume_step": contract.volume_step,
            "stops_level_points": contract.trade_stops_level,
            "freeze_level_points": contract.trade_freeze_level, "spread_points": contract.spread,
            "swap_long": contract.swap_long, "swap_short": contract.swap_short,
        }
        if root:
            observed["commondata_path"] = root
        observed.update(_native_cost_facts(contract))
        route = _observed_conversion_route(mt5, observed)
        if route is not None:
            observed[CONVERSION_ROUTE_FIELD] = route
        return observed
    finally:
        mt5.shutdown()
def _read_profile_worker(conn, operation_id, deadline_text, path, owned, inventory):
    """Accept only child observations bound to this exact Job's terminal identity."""
    deadline = datetime.fromisoformat(deadline_text.replace("Z", "+00:00"))
    while datetime.now(UTC) < deadline:
        owned.poll_tree()
        output = owned.stdout_snapshot()
        if "\n" in output:
            break
        time.sleep(0.01)
    else:
        raise CaptureBlocked(_timeout_diagnostic(conn, operation_id))
    try:
        payload = json.loads(output)
        if isinstance(payload, dict) and set(payload) == {"error"}:
            raise CaptureBlocked(
                "owned profile worker failed: "
                + _sanitized_provider_text(payload["error"], limit=240)
            )
        if (
            not isinstance(payload, dict)
            or set(payload) != {"observed", "terminal_pid", "terminal_fingerprint"}
            or not isinstance(payload["observed"], dict)
            or type(payload["terminal_pid"]) is not int
        ):
            raise ValueError("profile worker envelope")
        matches = tuple(item for item in inventory()
                        if same_executable(item.executable_path, path)
                        and item.pid == payload["terminal_pid"])
        if (len(matches) != 1
                or process_fingerprint(matches[0]) != payload["terminal_fingerprint"]):
            raise CaptureBlocked("owned profile worker terminal identity differs")
        leased = matches[0]
        require_owned_terminal_lease(path, leased, owned, inventory=inventory)
    except (TypeError, ValueError) as error:
        raise CaptureBlocked("owned profile worker output is malformed") from error
    except ProcessLaunchError as error:
        raise CaptureBlocked(str(error)) from error
    return payload["observed"], leased


def _child(path: str, symbol: str, base_symbol: str) -> int:
    # initialize may spawn a terminal: the calling Python worker is Job-owned
    # before it runs, so that terminal inherits containment before any observation.
    leased: ProcessInfo | None = None

    def verify_identity() -> None:
        nonlocal leased
        matches = tuple(item for item in list_terminal_processes()
                        if same_executable(item.executable_path, path))
        if len(matches) != 1 or not matches[0].started_at_utc:
            raise CaptureBlocked("profile worker requires one observable terminal identity")
        if leased is not None and process_fingerprint(matches[0]) != process_fingerprint(leased):
            raise CaptureBlocked("profile worker terminal identity changed")
        leased = matches[0]

    try:
        observed = _observe_terminal(path, symbol, base_symbol, after_initialize=verify_identity)
        verify_identity()
        assert leased is not None
        payload = {"observed": observed, "terminal_pid": leased.pid,
                   "terminal_fingerprint": process_fingerprint(leased)}
    except Exception as error:
        print(json.dumps({"error": _sanitized_provider_text(error, limit=240)}), flush=True)
        return 2
    print(json.dumps(payload, sort_keys=True, separators=(",", ":")), flush=True)
    return 0
def copy_ticks_range_readonly(symbol, start, end, flags):
    """Read ticks through the reviewed, non-trading MetaTrader5 boundary."""
    mt5 = importlib.import_module("MetaTrader5")
    if mt5.terminal_info() is None:
        raise ValueError("independent MetaTrader5 observation session is unavailable")
    return mt5.copy_ticks_range(symbol, start, end, flags)


def _tradable_m1_minutes(copy_rates_range, symbol: str, timeframe: int,
                          start: datetime, end: datetime, *,
                          symbol_select=lambda _symbol, _selected: True,
                          last_error=lambda: (1, "unavailable")) -> tuple[datetime, ...]:
    """Project M1 availability only; no price fields leave this capture boundary."""
    try:
        rows = acquire_market_data_chunk(
            symbol_select=symbol_select,
            fetch=lambda: copy_rates_range(symbol, timeframe, start, end - timedelta(seconds=1)),
            last_error=last_error, symbol=symbol, start_utc=start, end_utc=end,
            selection_name="timeframe", selection_value=timeframe,
        )
    except MarketDataAcquisitionError as exc:
        raise CaptureBlocked(str(exc)) from exc
    minutes: list[datetime] = []
    try:
        for row in rows:
            raw = row["time"]
            value = raw.item() if hasattr(raw, "item") else raw
            if type(value) is not int:
                raise ValueError("time")
            minute = datetime.fromtimestamp(value, UTC)
            if minute.second or minute.microsecond or not start <= minute < end:
                raise ValueError("range")
            minutes.append(minute)
    except (KeyError, TypeError, ValueError, OSError) as exc:
        raise CaptureBlocked("owned M1 availability observation is incomplete") from exc
    if minutes != sorted(set(minutes)):
        raise CaptureBlocked("owned M1 availability observation is incomplete")
    return tuple(minutes)
def capture_evaluation_manifest(
    terminal: TerminalConfig, *, symbol: str, period: str,
    windows: tuple[tuple[str, str], ...],
    progress: Callable[[str, str, int, int], None] | None = None,
    diagnostic: Callable[[str, int], None] | None = None,
) -> str:
    """Observe one canonical evaluation manifest through owned read-only MT5."""
    from rtb.tester.attestation import IndependentTickEvidenceReader
    from rtb.tester.process import copy_ticks_range_chunked
    from rtb.tester.professional_profile import symbol_contract_sha256
    from rtb.tester.tickdata import (
        EvaluationDatasetManifestV3,
        build_evaluation_dataset_manifest,
        build_real_tick_coverage,
        canonical_evaluation_manifest_json,
    )

    mt5 = importlib.import_module("MetaTrader5")
    if diagnostic is not None:
        diagnostic("initialize", 0)
    if not mt5.initialize(path=terminal.path, portable=True, timeout=120_000):
        raise CaptureBlocked(
            "owned scoped tick observation could not initialize "
            f"({_sanitized_mt5_last_error(mt5.last_error)})"
        )
    try:
        terminal_info = mt5.terminal_info()
        contract = mt5.symbol_info(symbol)
        if terminal_info is None:
            raise CaptureBlocked("owned scoped tick observation is incomplete")
        if contract is None:
            raise CaptureBlocked(
                "owned scoped symbol metadata is unavailable "
                f"({_sanitized_mt5_last_error(mt5.last_error)})"
            )

        def raw_copy_ticks(requested_symbol, start, end, flags):
            return copy_ticks_range_with_retry(
                copy_ticks_range_readonly,
                mt5.last_error,
                requested_symbol,
                start,
                end,
                flags,
                symbol_select=mt5.symbol_select,
            )

        if diagnostic is not None:
            diagnostic("identity", 0)
        reader = IndependentTickEvidenceReader(
            lambda requested_symbol, start, end, flags, timeframe=None: copy_ticks_range_chunked(
                raw_copy_ticks,
                requested_symbol,
                start,
                end,
                flags,
                timeframe=timeframe,
                on_progress=(
                    None
                    if diagnostic is None
                    else lambda count: diagnostic("identity", count)
                ),
            )
        )
        manifest = build_evaluation_dataset_manifest(
            reader, terminal_id=terminal.id, terminal_build=terminal_info.build, model=4,
            symbol=symbol,
            symbol_contract_sha256=symbol_contract_sha256(
                name=contract.name, digits=contract.digits, point=contract.point,
                trade_contract_size=contract.trade_contract_size,
                volume_min=contract.volume_min, volume_max=contract.volume_max,
                volume_step=contract.volume_step,
                trade_stops_level=contract.trade_stops_level,
                trade_freeze_level=contract.trade_freeze_level,
            ),
            period=period, windows=windows,
        )
        if diagnostic is not None:
            diagnostic("coverage", 0)
        coverage = build_real_tick_coverage(
            raw_copy_ticks, symbol=symbol,
            windows=tuple((start, end, _tradable_m1_minutes(
                mt5.copy_rates_range, symbol, mt5.TIMEFRAME_M1,
                datetime.fromisoformat(start.replace("Z", "+00:00")),
                datetime.fromisoformat(end.replace("Z", "+00:00")),
                symbol_select=mt5.symbol_select, last_error=mt5.last_error,
            )) for start, end in windows),
            progress=progress,
        )
        result = EvaluationDatasetManifestV3(
            3, manifest.terminal_id, manifest.terminal_build, manifest.model,
            manifest.symbol, manifest.symbol_contract_sha256, manifest.period,
            manifest.windows, coverage,
        )
        return canonical_evaluation_manifest_json(result)
    finally:
        mt5.shutdown()


def _manifest_child(encoded: str) -> int:
    try:
        request = json.loads(base64.urlsafe_b64decode(encoded.encode()).decode())
        terminal = TerminalConfig(
            id=request["terminal_id"],
            path=request["terminal_path"],
            mode=Mode.RESEARCH,
            installed=True,
        )

        def diagnostic(phase: str, observed_count: int) -> None:
            if phase not in _MANIFEST_DIAGNOSTIC_PHASES or (
                type(observed_count) is not int
                or not 0 <= observed_count <= _MANIFEST_DIAGNOSTIC_MAX_COUNT
            ):
                raise CaptureBlocked("manifest worker diagnostic is malformed")
            print(
                json.dumps(
                    {
                        "kind": "diagnostic",
                        "phase": phase,
                        "observed_count": observed_count,
                    },
                    sort_keys=True,
                    separators=(",", ":"),
                ),
                flush=True,
            )

        def progress(start: str, end: str, index: int, count: int) -> None:
            print(
                json.dumps(
                    {
                        "kind": "progress",
                        "window_start_utc": start,
                        "window_end_utc": end,
                        "chunk_index": index,
                        "observed_count": count,
                    },
                    sort_keys=True,
                    separators=(",", ":"),
                ),
                flush=True,
            )

        manifest = capture_evaluation_manifest(
            terminal,
            symbol=request["symbol"],
            period=request["period"],
            windows=tuple(tuple(item) for item in request["windows"]),
            progress=progress,
            diagnostic=diagnostic,
        )
        print(
            json.dumps(
                {"kind": "result", "manifest": manifest},
                sort_keys=True,
                separators=(",", ":"),
            ),
            flush=True,
        )
        return 0
    except (CaptureBlocked, KeyError, TypeError, ValueError) as exc:
        print(
            json.dumps(
                {"kind": "error", "error": _sanitized_provider_text(exc, limit=240)},
                sort_keys=True,
                separators=(",", ":"),
            ),
            flush=True,
        )
        return 2


def _parse_manifest_worker_output(
    output: str, *, require_result: bool = True
) -> tuple[str, tuple[dict[str, object], ...]]:
    progress: list[dict[str, object]] = []
    manifest: str | None = None
    for line in output.splitlines():
        try:
            item = json.loads(line)
        except json.JSONDecodeError as exc:
            raise CaptureBlocked("owned manifest worker output is malformed") from exc
        if not isinstance(item, dict) or item.get("kind") not in {
            "diagnostic", "progress", "result"
        }:
            raise CaptureBlocked("owned manifest worker output is malformed")
        if item["kind"] == "diagnostic":
            if _valid_manifest_diagnostic(item) is None:
                raise CaptureBlocked("owned manifest worker output is malformed")
            continue
        if item["kind"] == "result":
            if manifest is not None or not isinstance(item.get("manifest"), str):
                raise CaptureBlocked("owned manifest worker output is malformed")
            manifest = item["manifest"]
        else:
            expected = {
                "kind",
                "window_start_utc",
                "window_end_utc",
                "chunk_index",
                "observed_count",
            }
            if (
                set(item) != expected
                or not isinstance(item["window_start_utc"], str)
                or not isinstance(item["window_end_utc"], str)
                or type(item["chunk_index"]) is not int
                or type(item["observed_count"]) is not int
                or item["chunk_index"] < 0
                or item["observed_count"] < 0
            ):
                raise CaptureBlocked("owned manifest worker output is malformed")
            progress.append(item)
    if manifest is None and require_result:
        raise CaptureBlocked("owned manifest worker output is incomplete")
    if manifest is None:
        return "", tuple(progress)
    try:
        parsed = json.loads(manifest)
        canonical = json.dumps(
            parsed,
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=False,
            allow_nan=False,
        )
    except (TypeError, ValueError) as exc:
        raise CaptureBlocked("owned manifest worker output is malformed") from exc
    if canonical != manifest:
        raise CaptureBlocked("owned manifest worker output is not canonical")
    try:
        from rtb.tester.errors import TickDataError
        from rtb.tester.tickdata import (
            parse_evaluation_dataset_manifest,
            require_real_tick_coverage,
        )

        require_real_tick_coverage(
            parse_evaluation_dataset_manifest(manifest, decisive=True)
        )
    except (TickDataError, TypeError, ValueError) as exc:
        raise CaptureBlocked("owned manifest worker output is not a v3 manifest") from exc
    return manifest, tuple(progress)


def _persist_worker_progress(
    conn: sqlite3.Connection, operation_id: str, output: str
) -> None:
    try:
        _, records = _parse_manifest_worker_output(output, require_result=False)
    except CaptureBlocked:
        return
    for ordinal, item in enumerate(records):
        conn.execute(
            "INSERT OR IGNORE INTO terminal_profile_capture_progress VALUES (?,?,?,?,?,?,?)",
            (
                operation_id,
                ordinal,
                item["window_start_utc"],
                item["window_end_utc"],
                item["chunk_index"],
                item["observed_count"],
                _utc_now(),
            ),
        )


def _communicate_manifest_worker(
    conn: sqlite3.Connection,
    operation_id: str,
    owned: object,
) -> tuple[int, str, str]:
    """Wait for an owned worker while committing each complete stdout checkpoint live."""
    result: list[tuple[int, str, str]] = []
    failure: list[BaseException] = []
    finished = threading.Event()

    def communicate() -> None:
        try:
            result.append(owned.communicate_tree(tree_timeout=10.0))  # type: ignore[attr-defined]
        except BaseException as exc:  # preserve the provider-owned exception verbatim
            failure.append(exc)
        finally:
            finished.set()

    waiter = threading.Thread(target=communicate, name="profile-manifest-wait", daemon=True)
    waiter.start()
    last_complete = ""
    snapshot = getattr(owned, "stdout_snapshot", None)
    try:
        while not finished.wait(0.1):
            if snapshot is None:
                continue
            current = str(snapshot())
            complete, separator, _partial = current.rpartition("\n")
            if separator and complete != last_complete:
                _persist_worker_progress(conn, operation_id, complete)
                last_complete = complete
    except BaseException:
        owned.request_termination()  # type: ignore[attr-defined]
        finished.wait(10.0)
        raise
    waiter.join()
    if failure:
        raise failure[0]
    if len(result) != 1:
        raise RuntimeError("owned manifest worker produced no completion result")
    return result[0]


def capture_evaluation_manifest_owned(
    conn: sqlite3.Connection,
    operation_id: str,
    deadline_at_utc: str,
    terminal: TerminalConfig,
    *,
    symbol: str,
    period: str,
    windows: tuple[tuple[str, str], ...],
    launcher: OwnedProcessLauncher,
) -> str:
    """Run complete native manifest capture in one authenticated Job-owned worker."""
    authority = conn.execute(
        "SELECT a.deadline_at_utc FROM terminal_profile_capture_authorities a JOIN "
        "terminal_profile_operations o ON o.id=a.operation_id "
        "WHERE a.operation_id=? AND o.state='active'",
        (operation_id,),
    ).fetchone()
    if authority is None or authority[0] != deadline_at_utc:
        raise CaptureBlocked("owned manifest worker deadline authority is unavailable")
    deadline = datetime.fromisoformat(str(authority[0]).replace("Z", "+00:00"))
    remaining = (deadline - datetime.now(UTC)).total_seconds()
    if remaining <= 0:
        raise CaptureBlocked(_timeout_diagnostic(conn, operation_id))
    request = json.dumps(
        {
            "terminal_id": terminal.id,
            "terminal_path": terminal.path,
            "symbol": symbol,
            "period": period,
            "windows": windows,
        },
        sort_keys=True,
        separators=(",", ":"),
    )
    encoded = base64.urlsafe_b64encode(request.encode()).decode()
    owner = f"Global\\RTB-MT5-manifest-{operation_id}"
    owned = launcher.start(
        owner,
        (sys.executable, "-m", "rtb.tester.profile_probe", "--manifest-child", encoded),
        environment=_sanitized_child_environment(),
    )
    timed_out = threading.Event()
    def expire() -> None:
        timed_out.set()
        owned.request_termination()

    timer = threading.Timer(remaining, expire)
    try:
        owned.resume()
        timer.start()
        try:
            code, output, _error = _communicate_manifest_worker(
                conn, operation_id, owned
            )
        except TimeoutError as exc:
            owned.request_termination()
            snapshot = str(getattr(owned, "stdout_snapshot", lambda: "")())
            output, separator, _partial = snapshot.rpartition("\n")
            if not separator:
                output = ""
            _persist_worker_progress(conn, operation_id, output)
            raise CaptureBlocked(
                _timeout_diagnostic(conn, operation_id, worker_output=output)
            ) from exc
        if timed_out.is_set() or datetime.now(UTC) >= deadline:
            _persist_worker_progress(conn, operation_id, output)
            raise CaptureBlocked(
                _timeout_diagnostic(conn, operation_id, worker_output=output)
            )
        if not owned.ownership_verified:
            raise CaptureBlocked("owned manifest worker ownership evidence is incomplete")
        if code != 0:
            try:
                error = json.loads(output.splitlines()[-1])["error"]
            except (IndexError, KeyError, TypeError, json.JSONDecodeError):
                error = "provider failure is unavailable"
            raise CaptureBlocked(
                "owned manifest worker failed: "
                f"{_sanitized_provider_text(error, limit=240)}"
            )
        manifest, _ = _parse_manifest_worker_output(output)
        _persist_worker_progress(conn, operation_id, output)
        return manifest
    finally:
        timer.cancel()
        owned.close()


def main() -> int:
    args = sys.argv[1:]
    if len(args) == 4 and args[0] == "--child":
        return _child(args[1], args[2], args[3])
    if len(args) == 2 and args[0] == "--manifest-child":
        return _manifest_child(args[1])
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
