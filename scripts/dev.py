"""Bring up the operator's two dev processes, replacing any already running.

    ./.venv/Scripts/python.exe scripts/dev.py            # restart both
    ./.venv/Scripts/python.exe scripts/dev.py --status   # look, change nothing
    ./.venv/Scripts/python.exe scripts/dev.py --only api

NOT A COMPOSITION ROOT. `CLAUDE.md` says there are exactly FOUR on the
backend and this is not a fifth: it imports nothing from `rtb`, decides
nothing about the pipeline, and only spawns the same two commands an
operator would type. It lives under `scripts/` for that reason.

## What it kills, and what it refuses to kill

IT NEVER KILLS BY PORT. A process holding 8010 could be anything, and
"free the port" is the kind of convenience that eventually takes down
something that was not ours. Instead it matches on the process's own
COMMAND LINE, anchored to THIS REPOSITORY's path:

- the API: a `python.exe` whose command line names this repo's `.venv`
  and the `rtb.api` module;
- the React shell: a `node.exe`/`npm` whose command line names this
  repo's `frontend` directory and vite.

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
import json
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
        ["powershell", "-NoProfile", "-NonInteractive", "-Command", script],
        capture_output=True,
        text=True,
        check=False,
    )
    return completed.stdout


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
        rows = json.loads(raw) if raw.strip() else []
    except json.JSONDecodeError:
        return []
    if isinstance(rows, dict):  # PowerShell emits a bare object for one row
        rows = [rows]

    root = str(REPO_ROOT).lower()
    frontend = str(FRONTEND).lower()
    found: list[Process] = []
    for row in rows:
        command = str(row.get("CommandLine") or "")
        low = command.lower()
        pid = int(row.get("ProcessId") or 0)
        if not pid or pid == os_pid():
            continue
        if root in low and "rtb.api" in low:
            found.append(Process(pid=pid, kind="api", command=command))
        elif frontend in low and ("vite" in low or "npm" in low):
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
            [
                str(VENV_PYTHON), "-m", "rtb.api",
                "--db", "research.db",
                "--registry", "config/terminals.yaml",
            ],
            cwd=str(REPO_ROOT),
        )
    return subprocess.Popen(
        ["npm.cmd", "run", "dev"],
        cwd=str(FRONTEND),
    )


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

    WHY THIS EXISTS. An MCP stdio server is spawned by its CLIENT, which
    reads `.mcp.json` once when the agent session opens and holds that
    argument vector for the session's life. So editing `.mcp.json` does
    nothing to an open session, and killing the server brings it back
    from the cached spec -- still on the old campaign. Both measured.
    Switching campaigns therefore meant editing JSON and restarting every
    agent session.

    With the campaign in this file instead, `python -m rtb.mcp` reads it
    at process start: a reconnect picks up the new binding with no file
    editing and no session restart.

    IT VALIDATES AGAINST THE DATABASE, read-only, and refuses an unknown
    campaign. Writing a name nothing matches would only move the failure
    to the next server start, where the operator is no longer looking.

    THE WINDOW DEFAULTS TO THE CAMPAIGN'S OWN TRAINING PERIOD, which is
    disjoint from its out-of-sample period by construction -- so the
    evidence-window check the server performs at startup cannot refuse
    what this wrote. Override with --from/--to when a narrower window is
    wanted; the server still checks it.

    This script imports nothing from `rtb` and that is preserved here: it
    reads two columns with plain `sqlite3` in read-only mode. It creates
    no database and migrates nothing.
    """
    db = REPO_ROOT / "research.db"
    if not db.is_file():
        print(f"no database at {db}", file=sys.stderr)
        return 2
    connection = sqlite3.connect(f"file:{db.as_posix()}?mode=ro", uri=True)
    try:
        row = connection.execute(
            "SELECT train_start_utc, train_end_utc, spec_json FROM campaigns "
            "WHERE campaign_id = ?",
            (args.bind_campaign,),
        ).fetchone()
    finally:
        connection.close()
    if row is None:
        print(
            f"no campaign {args.bind_campaign!r} in {db.name} -- "
            "create it first (POST /campaigns)",
            file=sys.stderr,
        )
        return 2
    train_start, train_end, spec_json = row
    # The symbol lives inside `spec_json`, not in a column -- checked
    # against the live schema rather than assumed, after a first version
    # of this function selected a `campaigns.symbol` that does not exist.
    # Absent or unreadable simply means `--symbol` is required, which the
    # missing-field check below reports.
    campaign_symbol = None
    try:
        spec = json.loads(spec_json) if spec_json else {}
        if isinstance(spec, dict):
            value = spec.get("symbol")
            if isinstance(value, str) and value:
                campaign_symbol = value
    except ValueError:
        campaign_symbol = None

    values = {
        "campaign_id": args.bind_campaign,
        "symbol": args.symbol or campaign_symbol,
        "period": args.period,
        "from_date": args.from_date or str(train_start)[:10],
        "to_date": args.to_date or str(train_end)[:10],
        "min_trades": args.min_trades,
        "staging_root": args.staging_root,
    }
    missing = [name for name in _BINDING_FIELDS if values[name] in (None, "")]
    if missing:
        print(f"still need: {', '.join('--' + m.replace('_', '-') for m in missing)}",
              file=sys.stderr)
        return 2

    ACTIVE_BINDING.parent.mkdir(parents=True, exist_ok=True)
    ACTIVE_BINDING.write_text(
        json.dumps(values, indent=2, sort_keys=True) + chr(10), encoding="utf-8"
    )
    print(f"wrote {ACTIVE_BINDING}")
    for name in _BINDING_FIELDS:
        print(f"  {name:<14} {values[name]}")
    print()
    print("Reconnect the MCP server for this to take effect:")
    print("  Claude Code : /mcp  (or open a new session)")
    print("  other agents: restart the session")
    print()
    print("A server already running keeps its OLD binding until it respawns --")
    print("its arguments were fixed when its agent session opened.")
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
    parser.add_argument("--symbol", help="with --bind-campaign (default: the campaign's own)")
    parser.add_argument("--period", default="H1", help="with --bind-campaign (default: H1)")
    parser.add_argument(
        "--from", dest="from_date", help="evidence window start (default: train start)"
    )
    parser.add_argument(
        "--to", dest="to_date", help="evidence window end (default: train end)"
    )
    parser.add_argument("--min-trades", type=int, default=30, help="with --bind-campaign")
    parser.add_argument(
        "--staging-root",
        default="C:/MT5/Research-01/MQL5/Experts",
        help="with --bind-campaign",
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

    children = []
    for kind in wanted:
        print(f"starting [{kind}] ...")
        children.append((kind, _launch(kind)))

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
