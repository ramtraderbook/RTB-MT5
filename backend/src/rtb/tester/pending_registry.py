"""One-use FILE_COMMON genesis under captured native root custody.

This is cooperative local custody, not OS isolation. Same-user and privileged
machine actors are trusted; path snapshots cannot eliminate filesystem races.
Exclusive issuance is consumed before shared allocation. Never repair, reset,
remove or replay a partial issuance. fsync/readback is not power-loss proof.
Future K2b must compare the actual native common root before FILE_COMMON access;
its mutable intent records and decimal-string tickets are not implemented here.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import stat
from collections.abc import Callable
from dataclasses import dataclass
from enum import Enum, auto
from pathlib import Path

from rtb.tester.errors import BacktestError
from rtb.tester.profile import TesterExecutionProfile


class PendingRegistryRefusal(BacktestError):
    """Captured custody or one-use issuance is unavailable/uncertain."""


class _OwnerPolicy(Enum):
    CURRENT_USER = auto()
    CAPTURED_ANCHOR = auto()


def _observe_custody(
    path: Path, *, owner_policy: _OwnerPolicy = _OwnerPolicy.CURRENT_USER,
) -> None:
    """Read-only Windows owner/DACL observation; no ACL or ownership mutation.

    Ignore inherit-only rules for this object, but independently inspect every
    newly created child. Creator-owner/unknown active ACEs fail closed. Mutation
    bits deliberately exclude READ_CONTROL and SYNCHRONIZE (generic-write's
    non-mutating companions). SYSTEM/Administrators remain trusted OS actors.
    """
    if os.name != "nt":
        raise PendingRegistryRefusal("Windows custody observation unavailable")
    try:
        import win32api
        import win32security

        token = win32security.OpenProcessToken(
            win32api.GetCurrentProcess(), win32security.TOKEN_QUERY
        )
        try:
            user = win32security.GetTokenInformation(token, win32security.TokenUser)[0]
        finally:
            token.Close()
        sd = win32security.GetNamedSecurityInfo(
            str(path), win32security.SE_FILE_OBJECT,
            win32security.OWNER_SECURITY_INFORMATION | win32security.DACL_SECURITY_INFORMATION,
        )
        owner = sd.GetSecurityDescriptorOwner()
        stringify = win32security.ConvertSidToStringSid
        allowed = {stringify(user), "S-1-5-18", "S-1-5-32-544"}
        if owner is None or not (
            stringify(owner) == stringify(user)
            or (owner_policy is _OwnerPolicy.CAPTURED_ANCHOR
                and stringify(owner) == "S-1-5-32-544")
        ):
            raise PendingRegistryRefusal("pending object is not current-user owned")
        dacl = sd.GetSecurityDescriptorDacl()
        if dacl is None:
            raise PendingRegistryRefusal("null pending DACL")
        _validate_aces(
            [dacl.GetAce(index) for index in range(dacl.GetAceCount())], allowed, stringify,
        )
    except PendingRegistryRefusal:
        raise
    except Exception as exc:
        raise PendingRegistryRefusal("pending ACL observation unavailable") from exc


def _validate_aces(aces, allowed: set[str], stringify) -> None:
    """Conservative active ACE policy, independently exercised without native I/O."""
    mutation = 0x2 | 0x4 | 0x10 | 0x40 | 0x100 | 0x10000 | 0x40000 | 0x80000
    mutation |= 0x10000000 | 0x40000000  # GENERIC_ALL / GENERIC_WRITE
    for ace in aces:
        (kind, flags), mask, *principals = ace
        if kind not in (0, 1) or len(principals) != 1:
            raise PendingRegistryRefusal("unrecognized pending ACL authority")
        if flags & 0x08:  # INHERIT_ONLY: actual child gets its own readback
            continue
        if kind == 0 and mask & mutation and stringify(principals[0]) not in allowed:
            raise PendingRegistryRefusal("foreign writable pending principal")


def _identity(
    path: Path, *, directory: bool, owner_policy: _OwnerPolicy = _OwnerPolicy.CURRENT_USER,
) -> tuple[int, int, int]:
    """Inspect all ancestors for aliases; custody applies only to mutable objects."""
    if not path.is_absolute() or os.path.normcase(str(path)) != os.path.normcase(
        os.path.realpath(path)
    ):
        raise PendingRegistryRefusal("pending path is relative or aliased")
    for component in (*reversed(path.parents), path):
        info = component.lstat()
        if stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & 0x400:
            raise PendingRegistryRefusal("pending path contains a reparse/symlink component")
    info = path.lstat()
    if (directory != stat.S_ISDIR(info.st_mode)
            or (not directory and not stat.S_ISREG(info.st_mode))):
        raise PendingRegistryRefusal("pending object has invalid type")
    if info.st_ino == 0 or (not directory and info.st_nlink != 1):
        raise PendingRegistryRefusal("pending object has invalid identity/link count")
    _observe_custody(path, owner_policy=owner_policy)
    return info.st_dev, info.st_ino, info.st_nlink


def _exclusive(path: Path, payload: bytes) -> tuple[int, int, int]:
    # Exclusive creation is the authority, not an exists() check. A failed write
    # retains the partial object as consumed/uncertain. Never unlink on failure.
    with path.open("xb") as stream:
        before = _identity(path, directory=False)
        stream.write(payload)
        stream.flush()
        os.fsync(stream.fileno())
        if _identity(path, directory=False) != before:
            raise PendingRegistryRefusal("pending file identity changed during write")
    if _identity(path, directory=False) != before or path.read_bytes() != payload:
        raise PendingRegistryRefusal("pending independent readback disagrees")
    if _identity(path, directory=False) != before:
        raise PendingRegistryRefusal("pending identity changed during readback")
    return before


@dataclass(frozen=True, slots=True, init=False)
class PendingRegistryAuthority:
    """Construct only through a validated captured profile, never a raw root."""
    root: Path
    profile_sha256: str
    _root_identity: tuple[int, int, int]
    _files_identity: tuple[int, int, int]

    def __init__(self) -> None:
        raise PendingRegistryRefusal("construct pending custody through from_profile only")

    @classmethod
    def from_profile(cls, profile: TesterExecutionProfile) -> PendingRegistryAuthority | None:
        if not isinstance(profile, TesterExecutionProfile):
            raise PendingRegistryRefusal("pending authority requires a typed captured profile")
        if profile.commondata_path is None:
            return None
        try:
            root = Path(profile.commondata_path)
            authority = object.__new__(cls)
            object.__setattr__(authority, "root", root)
            object.__setattr__(authority, "profile_sha256", profile.canonical_sha256())
            object.__setattr__(authority, "_root_identity", authority._anchor_identity(root))
            object.__setattr__(
                authority, "_files_identity", authority._anchor_identity(root / "Files"),
            )
            return authority
        except (OSError, ValueError) as exc:
            raise PendingRegistryRefusal("captured pending root unavailable") from exc

    def _anchor_identity(self, path: Path) -> tuple[int, int, int]:
        """Only the two exact captured environmental directories may trust Admin ownership."""
        if path not in (self.root, self.root / "Files"):
            raise PendingRegistryRefusal("pending anchor is not a captured directory")
        return _identity(path, directory=True, owner_policy=_OwnerPolicy.CAPTURED_ANCHOR)

    def require_profile(self, profile: TesterExecutionProfile) -> None:
        if (profile.canonical_sha256() != self.profile_sha256
                or Path(profile.commondata_path or "") != self.root):
            raise PendingRegistryRefusal("pending authority/profile conflict")
        self.recheck()

    def recheck(self) -> None:
        try:
            if (self._anchor_identity(self.root) != self._root_identity
                    or self._anchor_identity(self.root / "Files") != self._files_identity):
                raise PendingRegistryRefusal("captured pending root identity changed")
        except OSError as exc:
            raise PendingRegistryRefusal("captured pending root disappeared") from exc

    def provision(self, namespace: str, job_dir: Path) -> Path:
        journal, _ = self._provision(namespace, job_dir, limit=False)
        return journal

    def arm_limit_completion(self, namespace: str, job_dir: Path) -> Callable[[], None]:
        """Issue and arm a completion verifier against the same journal identity."""
        _, verify = self._provision(namespace, job_dir, limit=True)
        if verify is None:
            raise PendingRegistryRefusal("LIMIT completion proof was not armed")
        return verify

    def _provision(
        self, namespace: str, job_dir: Path, *, limit: bool,
    ) -> tuple[Path, Callable[[], None] | None]:
        """Issue one EMPTY journal, externally anchored to its existing job.

        Namespace already binds exact emitted program/ordinary inputs, effective
        config, resolved job and binary digest. Receipt duplicates root/profile/job
        and expected journal digest; custody plus exclusive job receipt anchors the
        readback, not an untrusted checksum embedded in mutable journal records.
        Wholesale deletion by trusted local actors cannot be detected here.
        """
        if not isinstance(namespace, str) or re.fullmatch("[0-9a-f]{64}", namespace) is None:
            raise PendingRegistryRefusal("invalid pending namespace")
        self.recheck()
        try:
            if job_dir.is_relative_to(self.root):
                raise PendingRegistryRefusal("pending issuance receipt must be outside common root")
            job_identity = _identity(job_dir, directory=True)
            files = self.root / "Files"
            parent = files / "RTBPending" / "v1"
            journal_dir = parent / namespace
            receipt = job_dir / "pending-registry-issued.json"
            if (receipt.exists() or receipt.is_symlink()
                    or journal_dir.exists() or journal_dir.is_symlink()):
                raise PendingRegistryRefusal("pending issuance already exists or is uncertain")
            existing = {}
            for component in (files / "RTBPending", parent):
                if component.exists() or component.is_symlink():
                    existing[component] = _identity(component, directory=True)
            header = f"RTB_PENDING_V1|{namespace}|{self.profile_sha256}\r\n".encode("ascii")
            payload = json.dumps({
                "schema_version": 1, "namespace": namespace, "root": str(self.root),
                "profile_sha256": self.profile_sha256, "job": str(job_dir),
                "journal_sha256": hashlib.sha256(header).hexdigest(),
            }, sort_keys=True, separators=(",", ":")).encode("ascii")
            self.recheck()
            _exclusive(receipt, payload)  # consume capacity FIRST, including interruption
            receipt_identity = _identity(receipt, directory=False)
            self.recheck()
            for component in (files / "RTBPending", parent, journal_dir):
                self.recheck()
                for path, identity in existing.items():
                    if _identity(path, directory=True) != identity:
                        raise PendingRegistryRefusal("pending subtree identity changed")
                if component not in existing:
                    component.mkdir()  # no exist_ok: concurrent creator is a refusal
                    existing[component] = _identity(component, directory=True)
                self.recheck()
            journal = journal_dir / "journal"
            for path, identity in existing.items():
                if _identity(path, directory=True) != identity:
                    raise PendingRegistryRefusal("pending subtree changed before genesis")
            journal_identity = _exclusive(journal, header)
            self.recheck()
            for path, identity in existing.items():
                if _identity(path, directory=True) != identity:
                    raise PendingRegistryRefusal("pending subtree changed after genesis")
            if (_identity(job_dir, directory=True) != job_identity
                    or _identity(receipt, directory=False) != receipt_identity
                    or receipt.read_bytes() != payload
                    or _identity(receipt, directory=False) != receipt_identity):
                raise PendingRegistryRefusal("external pending receipt changed")
            self.recheck()
            verify = self._capture_limit_completion(
                namespace, journal, journal_identity, existing,
            ) if limit else None
            return journal, verify
        except (OSError, ValueError) as exc:
            raise PendingRegistryRefusal(
                "pending issuance refused; partial state is consumed",
            ) from exc

    def _capture_limit_completion(
        self, namespace: str, journal: Path, journal_identity: tuple[int, int, int],
        directories: dict[Path, tuple[int, int, int]],
    ) -> Callable[[], None]:
        """Bind the report guard to this provisioned journal before dispatch.

        A completion seal is a cooperative statement of the audited kernel,
        not a signature or protection against trusted same-user actors.
        """
        marker = journal.with_name("limit-completion")
        header = f"RTB_PENDING_V1|{namespace}|{self.profile_sha256}\r\n".encode("ascii")
        prefix = f"RTB_LIMIT_COMPLETE_V1|{namespace}|{self.profile_sha256}|".encode("ascii")
        proof_size = len(prefix) + 64 + 2

        def recheck() -> None:
            self.recheck()
            if (any(_identity(path, directory=True) != identity
                    for path, identity in directories.items())
                    or _identity(journal, directory=False) != journal_identity):
                raise PendingRegistryRefusal("LIMIT completion proof custody changed")

        recheck()
        with journal.open("rb") as stream:
            if stream.read(len(header) + 1) != header:
                raise PendingRegistryRefusal("LIMIT completion proof requires empty genesis")
        if marker.exists() or marker.is_symlink():
            raise PendingRegistryRefusal("LIMIT completion proof exists before dispatch")
        recheck()

        def validate() -> None:
            try:
                recheck()
                marker_identity = _identity(marker, directory=False)
                with marker.open("rb") as stream:
                    proof = stream.read(proof_size + 1)
                digest = hashlib.sha256()
                remaining = (128 * 1024 * 1024) - len(header)
                with journal.open("rb") as stream:
                    if stream.read(len(header)) != header:
                        raise PendingRegistryRefusal("LIMIT completion proof has foreign genesis")
                    digest.update(header)
                    while block := stream.read(min(1024 * 1024, remaining + 1)):
                        remaining -= len(block)
                        if remaining < 0:
                            raise PendingRegistryRefusal(
                                "LIMIT completion proof journal exceeds bound"
                            )
                        digest.update(block)
                recheck()
                if (_identity(marker, directory=False) != marker_identity
                        or proof != prefix + digest.hexdigest().encode("ascii") + b"\r\n"):
                    raise PendingRegistryRefusal(
                        "LIMIT completion proof does not match the final journal"
                    )
            except OSError as exc:
                raise PendingRegistryRefusal(
                    "LIMIT completion proof missing or unreadable"
                ) from exc

        return validate
