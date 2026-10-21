"""Custody tests allocate only synthetic temporary common directories."""
from dataclasses import replace

import pytest

from rtb.tester import pending_registry as registry
from tests.test_professional_evidence import _profile


@pytest.fixture
def authority(tmp_path, monkeypatch):
    root = tmp_path / "common"
    (root / "Files").mkdir(parents=True)
    monkeypatch.setattr(registry, "_observe_custody", lambda path, **_policy: None)
    profile = replace(_profile(), commondata_path=str(root))
    return registry.PendingRegistryAuthority.from_profile(profile), root, profile


@pytest.mark.parametrize("principal", ["user", "S-1-5-18", "S-1-5-32-544"])
def test_trusted_mutation_principals(principal):
    registry._validate_aces([((0, 0), 0x40000000, principal)],
                            {"user", "S-1-5-18", "S-1-5-32-544"}, str)


@pytest.mark.parametrize("mask", [2, 4, 16, 64, 256, 0x10000, 0x40000, 0x80000,
                                  0x10000000, 0x40000000])
def test_foreign_active_mutation_refused(mask):
    with pytest.raises(registry.PendingRegistryRefusal):
        registry._validate_aces([((0, 0), mask, "foreign")], {"user"}, str)


def test_read_control_and_synchronize_are_not_mutation():
    registry._validate_aces([((0, 0), 0x120089, "foreign")], {"user"}, str)


def test_inherit_only_creator_owner_is_checked_on_actual_child():
    registry._validate_aces([((0, 8), 2, "creator-owner")], {"user"}, str)
    with pytest.raises(registry.PendingRegistryRefusal):
        registry._validate_aces([((0, 0), 2, "creator-owner")], {"user"}, str)
    with pytest.raises(registry.PendingRegistryRefusal):
        registry._validate_aces([((5, 0), 2, "foreign")], {"user"}, str)


def test_interruption_consumes_external_receipt(authority, tmp_path, monkeypatch):
    custody, _, _ = authority
    job = tmp_path / "job"
    job.mkdir()
    write = registry._exclusive
    def interrupted(path, payload):
        if path.name == "journal":
            raise OSError("synthetic interruption")
        write(path, payload)
    monkeypatch.setattr(registry, "_exclusive", interrupted)
    with pytest.raises(registry.PendingRegistryRefusal):
        custody.provision("a" * 64, job)
    assert (job / "pending-registry-issued.json").is_file()
    monkeypatch.setattr(registry, "_exclusive", write)
    with pytest.raises(registry.PendingRegistryRefusal):
        custody.provision("a" * 64, job)


def test_readback_corruption_consumes_state(authority, tmp_path, monkeypatch):
    custody, _, _ = authority
    job = tmp_path / "job"
    job.mkdir()
    read = type(job).read_bytes
    def corrupt(path):
        return b"foreign" if path.name == "journal" else read(path)
    monkeypatch.setattr(type(job), "read_bytes", corrupt)
    with pytest.raises(registry.PendingRegistryRefusal):
        custody.provision("a" * 64, job)
    assert (job / "pending-registry-issued.json").is_file()


@pytest.fixture
def native_security(monkeypatch):
    import sys
    from types import SimpleNamespace

    state = {"owner": "user", "aces": [], "null_dacl": False}
    token = SimpleNamespace(Close=lambda: None)
    dacl = SimpleNamespace(
        GetAceCount=lambda: len(state["aces"]),
        GetAce=lambda index: state["aces"][index],
    )
    descriptor = SimpleNamespace(
        GetSecurityDescriptorOwner=lambda: state["owner"],
        GetSecurityDescriptorDacl=lambda: None if state["null_dacl"] else dacl,
    )
    security = SimpleNamespace(
        TOKEN_QUERY=1, TokenUser=1, SE_FILE_OBJECT=1,
        OWNER_SECURITY_INFORMATION=1, DACL_SECURITY_INFORMATION=4,
        OpenProcessToken=lambda *_args: token,
        GetTokenInformation=lambda *_args: ("user", 0),
        GetNamedSecurityInfo=lambda *_args: descriptor,
        ConvertSidToStringSid=str,
    )
    monkeypatch.setitem(sys.modules, "win32api", SimpleNamespace(GetCurrentProcess=lambda: 1))
    monkeypatch.setitem(sys.modules, "win32security", security)
    return state


@pytest.mark.parametrize("owner", ["user", "S-1-5-32-544", "S-1-5-18", "foreign", None])
@pytest.mark.parametrize("anchor", [False, True])
def test_owner_policy_matrix(tmp_path, native_security, owner, anchor):
    native_security["owner"] = owner
    policy = (registry._OwnerPolicy.CAPTURED_ANCHOR if anchor
              else registry._OwnerPolicy.CURRENT_USER)
    if owner == "user" or (anchor and owner == "S-1-5-32-544"):
        registry._observe_custody(tmp_path, owner_policy=policy)
    else:
        with pytest.raises(registry.PendingRegistryRefusal, match="not current-user owned"):
            registry._observe_custody(tmp_path, owner_policy=policy)


