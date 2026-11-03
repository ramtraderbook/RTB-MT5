"""Bring up the operator's two dev processes, replacing any already running.

    ./.venv/Scripts/python.exe scripts/dev.py            # restart both
    ./.venv/Scripts/python.exe scripts/dev.py --status   # look, change nothing
    ./.venv/Scripts/python.exe scripts/dev.py --only api

NOT A COMPOSITION ROOT. `CLAUDE.md` says there are exactly FOUR on the
backend and this is not a fifth: it imports exactly ONE leaf from `rtb`
(`rtb.research_binding`, which itself imports nothing from `rtb`, so
`--bind-campaign` shares the binding rule instead of copying it -- a copy
that had already drifted), decides
nothing about the pipeline, and only spawns the same two commands an
operator would type. It lives under `scripts/` for that reason.

## What it kills, and what it refuses to kill

IT NEVER KILLS BY PORT. A process holding 8010 could be anything, and
"free the port" is the kind of convenience that eventually takes down
something that was not ours. Instead it matches on the process's own
COMMAND LINE, anchored to THIS REPOSITORY's path:

- the API: the exact serving command this script launches: this repo's
  `.venv` Python, `-m rtb.api`, and its serving `--db`/`--registry` values;
- the React shell: Vite's `node.exe` child whose command line names this
  repo's `frontend` directory and Vite's package entry point.

A stranger on the port is REPORTED, never touched -- and reported is
useful on its own, because the usual holder is an instance of the very
thing being started, which is exactly what `rtb.api`'s own startup
refusal already says.

## Why the API's `--port` preflight is not enough on its own

`python -m rtb.api` refuses an occupied port with a readable line, which
is right: a bare start command must not silently kill a server another
session's browser is using. This script is the explicit way to say
"replace what is there", and it covers the frontend too, which is not a
Python entry point and has no refusal of its own.

Windows-only, deliberately: this project runs MT5 and every path in it is
a Windows path. `Get-CimInstance` supplies the command lines and
`taskkill /T` takes the process TREE, which matters because `npm run dev`
spawns vite as a child and killing the parent alone would leave the port
held.
"""

from __future__ import annotations

import argparse
import ctypes
import json
import shutil
import sqlite3
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
VENV_PYTHON = REPO_ROOT / ".venv" / "Scripts" / "python.exe"
FRONTEND = REPO_ROOT / "frontend"

API_PORT = 8010
"""Tracks `rtb.api.__main__.DEFAULT_PORT`. Reported only -- this script
never binds it and never kills whatever holds it."""

WEB_PORT = 5183
"""Tracks `frontend/vite.config.ts`'s pinned `server.port`.

NOT vite's 5173 default: RTB-Flow-v1.0's dev server already holds that on
this machine, and left on the default vite auto-increments to whatever is
free -- so the URL this script printed would have been a guess. The config
pins 5183 with `strictPort`, so a collision fails loudly instead of
moving. Reported only; this script never binds it."""


@dataclass(frozen=True, slots=True)
class Process:
    pid: int
    kind: str
    command: str


