"""Portable, cooperative session safeguards shared by Pi launchers.

This module intentionally does not claim OS isolation.  It discovers the checkout
from its checked-in launcher, serializes cooperative sessions, and passes only
the small environment contract consumed by the Pi extension and backend.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path


class BoundaryError(RuntimeError):
    """The portable session request is invalid or overlaps another session."""


@dataclass(slots=True)
class SessionLock:
    handle: object
    path: Path


def require_isolated_interpreter() -> None:
    """Keep Python startup-path hygiene; this is not an OS security boundary."""
    if not sys.flags.isolated:
        raise BoundaryError("launcher must run under Python isolated mode (-I)")


def repository_root(launcher: Path) -> Path:
    """Discover a relocated checkout from ``scripts/<launcher>`` itself."""
    root = launcher.resolve().parent.parent
    if not (root / "scripts").is_dir():
        raise BoundaryError(f"cannot discover repository from launcher: {launcher}")
    return root


def canonical_path(value: Path, *, root: Path) -> Path:
    candidate = value if value.is_absolute() else root / value
    try:
        return candidate.resolve(strict=False)
    except OSError as error:
        raise BoundaryError(f"cannot resolve path {value}: {error}") from error


def require_scope(value: Path, *, root: Path) -> Path:
    candidate = canonical_path(value, root=root)
    try:
        candidate.relative_to(root)
    except ValueError as error:
        raise BoundaryError(f"scope escapes repository: {value}") from error
    return candidate


def _shared_git_directory(root: Path) -> Path:
    """Keep ordinary checkouts unchanged; ask Git to resolve linked metadata."""
    metadata = root / ".git"
    if metadata.is_dir():
        return metadata
    if not metadata.is_file():
        raise BoundaryError(f"repository lacks lock directory: {metadata}")
    try:
        # Do not parse a gitfile or inherit selectors for another repository.
        result = subprocess.run(
            ["git", "-C", str(root), "rev-parse", "--path-format=absolute",
             "--git-common-dir", "--show-toplevel"],
            env={k: v for k, v in os.environ.items() if not k.startswith("GIT_")},
            capture_output=True, encoding="utf-8", check=False, timeout=10,
        )
        paths = result.stdout.splitlines()
        if result.returncode != 0 or len(paths) != 2:
            raise BoundaryError("cannot resolve shared Git lock directory")
        common, checkout = (Path(value) for value in paths)
        if not common.is_absolute() or not checkout.is_absolute():
            raise BoundaryError("Git returned non-absolute repository metadata")
        common = common.resolve(strict=True)
        if checkout.resolve(strict=True) != root.resolve(strict=True):
            raise BoundaryError("Git metadata identifies another checkout")
        if not common.is_dir() or not (common / "HEAD").is_file():
            raise BoundaryError("shared Git lock directory is incomplete")
        return common
    except (OSError, UnicodeError, subprocess.SubprocessError) as error:
        raise BoundaryError("cannot resolve shared Git lock directory") from error


def acquire_session_lock(root: Path) -> SessionLock:
    """Exclude research/maintenance across sibling worktrees for child lifetime."""
    path = _shared_git_directory(root) / "rtb-research-maintenance.lock"
    handle = path.open("a+b")
    try:
        if os.name == "nt":
            import msvcrt

            handle.seek(0)
            if handle.tell() == 0:
                handle.write(b"0")
                handle.flush()
            handle.seek(0)
            try:
                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            except OSError as error:
                raise BoundaryError("another research or maintenance session is active") from error
        else:
            import fcntl

            try:
                fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError as error:
                raise BoundaryError("another research or maintenance session is active") from error
    except BaseException:
        handle.close()
        raise
    return SessionLock(handle=handle, path=path)


def release_session_lock(lock: SessionLock) -> None:
    try:
        if os.name == "nt":
            import msvcrt

            lock.handle.seek(0)
            msvcrt.locking(lock.handle.fileno(), msvcrt.LK_UNLCK, 1)
        else:
            import fcntl

            fcntl.flock(lock.handle.fileno(), fcntl.LOCK_UN)
    finally:
        lock.handle.close()


def _which_pi(value: str) -> Path | None:
    """Resolve a command name or an explicit Windows npm-shim path."""
    resolved = shutil.which(value)
    if resolved is not None:
        return Path(resolved)

    explicit = Path(value)
    if explicit.is_file():
        return explicit
    if os.name == "nt" and explicit.suffix == "":
        for suffix in (".cmd", ".bat"):
            candidate = explicit.with_suffix(suffix)
            if candidate.is_file():
                return candidate
    return None


def _npm_pi_command(shim: Path) -> list[str]:
    """Unwrap the supported npm Pi shim without invoking a command processor."""
    entrypoint = (
        shim.parent
        / "node_modules"
        / "@earendil-works"
        / "pi-coding-agent"
        / "dist"
        / "bundle"
        / "cli.js"
    )
    if not entrypoint.is_file():
        raise BoundaryError(f"Pi npm package entrypoint cannot be resolved from {shim}")

    sibling_node = shim.parent / "node.exe"
    node = sibling_node if sibling_node.is_file() else _which_pi("node")
    if node is None or node.suffix.lower() in {".cmd", ".bat"}:
        raise BoundaryError(f"Node runtime cannot be resolved for Pi npm shim: {shim}")
    return [str(node), str(entrypoint)]


def _resolve_pi(executable: str | None) -> list[str]:
    requested = executable or "pi"
    resolved = _which_pi(requested)
    if resolved is None:
        raise BoundaryError(f"Pi command cannot be resolved: {requested}")
    if os.name == "nt" and resolved.suffix.lower() in {".cmd", ".bat"}:
        return _npm_pi_command(resolved)
    return [str(resolved)]


def pi_command(root: Path, executable: str | None, arguments: list[str]) -> list[str]:
    return [
        *_resolve_pi(executable),
        "-e",
        str(root / ".pi" / "extensions" / "rtb-boundary.ts"),
        *arguments,
    ]


def inherited_environment(values: dict[str, str]) -> dict[str, str]:
    """Pass only production-consumed RTB overrides; keep ordinary host env intact."""
    environment = dict(os.environ)
    for key in tuple(environment):
        if key.startswith("RTB_MAINTENANCE_") or key == "RTB_SESSION_BOUNDARY":
            environment.pop(key, None)
    environment.update(values)
    return environment


def run_child(command: list[str], *, root: Path, environment: dict[str, str]) -> int:
    return subprocess.run(command, cwd=root, env=environment, check=False).returncode