@pytest.mark.parametrize("owner,dacl", [("foreign", []), ("user", None)])
def test_native_observer_rejects_foreign_owner_and_null_dacl(
    tmp_path, monkeypatch, owner, dacl,
):
    import sys
    from types import SimpleNamespace

    token = SimpleNamespace(Close=lambda: None)
    descriptor = SimpleNamespace(
        GetSecurityDescriptorOwner=lambda: owner,
        GetSecurityDescriptorDacl=lambda: dacl,
    )
    security = SimpleNamespace(
        TOKEN_QUERY=1, TokenUser=1, SE_FILE_OBJECT=1,
        OWNER_SECURITY_INFORMATION=1, DACL_SECURITY_INFORMATION=4,
        OpenProcessToken=lambda *_args: token,
        GetTokenInformation=lambda *_args: ("user", 0),
        GetNamedSecurityInfo=lambda *_args: descriptor,
        ConvertSidToStringSid=str,
    )
    monkeypatch.setitem(sys.modules, "win32api", SimpleNamespace(GetCurrentProcess=lambda: 1))
    monkeypatch.setitem(sys.modules, "win32security", security)
    with pytest.raises(registry.PendingRegistryRefusal):
        registry._observe_custody(tmp_path)


@pytest.mark.parametrize("failure", ["null_dacl", "foreign_ace", "unknown_ace"])
def test_admin_anchor_still_checks_dacl(tmp_path, native_security, failure):
    native_security["owner"] = "S-1-5-32-544"
    native_security["null_dacl"] = failure == "null_dacl"
    native_security["aces"] = (
        [((0, 0), 2, "foreign")] if failure == "foreign_ace"
        else [((5, 0), 2, "user")] if failure == "unknown_ace" else []
    )
    with pytest.raises(registry.PendingRegistryRefusal):
        registry._observe_custody(tmp_path, owner_policy=registry._OwnerPolicy.CAPTURED_ANCHOR)


def test_admin_anchors_and_fresh_owner_rechecks(tmp_path, native_security):
    root = tmp_path / "common"
    (root / "Files").mkdir(parents=True)
    native_security["owner"] = "S-1-5-32-544"
    custody = registry.PendingRegistryAuthority.from_profile(
        replace(_profile(), commondata_path=str(root))
    )
    custody.recheck()
    native_security["owner"] = "foreign"
    job = tmp_path / "job"
    job.mkdir()
    with pytest.raises(registry.PendingRegistryRefusal, match="not current-user owned"):
        custody.provision("a" * 64, job)
    assert list(job.iterdir()) == []
    assert not (root / "Files" / "RTBPending").exists()


@pytest.mark.parametrize("target", [
    "job", "RTBPending", "v1", "namespace", "pending-registry-issued.json", "journal", None,
])
def test_private_admin_owner_refused(tmp_path, native_security, monkeypatch, target):
    root = tmp_path / "common"
    files = root / "Files"
    files.mkdir(parents=True)
    job = tmp_path / "job"
    job.mkdir()
    namespace = "a" * 64
    paths = {
        "job": job, "RTBPending": files / "RTBPending",
        "v1": files / "RTBPending" / "v1",
        "namespace": files / "RTBPending" / "v1" / namespace,
        "pending-registry-issued.json": job / "pending-registry-issued.json",
        "journal": files / "RTBPending" / "v1" / namespace / "journal",
    }
    # Every read classifies the exact object afresh, not a cached inode verdict.
    original = registry._observe_custody
    def observe(path, *, owner_policy=registry._OwnerPolicy.CURRENT_USER):
        anchor = path in (root, files)
        assert (owner_policy is registry._OwnerPolicy.CAPTURED_ANCHOR) == anchor
        native_security["owner"] = (
            "S-1-5-32-544" if anchor or path == paths.get(target) else "user"
        )
        original(path, owner_policy=owner_policy)
    monkeypatch.setattr(registry, "_observe_custody", observe)
    custody = registry.PendingRegistryAuthority.from_profile(
        replace(_profile(), commondata_path=str(root))
    )
    if target is None:
        assert custody.provision(namespace, job).read_bytes().startswith(b"RTB_PENDING_V1|")
    else:
        with pytest.raises(registry.PendingRegistryRefusal, match="not current-user owned"):
            custody.provision(namespace, job)
    receipt = job / "pending-registry-issued.json"
    assert receipt.exists() == (target not in ("job",))
    if target == "job":
        assert not paths["RTBPending"].exists()