def _powershell(script: str) -> str:
    completed = subprocess.run(
        [
            "powershell", "-NoProfile", "-NonInteractive", "-Command",
            "[Console]::OutputEncoding=[Text.Encoding]::UTF8;" + script,
        ],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    return completed.stdout


def _api_command() -> list[str]:
    """The one serving API command this launcher is allowed to replace."""
    return [
        str(VENV_PYTHON), "-m", "rtb.api", "--db", "research.db",
        "--registry", "config/terminals.yaml",
    ]


def _upgrade_command() -> list[str]:
    """The sanctioned maintenance command that upgrades isolated databases.

    It names `--db research.db` only so the operational database is EXCLUDED;
    it never serves, so `_is_serving_api_command()` never selects it.
    """
    return [
        str(VENV_PYTHON), "-m", "rtb.api", "--db", "research.db",
        "--upgrade-isolated-databases",
    ]


def _upgrade_isolated_databases() -> None:
    """Back up and upgrade old isolated databases before the API starts.

    Keeps the final-results page complete after every program update. It
    reports and never blocks: a database that failed or needs attention (the
    command's own lines say which and where its original is) or a command that
    cannot run still lets the API start.
    """
    print("upgrading isolated databases ...")
    try:
        completed = subprocess.run(
            _upgrade_command(),
            cwd=str(REPO_ROOT),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=False,
            timeout=1800,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        print(
            f"  isolated database upgrade could not run ({exc}); the API starts anyway",
            file=sys.stderr,
        )
        return
    for line in (completed.stdout or "").strip().splitlines():
        print(f"  {line}")
    if completed.returncode != 0:
        detail = (completed.stderr or "").strip().splitlines()
        if detail:
            print(f"  {detail[-1]}", file=sys.stderr)
        print(
            "  some isolated databases need attention (see the lines above; nothing was "
            "changed unless a line says so); the API starts anyway",
            file=sys.stderr,
        )


def _command_tokens(command: str) -> list[str]:
    """Use Windows' argv parser, the same grammar used to start the process."""
    if not command:
        return []
    argc = ctypes.c_int()
    parser = ctypes.windll.shell32.CommandLineToArgvW
    parser.argtypes = [ctypes.c_wchar_p, ctypes.POINTER(ctypes.c_int)]
    parser.restype = ctypes.POINTER(ctypes.c_wchar_p)
    argv = parser(command, ctypes.byref(argc))
    if not argv:
        return []
    try:
        return [argv[index] for index in range(argc.value)]
    finally:
        ctypes.windll.kernel32.LocalFree(ctypes.cast(argv, ctypes.c_void_p))


def _is_serving_api_command(command: str) -> bool:
    tokens = _command_tokens(command)
    expected = _api_command()
    return (
        len(tokens) == len(expected)
        and os_path_norm(tokens[0]) == os_path_norm(expected[0])
        and all(
            actual == wanted
            for actual, wanted in zip(tokens[1:], expected[1:], strict=True)
        )
    )


def os_path_norm(value: str) -> str:
    import os

    return os.path.normcase(os.path.normpath(value))


def _running() -> list[Process]:
    """Every process of ours, identified by command line.

    Two independent anchors per kind, and both must match: the repository
    path AND what the process is. The repository path is what makes this
    safe on a machine running more than one checkout -- a sibling clone's
    API is a different string and is left alone.
    """
    raw = _powershell(
        "Get-CimInstance Win32_Process | "
        "Where-Object { $_.CommandLine } | "
        "Select-Object ProcessId, CommandLine | ConvertTo-Json -Compress"
    )
    try:
        rows = json.loads(raw, strict=False) if raw.strip() else []
    except json.JSONDecodeError as error:
        print(f"warning: could not parse process inventory: {error}", file=sys.stderr)
        return []
    if isinstance(rows, dict):  # PowerShell emits a bare object for one row
        rows = [rows]

    frontend = str(FRONTEND).lower()
    found: list[Process] = []
    for row in rows:
        command = str(row.get("CommandLine") or "")
        low = command.lower()
        pid = int(row.get("ProcessId") or 0)
        if not pid or pid == os_pid():
            continue
        if _is_serving_api_command(command):
            found.append(Process(pid=pid, kind="api", command=command))
        elif frontend in low and "/vite/bin/vite.js" in low.replace("\\", "/"):
            found.append(Process(pid=pid, kind="web", command=command))
    return found


def os_pid() -> int:
    import os

    return os.getpid()


def _port_holder(port: int) -> int | None:
    """The PID listening on `port`, or `None`.

    Used ONLY to report a stranger. Nothing is killed from this.
    """
    out = _powershell(
        f"(Get-NetTCPConnection -State Listen -LocalPort {port} "
        "-ErrorAction SilentlyContinue | Select-Object -First 1).OwningProcess"
    ).strip()
    return int(out) if out.isdigit() else None


def _kill(process: Process) -> bool:
    """Kill `process` and its children, and wait for the PID to go.

    It waits on the process, NOT on the port -- an earlier docstring said
    otherwise and this function never queries a port at all. The port is
    checked once, later, before launching.

    `/T` takes the TREE: `npm run dev` spawns vite as a child, and
    killing npm alone leaves vite holding 5183 -- which would make this
    script's own next step fail in the most confusing way available.
    """
    subprocess.run(
        ["taskkill", "/PID", str(process.pid), "/T", "/F"],
        capture_output=True,
        text=True,
        check=False,
    )
    for _ in range(20):
        if not any(p.pid == process.pid for p in _running()):
            return True
        time.sleep(0.25)
    return False


def _report(processes: list[Process]) -> None:
    if not processes:
        print("nothing of ours is running")
    for process in processes:
        print(f"  [{process.kind}] pid {process.pid}: {process.command}")
    for label, port in (("api", API_PORT), ("web", WEB_PORT)):
        holder = _port_holder(port)
        if holder is None:
            continue
        if any(p.pid == holder for p in processes):
            continue
        print(
            f"  [!] port {port} ({label}) is held by pid {holder}, which is NOT one "
            "of ours -- it will not be touched"
        )


def _launch(kind: str) -> subprocess.Popen[bytes]:
    if kind == "api":
        return subprocess.Popen(
            _api_command(),
            cwd=str(REPO_ROOT),
        )
    return subprocess.Popen(
        ["npm.cmd", "run", "dev"],
        cwd=str(FRONTEND),
    )


def _preflight(wanted: tuple[str, ...]) -> str | None:
    """Return an actionable dependency failure before stopping a healthy service."""
    if "web" not in wanted:
        return None
    if shutil.which("npm.cmd") is None:
        return "npm.cmd is not available on PATH -- install Node.js before starting the web UI"
    if not (FRONTEND / "node_modules").is_dir():
        return (
            f"frontend dependencies are missing at {FRONTEND / 'node_modules'} -- "
            "run `cd frontend; npm ci` before starting the web UI"
        )
    return None


ACTIVE_BINDING = REPO_ROOT / "config" / "active-research.json"

_BINDING_FIELDS = (
    "campaign_id",
    "symbol",
    "period",
    "from_date",
    "to_date",
    "min_trades",
    "staging_root",
)


def _bind_campaign(args: argparse.Namespace) -> int:
    """Write `config/active-research.json` so the NEXT MCP server start
    binds to this campaign.

    ONE ARGUMENT: the campaign id. Symbol, timeframe and the evidence
    window come from the campaign row -- asking the operator to retype
    what the campaign already declares is asking them to get it right a
    second time, with nothing checking the two against each other.

    RARELY NEEDED. `POST /campaigns` activates the campaign it creates,
    so this is for going BACK to an older one.

    WHY THIS IMPORTS FROM `rtb` AND THE REST OF THIS FILE DOES NOT.
    `rtb.research_binding` is a LEAF -- it imports nothing from `rtb` --
    so pulling it in does not drag the package or make this a fifth
    composition root; it stays a script that spawns commands. The
    alternative was reimplementing the derivation here, and a first
    version did: it read `symbol` from the spec, ignored `timeframe`
    entirely and defaulted `--period` to `H1`, so re-activating a D1
    campaign silently wrote `period: H1` and every subsequent
    smoke/diagnostic backtest would have run on the wrong timeframe. Two
    copies of one rule, disagreeing on their first day.

    The database is read READ-ONLY with plain `sqlite3`: this creates no
    database and migrates nothing.
    """
    sys.path.insert(0, str(REPO_ROOT / "backend" / "src"))
    from rtb.research_binding import (
        CampaignBindingError,
        binding_for_campaign,
        write_binding,
    )

    db = REPO_ROOT / "research.db"
    if not db.is_file():
        print(f"no database at {db}", file=sys.stderr)
        return 2
    connection = sqlite3.connect(f"file:{db.as_posix()}?mode=ro", uri=True)
    try:
        row = connection.execute(
            "SELECT spec_json, train_start_utc, train_end_utc, oos_start_utc "
            "FROM campaigns WHERE campaign_id = ?",
            (args.bind_campaign,),
        ).fetchone()
    finally:
        connection.close()
    if row is None:
        print(
            f"no campaign {args.bind_campaign!r} in {db.name} -- create it first (POST /campaigns)",
            file=sys.stderr,
        )
        return 2

    spec_json, train_start, train_end, oos_start = row
    try:
        values = binding_for_campaign(
            campaign_id=args.bind_campaign,
            spec_json=spec_json,
            train_start_utc=train_start,
            train_end_utc=train_end,
            oos_start_utc=oos_start,
            staging_root=args.staging_root,
        )
        write_binding(ACTIVE_BINDING, values)
    except CampaignBindingError as error:
        print(str(error), file=sys.stderr)
        return 2

    print(f"wrote {ACTIVE_BINDING}")
    for name in _BINDING_FIELDS:
        print(f"  {name:<14} {values[name]}")
    print()
    print("Reconnect the MCP server for this to take effect:")
    print("  Claude Code : /mcp  (or open a new session)")
    print("  other agents: restart the session")
    print()
    print("A server already running keeps its OLD binding until its client")
    print("respawns it -- the argument vector was fixed when that agent")
    print("session opened, and editing files does not reach it.")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="scripts/dev.py",
        description=(
            "Restart the API and the React shell, replacing any instance of "
            "OURS already running. A process on either port that is not ours "
            "is reported and never touched."
        ),
    )
    parser.add_argument(
        "--status",
        action="store_true",
        help="report what is running and exit, changing nothing",
    )
    parser.add_argument(
        "--ensure-running",
        action="store_true",
        help="start only missing services; never stop or restart a live service",
    )
    parser.add_argument(
        "--only",
        choices=("api", "web"),
        help="restart just one of the two",
    )
    parser.add_argument(
        "--bind-campaign",
        metavar="CAMPAIGN_ID",
        help=(
            "write config/active-research.json so the next MCP server start "
            "binds to this campaign, then exit. Starts and stops nothing."
        ),
    )
    parser.add_argument(
        "--staging-root",
        default="C:/MT5/Research-01/MQL5/Experts",
        help="with --bind-campaign: where the terminal stages Experts",
    )
    args = parser.parse_args(argv)

    if args.bind_campaign:
        return _bind_campaign(args)

    if sys.platform != "win32":
        print("scripts/dev.py is Windows-only (Get-CimInstance/taskkill)", file=sys.stderr)
        return 2

    wanted = ("api", "web") if args.only is None else (args.only,)
    running = _running()

    print("running:")
    _report(running)

    if args.status:
        return 0

    if args.ensure_running:
        missing = tuple(kind for kind in wanted if not any(p.kind == kind for p in running))
        if not missing:
            print("all requested services are already running; changed nothing")
            return 0
        preflight_error = _preflight(missing)
        if preflight_error is not None:
            print(f"refusing to start missing services: {preflight_error}", file=sys.stderr)
            return 2
        for kind, port in (("api", API_PORT), ("web", WEB_PORT)):
            if kind not in missing:
                continue
            holder = _port_holder(port)
            if holder is not None:
                print(
                    f"refusing to start [{kind}]: port {port} is held by pid {holder}",
                    file=sys.stderr,
                )
                return 3
        if "api" in missing:
            _upgrade_isolated_databases()
        for kind in missing:
            child = _launch(kind)
            print(f"started missing [{kind}] pid {child.pid}")
        return 0

    preflight_error = _preflight(wanted)
    if preflight_error is not None:
        print(f"refusing to restart: {preflight_error}", file=sys.stderr)
        return 2

    for process in running:
        if process.kind not in wanted:
            continue
        print(f"stopping [{process.kind}] pid {process.pid} ...", end=" ")
        print("done" if _kill(process) else "STILL ALIVE")

    # A stranger on a port we are about to use is fatal HERE rather than
    # after launching: the child would come up, fail to bind and exit,
    # and this script would have reported a successful start.
    for kind, port in (("api", API_PORT), ("web", WEB_PORT)):
        if kind not in wanted:
            continue
        holder = _port_holder(port)
        if holder is not None:
            print(
                f"refusing to start [{kind}]: port {port} is still held by pid "
                f"{holder} -- either a process that is not ours, or one of ours "
                f"that would not die above",
                file=sys.stderr,
            )
            return 3

    if "api" in wanted:
        _upgrade_isolated_databases()
    children = []
    for kind in wanted:
        print(f"starting [{kind}] ...")
        children.append(
            (
                kind,
                _launch(kind),
            )
        )

    print()
    # TWO DIFFERENT HOSTS, and the asymmetry is measured rather than
    # sloppy. `rtb.api` binds IPv4 loopback (`127.0.0.1`) and does NOT
    # listen on `[::1]` -- a declared non-goal in docs/NON-GOALS.md.
    # Vite binds `::1` ONLY, so `http://127.0.0.1:5183/` refuses the
    # connection while `localhost` resolves to `::1` and answers 200.
    # Printing `127.0.0.1` for both, as an earlier draft did, gave the
    # operator one working link and one dead one.
    print(f"  API : http://127.0.0.1:{API_PORT}/reports/index.html")
    print(f"  web : http://localhost:{WEB_PORT}/")
    print()
    print("Ctrl+C stops this script; the two processes keep running.")
    for kind, child in children:
        print(f"  [{kind}] pid {child.pid}")
    return 0


if __name__ == "__main__":  # pragma: no cover - dev tooling entry point
    raise SystemExit(main())
