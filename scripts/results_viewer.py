"""Launch one isolated read-only results viewer without adopting port owners."""
from __future__ import annotations

import argparse
import ctypes
import hashlib
import json
import os
import shlex
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path
from typing import Any

import uvicorn

REPO_ROOT = Path(__file__).resolve().parent.parent
SCRIPT_PATH = Path(__file__).resolve()
DIST = REPO_ROOT / "frontend" / "dist"


def reserve_listener() -> socket.socket:
    """Bind one ephemeral IPv4 loopback listener for direct Uvicorn adoption."""
    listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    listener.bind(("127.0.0.1", 0))
    listener.listen(socket.SOMAXCONN)
    return listener


def _instance_path(source_id: str, campaign_id: str) -> Path:
    digest = hashlib.sha256(f"{source_id}\0{campaign_id}".encode()).hexdigest()[:20]
    return Path(tempfile.gettempdir()) / f"rtb-results-viewer-{digest}.json"


def _command_line(pid: int) -> str | None:
    if sys.platform != "win32":
        return None
    command = f"(Get-CimInstance Win32_Process -Filter 'ProcessId = {pid}').CommandLine"
    result = subprocess.run(
        ["powershell", "-NoProfile", "-NonInteractive", "-Command", command],
        capture_output=True,
        text=True,
        check=False,
    )
    return result.stdout.strip() or None


def _command_tokens(command: str) -> list[str]:
    if sys.platform != "win32":
        return shlex.split(command)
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


def _owned_command(record: dict[str, Any], command: str | None) -> bool:
    """Require the exact ordinary argv shape; never use a port as authority."""
    if command is None or record.get("script") != str(SCRIPT_PATH):
        return False
    tokens = _command_tokens(command)
    try:
        executable = Path(record["executable"]).resolve()
        cwd = record["cwd"]
        script = Path(cwd, tokens[1]).resolve()
        db_path = Path(cwd, tokens[3]).resolve()
        reports_root = Path(cwd, tokens[5]).resolve()
    except (IndexError, KeyError, TypeError, OSError, RuntimeError):
        return False
    expected = [
        str(executable),
        str(SCRIPT_PATH),
        "--db", record.get("db_path"),
        "--reports-root", record.get("reports_root"),
        "--source-id", record.get("source_id"),
        "--campaign-id", record.get("campaign_id"),
    ]
    canonical = [
        str(Path(tokens[0]).resolve()), str(script), tokens[2], str(db_path),
        tokens[4], str(reports_root), *tokens[6:],
    ]
    return all(isinstance(value, str) for value in expected) and canonical == expected


def _read_owned_record(instance: Path) -> tuple[dict[str, Any], int] | None:
    try:
        record = json.loads(instance.read_text(encoding="utf-8"))
        pid = int(record["pid"])
    except (OSError, ValueError, KeyError, TypeError, json.JSONDecodeError):
        return None
    return (record, pid) if _owned_command(record, _command_line(pid)) else None


def stop_owned_instance(instance: Path, *, terminate: Any = os.kill) -> bool:
    """Signal only a process proven by script path plus exact launch identity."""
    owned = _read_owned_record(instance)
    if owned is None:
        return False
    _, pid = owned
    terminate(pid, signal.SIGTERM)
    return True


def _parse(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="scripts/results_viewer.py")
    parser.add_argument("--db", required=True)
    parser.add_argument("--reports-root", required=True)
    parser.add_argument("--source-id", required=True)
    parser.add_argument("--campaign-id", required=True)
    parser.add_argument("--status", action="store_true")
    parser.add_argument("--stop", action="store_true")
    return parser.parse_args(argv)


def _record(args: argparse.Namespace, port: int) -> dict[str, object]:
    return {
        "pid": os.getpid(),
        "executable": str(Path(sys.executable).resolve()),
        "script": str(SCRIPT_PATH),
        "cwd": str(Path.cwd().resolve()),
        "db_path": str(Path(args.db).resolve()),
        "reports_root": str(Path(args.reports_root).resolve()),
        "source_id": args.source_id,
        "campaign_id": args.campaign_id,
        "url": f"http://127.0.0.1:{port}/",
    }


def _publish_when_ready(
    server: uvicorn.Server,
    instance: Path,
    args: argparse.Namespace,
    listener: socket.socket,
    thread: threading.Thread,
) -> int:
    while not server.started:
        if not thread.is_alive():
            return 2
        time.sleep(0.01)
    record = _record(args, listener.getsockname()[1])
    instance.write_text(json.dumps(record), encoding="utf-8")
    print(f"Results viewer ready: {record['url']}", flush=True)
    return 0


def main(argv: list[str] | None = None) -> int:
    args = _parse(argv)
    instance = _instance_path(args.source_id, args.campaign_id)
    if not args.status and not args.stop and _read_owned_record(instance) is not None:
        print(
            "refusing to replace a live isolated viewer for this source/campaign",
            file=sys.stderr,
        )
        return 3
    if args.status:
        owned = _read_owned_record(instance)
        print(json.dumps(owned[0]) if owned is not None else "no owned isolated viewer")
        return 0 if owned is not None else 2
    if args.stop:
        if not stop_owned_instance(instance):
            print("refusing to stop: no positively identified isolated viewer", file=sys.stderr)
            return 2
        print("stop signal sent to positively identified isolated viewer")
        return 0
    if not DIST.is_dir() or not (DIST / "index.html").is_file():
        print(
            f"frontend build is absent at {DIST}; run `cd frontend && npm run build`",
            file=sys.stderr,
        )
        return 2
    sys.path.insert(0, str(REPO_ROOT / "backend" / "src"))
    from rtb.api.results_viewer import ResultsViewerSettings, create_results_viewer

    listener = reserve_listener()
    app = create_results_viewer(
        ResultsViewerSettings(
            Path(args.db),
            Path(args.reports_root),
            args.source_id,
            args.campaign_id,
        ),
        frontend_dist=DIST,
    )
    server = uvicorn.Server(uvicorn.Config(app, log_level="warning"))
    thread = threading.Thread(target=server.run, kwargs={"sockets": [listener]})
    thread.start()
    published = _publish_when_ready(server, instance, args, listener, thread)
    if published != 0:
        listener.close()
        thread.join()
        return published
    try:
        thread.join()
    finally:
        listener.close()
        try:
            if _read_owned_record(instance) is not None:
                instance.unlink()
        except OSError:
            pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