@pytest.mark.parametrize("kind", ["reparse", "symlink"])
def test_anchor_alias_guards_unchanged(authority, monkeypatch, kind):
    import stat
    from types import SimpleNamespace

    custody, root, _ = authority
    original = type(root).lstat
    def lstat(path):
        if path == root:
            return SimpleNamespace(
                st_mode=stat.S_IFLNK if kind == "symlink" else stat.S_IFDIR,
                st_file_attributes=0x400 if kind == "reparse" else 0,
            )
        return original(path)
    monkeypatch.setattr(type(root), "lstat", lstat)
    with pytest.raises(registry.PendingRegistryRefusal):
        custody.recheck()


@pytest.mark.parametrize("relative", ["Files/child", "other/Files", "Files/../Files", "file"])
def test_anchor_helper_rejects_nonanchors(authority, relative):
    custody, root, _ = authority
    with pytest.raises(registry.PendingRegistryRefusal, match="not a captured directory"):
        custody._anchor_identity(root / relative)


def test_receipt_cannot_live_in_shared_common_root(authority):
    custody, root, _ = authority
    with pytest.raises(registry.PendingRegistryRefusal):
        custody.provision("a" * 64, root / "Files")
    assert list((root / "Files").iterdir()) == []


def test_absent_root_preserves_legacy():
    assert registry.PendingRegistryAuthority.from_profile(_profile()) is None


def test_genesis_wire_receipt_and_one_use(authority, tmp_path):
    custody, root, profile = authority
    job = tmp_path / "job"
    job.mkdir()
    namespace = "a" * 64
    journal = custody.provision(namespace, job)
    assert journal == root / "Files" / "RTBPending" / "v1" / namespace / "journal"
    assert journal.read_bytes() == (
        f"RTB_PENDING_V1|{namespace}|{profile.canonical_sha256()}\r\n".encode("ascii")
    )
    assert (job / "pending-registry-issued.json").is_file()
    with pytest.raises(registry.PendingRegistryRefusal):
        custody.provision(namespace, job)


@pytest.mark.parametrize("state", ["foreign", "lost", "corrupt"])
def test_restart_never_reissues(authority, tmp_path, state):
    custody, root, _ = authority
    job = tmp_path / "job"
    job.mkdir()
    namespace = "a" * 64
    if state == "foreign":
        (root / "Files" / "RTBPending" / "v1" / namespace).mkdir(parents=True)
    else:
        journal = custody.provision(namespace, job)
        if state == "lost":
            journal.rename(journal.with_name("lost"))
        else:
            journal.write_bytes(b"corrupt")
    with pytest.raises(registry.PendingRegistryRefusal):
        custody.provision(namespace, job)


def test_different_namespace_is_independent(authority, tmp_path):
    custody, _, _ = authority
    for name in ("a", "b"):
        job = tmp_path / name
        job.mkdir()
        custody.provision(name * 64, job)


@pytest.mark.parametrize("namespace", ["", "a" * 63, "A" * 64, "../foreign"])
def test_invalid_namespace_has_no_side_effect(authority, tmp_path, namespace):
    custody, root, _ = authority
    job = tmp_path / "job"
    job.mkdir()
    with pytest.raises(registry.PendingRegistryRefusal):
        custody.provision(namespace, job)
    assert not (root / "Files" / "RTBPending").exists()
    assert list(job.iterdir()) == []


def test_inherited_unsafe_child_refuses_without_repair(authority, tmp_path, monkeypatch):
    custody, root, _ = authority
    job = tmp_path / "job"
    job.mkdir()
    def child_custody(path, **_policy):
        if path.name == "journal":
            raise registry.PendingRegistryRefusal("unsafe inherited child ACL")
    monkeypatch.setattr(registry, "_observe_custody", child_custody)
    with pytest.raises(registry.PendingRegistryRefusal):
        custody.provision("a" * 64, job)
    assert (job / "pending-registry-issued.json").is_file()
    assert (root / "Files" / "RTBPending" / "v1" / ("a" * 64) / "journal").exists()


def test_hardlinked_file_identity_refuses(authority, tmp_path):
    import os

    path = tmp_path / "file"
    path.write_bytes(b"foreign")
    os.link(path, tmp_path / "alias")
    with pytest.raises(registry.PendingRegistryRefusal):
        registry._identity(path, directory=False)


def test_changed_root_identity_refuses(authority, tmp_path):
    custody, root, _ = authority
    root.rename(root.with_name("old"))
    (root / "Files").mkdir(parents=True)
    job = tmp_path / "job"
    job.mkdir()
    with pytest.raises(registry.PendingRegistryRefusal):
        custody.provision("a" * 64, job)
    assert list(job.iterdir()) == []


def test_custody_failure_refuses_before_allocation(authority, tmp_path, monkeypatch):
    custody, root, _ = authority
    def deny(path, **_policy):
        raise registry.PendingRegistryRefusal("foreign writable principal")
    monkeypatch.setattr(registry, "_observe_custody", deny)
    job = tmp_path / "job"
    job.mkdir()
    with pytest.raises(registry.PendingRegistryRefusal):
        custody.provision("a" * 64, job)
    assert not (root / "Files" / "RTBPending").exists()
    assert list(job.iterdir()) == []
