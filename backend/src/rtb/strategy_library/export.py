"""Read-only construction of portable, digest-checked strategy bundles."""
from __future__ import annotations

import hashlib
import json
import re
import stat
import subprocess
from pathlib import Path, PurePosixPath

from rtb.storage.errors import StorageError
from rtb.storage.strategy_library import StrategyLibraryArtifactStore


class ExportRefused(Exception):
    """A bundle cannot be safely exported without substitution or overwrite."""


_GIT_TIMEOUT_SECONDS = 20
_HISTORY_LIMIT = 500


def _git(cwd: Path, *args: str) -> bytes | None:
    try:
        completed = subprocess.run(
            ["git", "-C", str(cwd), *args], capture_output=True,
            timeout=_GIT_TIMEOUT_SECONDS, check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    return completed.stdout if completed.returncode == 0 else None


def _line_ending_forms(data: bytes) -> tuple[bytes, ...]:
    """The committed bytes and their LF/CRLF checkouts; the pinned digest picks one."""
    lf = data.replace(b"\r\n", b"\n")
    return (data, lf, lf.replace(b"\n", b"\r\n"))


def pinned_kernel_bytes(kernel_root: Path, name: str, sha256: str) -> bytes | None:
    """The exact kernel file bytes a version pinned, or None when none are available.

    The current file is tried first. A version published against an earlier kernel
    is recovered from the repository's own git history of that file; every
    candidate is accepted only if it hashes to the pinned digest, so no newer or
    approximated kernel can ever be substituted.
    """
    current = kernel_root / name
    try:
        data = current.read_bytes()
    except OSError:
        data = None
    if data is not None and hashlib.sha256(data).hexdigest() == sha256:
        return data
    top = _git(kernel_root, "rev-parse", "--show-toplevel")
    if top is None:
        return None
    repository = Path(top.decode().strip()).resolve()
    try:
        relative = current.resolve().relative_to(repository).as_posix()
    except ValueError:
        return None
    log = _git(repository, "log", f"-n{_HISTORY_LIMIT}", "--format=%H", "--", relative)
    for commit in (log or b"").decode().split():
        blob = _git(repository, "show", f"{commit}:{relative}")
        if blob is None:
            continue
        for candidate in _line_ending_forms(blob):
            if hashlib.sha256(candidate).hexdigest() == sha256:
                return candidate
    return None


def build_bundle(service, library_strategy_id: str, version_id: str) -> dict[str, bytes]:
    source = service.resolve_source(version_id, library_strategy_id=library_strategy_id)
    detail = service.get_version(version_id, library_strategy_id=library_strategy_id)
    version = detail.version
    try:
        store = StrategyLibraryArtifactStore(service.artifact_root)
        data = store.verify_source(version.source_sha256)
    except (StorageError, OSError) as exc:
        raise ExportRefused('retained source missing or digest mismatch') from exc
    name = source.strategy.name if source.strategy is not None else library_strategy_id
    slug = re.sub(r'[^A-Za-z0-9]+', '-', name).strip('-')
    slug = slug or re.sub(r'[^A-Za-z0-9]+', '-', library_strategy_id).strip('-') or 'expert'
    result = {f'MQL5/Experts/{slug}.mq5': data}
    root = service.kernel_root.resolve()
    for dep in version.dependencies.dependencies:
        path = PurePosixPath(dep.path)
        if len(path.parts) != 3 or path.parts[:2] != ('Include', 'RTB'):
            raise ExportRefused(f'invalid dependency {dep.path}')
        if (root / path.name).resolve().parent != root:
            raise ExportRefused(f'invalid dependency {dep.path}')
        content = pinned_kernel_bytes(root, path.name, dep.sha256)
        if content is None:
            raise ExportRefused(
                f'pinned dependency unavailable: {path.name} (no current or historical '
                'kernel bytes match its digest)'
            )
        result['MQL5/' + dep.path] = content
    inputs = json.dumps(version.to_document()['supported_inputs'], indent=2, ensure_ascii=True)
    readme = (f'# Strategy export\n\nVersion: {version_id}\n\nManifest SHA-256: '
              f'{version.manifest_sha256}\n\nSource SHA-256: {version.source_sha256}\n\n'
              f'Kernel version: {version.dependencies.kernel_version}\n\n'
              f'## Supported inputs\n\n```json\n{inputs}\n```\n\n'
              'Copy MQL5/ into the MT5 terminal data folder, then open and compile the '
              'Expert in MetaEditor. A library version is technical qualification, '
              'not market or live approval.\n')
    result['README.md'] = readme.encode('utf-8')
    return result


def write_bundle(target: Path, bundle: dict[str, bytes], *, dry_run: bool = False) -> str:
    """Preflight all files, never overwrite, and create missing files exclusively."""
    target = Path(target)
    missing = []
    try:
        resolved_target = target.resolve()
        for name, data in bundle.items():
            if '\\' in name:
                raise ExportRefused(f'invalid export path: {name}')
            parts = PurePosixPath(name).parts
            path = target.joinpath(*parts)
            resolved_path = path.resolve()
            if (not resolved_path.is_relative_to(resolved_target)
                    or resolved_path == resolved_target):
                raise ExportRefused(f'file outside export target: {name}')
            current = target
            for part in (None, *parts):
                if part is not None:
                    current = current / part
                try:
                    info = current.lstat()
                except FileNotFoundError:
                    continue
                if stat.S_ISLNK(info.st_mode) or (
                    getattr(info, 'st_file_attributes', 0)
                    & getattr(stat, 'FILE_ATTRIBUTE_REPARSE_POINT', 0x400)
                ):
                    raise ExportRefused(f'link in export path: {name}')
            if path.exists():
                if not path.is_file() or path.read_bytes() != data:
                    raise ExportRefused(f'existing file differs: {name}')
            else:
                missing.append((path, data))
    except OSError as exc:
        raise ExportRefused('cannot preflight export paths') from exc
    if not missing:
        return 'unchanged'
    if not dry_run:
        for path, data in missing:
            path.parent.mkdir(parents=True, exist_ok=True)
            try:
                with path.open('xb') as stream:
                    stream.write(data)
            except FileExistsError as exc:
                raise ExportRefused(f'existing file appeared: {path.name}') from exc
    return 'exported'
