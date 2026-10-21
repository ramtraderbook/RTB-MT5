"""Profile authority rejects missing or substituted native roots without fallback."""
from dataclasses import replace

import pytest

from rtb.tester import pending_registry as registry
from tests.test_professional_evidence import _profile


def test_custom_no_root_seam_is_compatible_but_present_untyped_root_refuses(tmp_path):
    from types import SimpleNamespace

    from rtb.tester.backtest import _bind_profile_pending_authority

    kwargs = {}
    _bind_profile_pending_authority(SimpleNamespace(), kwargs)
    assert kwargs == {}
    with pytest.raises(registry.PendingRegistryRefusal):
        _bind_profile_pending_authority(SimpleNamespace(commondata_path=str(tmp_path)), kwargs)


def test_missing_captured_directory_refuses(tmp_path):
    profile = replace(_profile(), commondata_path=str(tmp_path / "missing"))
    with pytest.raises(registry.PendingRegistryRefusal):
        registry.PendingRegistryAuthority.from_profile(profile)


def test_symlink_component_refuses(tmp_path, monkeypatch):
    root = tmp_path / "root"
    (root / "Files").mkdir(parents=True)
    alias = tmp_path / "alias"
    try:
        alias.symlink_to(root, target_is_directory=True)
    except OSError:
        pytest.skip("host does not grant symlink creation")
    monkeypatch.setattr(registry, "_observe_custody", lambda path, **_policy: None)
    with pytest.raises(registry.PendingRegistryRefusal):
        registry.PendingRegistryAuthority.from_profile(
            replace(_profile(), commondata_path=str(alias))
        )


def test_profile_conflict_refuses(tmp_path, monkeypatch):
    root = tmp_path / "root"
    (root / "Files").mkdir(parents=True)
    monkeypatch.setattr(registry, "_observe_custody", lambda path, **_policy: None)
    profile = replace(_profile(), commondata_path=str(root))
    authority = registry.PendingRegistryAuthority.from_profile(profile)
    with pytest.raises(registry.PendingRegistryRefusal):
        authority.require_profile(replace(profile, deposit=20_000))


@pytest.mark.parametrize("route", [
    "execute_attested_backtest", "run_attested_backtest", "execute_attested_diagnostic_backtest",
])
def test_supplied_profile_conflict_precedes_all_probes(route, tmp_path, monkeypatch):
    from datetime import date

    from rtb.tester import backtest

    root = tmp_path / "root"
    (root / "Files").mkdir(parents=True)
    monkeypatch.setattr(registry, "_observe_custody", lambda path, **_policy: None)
    profile = replace(_profile(), commondata_path=str(root))
    authority = registry.PendingRegistryAuthority.from_profile(profile)
    def forbidden(*args, **kwargs):
        pytest.fail("profile conflict reached probe or artifact")
    options = dict(
        profile=replace(profile, deposit=20_000), period="H1",
        from_date=date(2024, 1, 1), to_date=date(2024, 2, 1),
        reservation_identity=None, pending_registry_authority=authority,
        dataset_probe=forbidden,
    )
    if route == "execute_attested_diagnostic_backtest":
        options["log_probe"] = forbidden
    monkeypatch.setattr(backtest.shutil, "copyfile", forbidden)
    with pytest.raises(registry.PendingRegistryRefusal):
        getattr(backtest, route)(object(), tmp_path / "missing.ex5", **options)
