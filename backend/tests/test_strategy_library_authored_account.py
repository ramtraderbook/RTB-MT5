"""Durable attestation of the account currency a version was authored under (T4b2c).

User decision "aprobado, A": the account currency that bounds a version's risk
and lot quantities lives in the ORIGIN campaign's bound execution profile, which
a target RUN never reads. `retain()` therefore attests it once, from the origin's
committed rows and with the same rule the local preview uses, in a separate
write-once signed record bound to the version's immutable identity. A durable
preview then compares that attested currency with the TARGET's own READY profile.

Every origin, target, library root and signing key here is SYNTHETIC and lives
under pytest's temporary directory. Origins are closed, never deleted.
"""

from __future__ import annotations

import dataclasses
import hashlib
import json
import threading
from pathlib import Path

import pytest

import rtb.storage.evidence as evidence_module
import rtb.strategy_library.authority as authority_module
from rtb.flow.deps import SmokeReport
from rtb.flow.generation import DEFAULT_KERNEL_ROOT
from rtb.storage import db
from rtb.storage.campaigns import CampaignRepository, ExecutionProfileRepository
from rtb.storage.evidence import HmacEvidenceAuthority
from rtb.strategy_library.authority import (
    DurableAuthorityError,
    DurableVersionAuthority,
    RequiredOriginRow,
)
from rtb.strategy_library.preview import StrategyLibraryPreviewRefusedError
from tests import test_strategy_library_preview as pv
from tests import test_strategy_library_publication as pub
from tests import test_strategy_library_source_resolution as sr
from tests.test_strategy_library_source_resolution import unreachable_origins  # noqa: F401

_KEY = b"t4b2c-synthetic-evidence-authority-key-01"
_CAMPAIGN = "camp_lib_pub"
_DESIGN = "design-lib-pub-01"


@pytest.fixture(autouse=True)
def _no_real_local_authority(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The policy signer must never read or create a real per-user key here."""
    monkeypatch.setattr(evidence_module, "_local_authority_path",
                        lambda: tmp_path / "isolated-local-authority" / "authority.json")


def _signer() -> HmacEvidenceAuthority:
    return HmacEvidenceAuthority(_KEY)


def _durable(tmp_path: Path) -> DurableVersionAuthority:
    return DurableVersionAuthority(sr._root(tmp_path), authority=_signer())


def _retain(durable: DurableVersionAuthority, origin, tmp_path: Path, result):
    return durable.retain(origin, version_id=result.version_id,
                          workspace_root=pub._workspace_root(tmp_path),
                          kernel_root=DEFAULT_KERNEL_ROOT)


def _bind(conn, *, currency: str = "USD", superseded: bool = False) -> None:
    """Bind the native campaign to a stored READY profile through the public write-once API.

    Production binds the profile when the campaign is created; this shared
    publication fixture mints without one (its source carries no dependency
    declarations), so the binding follows through `bind_once` before any retain.
    """
    campaign = CampaignRepository(conn).get(_CAMPAIGN)
    profile_id, profile = pv._store_profile(conn, currency=currency)
    ExecutionProfileRepository(conn).bind_once(
        campaign.id, profile=profile, recorded_at_utc="2020-01-01T00:00:00Z")
    if superseded:
        newer_id, _ = pv._store_profile(conn, currency=currency,
                                        captured_at="2026-08-22T00:00:00Z")
        conn.execute(
            "INSERT INTO execution_profile_supersessions VALUES (?,?,?,?,?)",
            (profile_id, newer_id, "synthetic correction", "test", "2020-01-02T00:00:00Z"))
    conn.commit()


def _origin(tmp_path: Path, *, bind: bool = True, currency: str = "USD",
            superseded: bool = False, smoke_passed: bool = True):
    """A real native chain, published and smoke-checked, optionally bound to a profile."""
    origin = db.connect(tmp_path / "origin.db")
    service, result, _smoke = pub._published_with_native_smoke(origin, tmp_path)
    if not smoke_passed:
        pub._native_smoke_run(
            origin, tmp_path, service=service, design_id=_DESIGN,
            smoke_fn=lambda *_: SmokeReport(passed=False, trades=0),
            now_fn=pub._advancing_clock(start_second=900))
    if bind:
        _bind(origin, currency=currency, superseded=superseded)
    return origin, result


def _bound_profile(origin) -> tuple[int, int, str]:
    campaign = CampaignRepository(origin).get(_CAMPAIGN)
    binding = ExecutionProfileRepository(origin).project_for_campaign(campaign.id)
    return campaign.id, binding.profile_id, binding.profile_sha256


def _account_files(tmp_path: Path) -> list[Path]:
    commits = sr._root(tmp_path) / "authority-commits"
    return sorted(commits.glob("*.account.*.json")) if commits.exists() else []


def _all_files(tmp_path: Path) -> dict[str, str]:
    root = sr._root(tmp_path)
    return {path.relative_to(root).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
            for path in sorted(root.rglob("*")) if path.is_file()}


def _identity_sha256(tmp_path: Path, version_id: str) -> str:
    commit = sr._root(tmp_path) / "authority-commits" / f"{version_id}.00000001.json"
    return json.loads(commit.read_bytes())["payload"]["identity_sha256"]


def _resigned(data: bytes, **changes) -> bytes:
    payload = json.loads(data)["payload"]
    payload.update(changes)
    return authority_module._envelope(payload, _signer())


def _plant(tmp_path: Path, version_id: str, data: bytes, **changes) -> Path:
    """Sign ANOTHER fact under the version's own record name (an attacker or racer)."""
    name = authority_module._account_name(version_id, _identity_sha256(tmp_path, version_id))
    path = sr._root(tmp_path) / "authority-commits" / name
    path.write_bytes(_resigned(data, **changes))
    return path


def _target_profile(conn, monkeypatch, *, currency: str = "USD") -> int:
    """A READY target profile whose dataset period is the version's own (M15).

    The shared preview fixture stores H1 datasets; only the manifest period is
    re-declared, through its own symbol-manifest seam, for this call alone.
    """
    original = pv._symbol_manifest_for
    with monkeypatch.context() as patch:
        patch.setattr(pv, "_SYMBOL", "")  # always re-declare the dataset manifest
        patch.setattr(pv, "_symbol_manifest_for",
                      lambda name: dataclasses.replace(original(name), period="M15"))
        return pv._store_profile(conn, currency=currency, symbol="EURUSD")[0]


def _preview(target, tmp_path: Path, request):
    return sr._preview_service(target, tmp_path, _durable(tmp_path)).preview_reuse(request)


# --------------------------------------------------------------------------
# retain attests the authored account, and a durable preview consumes it
# --------------------------------------------------------------------------


@pytest.mark.usefixtures("unreachable_origins")
class TestAttestedCurrency:
    def test_retain_attests_the_campaign_bound_ready_profile(self, tmp_path, monkeypatch):
        from rtb.strategy_library.authored_account import AuthoredAccount

        origin, result = _origin(tmp_path)
        row_id, profile_id, profile_sha256 = _bound_profile(origin)
        _retain(_durable(tmp_path), origin, tmp_path, result)
        origin.close()

        view = _durable(tmp_path).load(result.version_id)
        assert view.authored_account == AuthoredAccount(
            campaign_id=_CAMPAIGN, campaign_row_id=row_id, profile_id=profile_id,
            profile_sha256=profile_sha256, schema_version=2, model=4, currency="USD")
        assert len(_account_files(tmp_path)) == 1

    def test_a_closed_origin_previews_executable_under_the_same_currency(
        self, tmp_path, monkeypatch
    ):
        origin, result = _origin(tmp_path)
        _retain(_durable(tmp_path), origin, tmp_path, result)
        origin.close()
        target = db.connect(tmp_path / "target.db")
        profile_id = _target_profile(target, monkeypatch)
        source = sr._preview_service(target, tmp_path, _durable(tmp_path)).resolve_source(
            result.version_id)

        # No direction is claimed: the fixture chain has no VERIFIED semantic example.
        preview = _preview(target, tmp_path,
                           sr._request(result, profile_id=profile_id, direction=None))

        assert source.origin == "durable" and source.authored_account.currency == "USD"
        risk = sr._criterion(preview, "risk_currency")
        assert risk.status == "compatible"
        assert risk.evidence["authored_currency"] == "USD"
        assert preview.qualified is True
        blocking = {n: s for n, s in sr._statuses(preview).items() if s != "compatible"}
        assert preview.executable is True, blocking

    def test_another_symbol_and_range_measure_the_target(self, tmp_path, monkeypatch):
        origin, result = _origin(tmp_path)
        _retain(_durable(tmp_path), origin, tmp_path, result)
        origin.close()
        target = db.connect(tmp_path / "target.db")
        profile_id, _ = pv._store_profile(target, symbol="AUDCAD")

        preview = _preview(target, tmp_path,
                           sr._request(result, profile_id=profile_id, symbol="AUDCAD"))

        assert sr._criterion(preview, "risk_currency").status == "compatible"
        assert sr._criterion(preview, "profile").evidence.get("profile_id") == profile_id

    def test_a_different_target_currency_is_incompatible(self, tmp_path, monkeypatch):
        origin, result = _origin(tmp_path)
        _retain(_durable(tmp_path), origin, tmp_path, result)
        origin.close()
        target = db.connect(tmp_path / "target.db")
        profile_id, _ = pv._store_profile(target, currency="EUR")

        preview = _preview(target, tmp_path, sr._request(result, profile_id=profile_id))

        risk = sr._criterion(preview, "risk_currency")
        assert (risk.status, risk.evidence["requested_currency"]) == ("incompatible", "EUR")
        assert preview.executable is False

    def test_no_target_currency_stays_unknown(self, tmp_path, monkeypatch):
        origin, result = _origin(tmp_path)
        _retain(_durable(tmp_path), origin, tmp_path, result)
        origin.close()

        preview = _preview(sr._target(tmp_path), tmp_path,
                           sr._request(result, profile_id=None))

        assert sr._criterion(preview, "risk_currency").status == "unknown"
        assert preview.executable is False


# --------------------------------------------------------------------------
# no fact is ever fabricated
# --------------------------------------------------------------------------


@pytest.mark.usefixtures("unreachable_origins")
@pytest.mark.parametrize("origin_state", [{"bind": False}, {"superseded": True}])
def test_an_unestablished_account_writes_no_fact(tmp_path, monkeypatch, origin_state):
    origin, result = _origin(tmp_path, **origin_state)
    _retain(_durable(tmp_path), origin, tmp_path, result)
    origin.close()

    assert _account_files(tmp_path) == []
    assert _durable(tmp_path).load(result.version_id).authored_account is None
    risk = sr._criterion(_preview(sr._target(tmp_path), tmp_path, sr._request(result)),
                         "risk_currency")
    assert risk.status == "unknown" and "durable" in risk.reason


def test_an_uncommitted_origin_attests_nothing(tmp_path, monkeypatch):
    origin, result = _origin(tmp_path, bind=False)
    origin.execute("BEGIN")
    profile_id, profile = pv._store_profile(origin)
    before = _all_files(tmp_path)

    with pytest.raises(DurableAuthorityError):
        _retain(_durable(tmp_path), origin, tmp_path, result)

    assert origin.in_transaction and _all_files(tmp_path) == before
    origin.rollback()


# --------------------------------------------------------------------------
# write-once: replay, refusal of another fact, concurrency
# --------------------------------------------------------------------------


def test_an_exact_replay_writes_nothing(tmp_path, monkeypatch):
    origin, result = _origin(tmp_path)
    _retain(_durable(tmp_path), origin, tmp_path, result)
    before = _all_files(tmp_path)

    _retain(_durable(tmp_path), origin, tmp_path, result)

    assert _all_files(tmp_path) == before


def test_adding_the_fact_leaves_existing_authority_bytes_unchanged(tmp_path, monkeypatch):
    origin, result = _origin(tmp_path)
    real = authority_module.derive_authored_account
    monkeypatch.setattr(authority_module, "derive_authored_account",
                        lambda conn, context: (None, "synthetic legacy store"))
    _retain(_durable(tmp_path), origin, tmp_path, result)
    legacy = _all_files(tmp_path)
    assert _durable(tmp_path).load(result.version_id).authored_account is None

    monkeypatch.setattr(authority_module, "derive_authored_account", real)
    _retain(_durable(tmp_path), origin, tmp_path, result)

    after = _all_files(tmp_path)
    assert {name: after[name] for name in legacy} == legacy
    assert [name for name in after if name not in legacy] == [
        f"authority-commits/{_account_files(tmp_path)[0].name}"]


def test_a_different_fact_for_the_same_identity_is_refused(tmp_path, monkeypatch):
    origin, result = _origin(tmp_path)
    _retain(_durable(tmp_path), origin, tmp_path, result)
    (record,) = _account_files(tmp_path)
    planted = _plant(tmp_path, result.version_id, record.read_bytes(), currency="EUR")
    before = _all_files(tmp_path)

    with pytest.raises(DurableAuthorityError):
        _retain(_durable(tmp_path), origin, tmp_path, result)

    assert _all_files(tmp_path) == before and planted.exists()


@pytest.mark.parametrize("racer", ["same", "different"])
def test_a_concurrent_writer_converges_or_fails_closed(tmp_path, monkeypatch, racer):
    origin, result = _origin(tmp_path)
    real = authority_module.derive_authored_account
    monkeypatch.setattr(authority_module, "derive_authored_account",
                        lambda conn, context: (None, "first retain without the fact"))
    _retain(_durable(tmp_path), origin, tmp_path, result)
    monkeypatch.setattr(authority_module, "derive_authored_account", real)
    publish = authority_module._publish_account

    def race(store, name, data):
        """Another writer creates this exact name first, then this writer proceeds."""
        store.publish_exclusive(name, data if racer == "same" else _resigned(data, currency="JPY"))
        return publish(store, name, data)

    monkeypatch.setattr(authority_module, "_publish_account", race)
    if racer == "same":
        _retain(_durable(tmp_path), origin, tmp_path, result)
        assert _durable(tmp_path).load(result.version_id).authored_account.currency == "USD"
    else:
        with pytest.raises(DurableAuthorityError):
            _retain(_durable(tmp_path), origin, tmp_path, result)
    assert len(_account_files(tmp_path)) == 1


def test_two_real_retains_at_once_leave_one_fact(tmp_path, monkeypatch):
    origin, result = _origin(tmp_path)
    origin.close()
    errors: list[BaseException] = []

    def run() -> None:
        conn = db.connect(tmp_path / "origin.db")
        try:
            _retain(_durable(tmp_path), conn, tmp_path, result)
        except BaseException as exc:  # reported below
            errors.append(exc)
        finally:
            conn.close()

    threads = [threading.Thread(target=run) for _ in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert errors == [] and len(_account_files(tmp_path)) == 1
    assert _durable(tmp_path).load(result.version_id).authored_account.currency == "USD"


# --------------------------------------------------------------------------
# a record that is not exactly this version's own fact refuses
# --------------------------------------------------------------------------


@pytest.mark.usefixtures("unreachable_origins")
@pytest.mark.parametrize("damage", [
    "tampered", "foreign_name", "other_identity", "other_campaign", "other_campaign_row",
    "bad_profile_digest", "other_schema", "other_model", "empty_currency", "extra_key",
    "unsigned"])
def test_a_damaged_or_foreign_record_refuses(tmp_path, monkeypatch, damage):
    origin, result = _origin(tmp_path)
    _retain(_durable(tmp_path), origin, tmp_path, result)
    origin.close()
    (record,) = _account_files(tmp_path)
    if damage == "tampered":
        record.write_bytes(record.read_bytes().replace(b'"USD"', b'"EUR"'))
    elif damage == "foreign_name":
        record.rename(record.with_name(f"{result.version_id}.account.{'a' * 64}.json"))
    elif damage == "unsigned":
        record.write_bytes(record.read_bytes().replace(b'"signature":"', b'"signature":"0'))
    else:
        changes = {
            "other_identity": {"identity_sha256": "b" * 64},
            "other_campaign": {"campaign_id": "camp_other"},
            "other_campaign_row": {"campaign_row_id": 999},
            "bad_profile_digest": {"profile_sha256": "not-a-digest"},
            "other_schema": {"schema_version": 1},
            "other_model": {"model": 1},
            "empty_currency": {"currency": " "},
            "extra_key": {"account_number": "123"},
        }[damage]
        data = record.read_bytes()
        record.unlink()
        _plant(tmp_path, result.version_id, data, **changes)
    target = sr._target(tmp_path)
    target.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    before = sr._hashes(tmp_path)

    with pytest.raises(DurableAuthorityError):
        _durable(tmp_path).load(result.version_id)
    with pytest.raises(StrategyLibraryPreviewRefusedError):
        _preview(target, tmp_path, sr._request(result))
    assert sr._hashes(tmp_path) == before


@pytest.mark.usefixtures("unreachable_origins")
@pytest.mark.parametrize("how", ["rename", "duplicate"])
@pytest.mark.parametrize("digest", ["not-a-digest", "A" * 64, "0" * 63])
def test_a_non_canonical_account_record_name_is_never_ignored(tmp_path, how, digest):
    """Verifier regression (T4b2c B1): every `<version>.account.*` record counts."""
    origin, result = _origin(tmp_path)
    _retain(_durable(tmp_path), origin, tmp_path, result)
    (record,) = _account_files(tmp_path)
    odd = record.with_name(f"{result.version_id}.account.{digest}.json")
    if how == "rename":
        record.rename(odd)
    else:
        odd.write_bytes(record.read_bytes())
    target = sr._target(tmp_path)
    target.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    before, files = sr._hashes(tmp_path), _all_files(tmp_path)

    with pytest.raises(DurableAuthorityError):
        _durable(tmp_path).load(result.version_id)
    with pytest.raises(StrategyLibraryPreviewRefusedError):
        _preview(target, tmp_path, sr._request(result))
    with pytest.raises(DurableAuthorityError):
        _retain(_durable(tmp_path), origin, tmp_path, result)
    assert sr._hashes(tmp_path) == before and _all_files(tmp_path) == files
    origin.close()


def test_an_account_record_without_a_commit_refuses(tmp_path, monkeypatch):
    origin, result = _origin(tmp_path)
    _retain(_durable(tmp_path), origin, tmp_path, result)
    (record,) = _account_files(tmp_path)
    data = record.read_bytes()
    other = tmp_path / "other-root"
    commits = other / "authority-commits"
    commits.mkdir(parents=True)
    (commits / record.name).write_bytes(data)
    with pytest.raises(DurableAuthorityError):
        DurableVersionAuthority(other, authority=_signer()).load(result.version_id)


# --------------------------------------------------------------------------
# a valid currency never overrides the other admission guards
# --------------------------------------------------------------------------


@pytest.mark.usefixtures("unreachable_origins")
class TestOtherGuardsStillBlock:
    def test_a_pending_intent_refuses(self, tmp_path, monkeypatch):
        origin, result = _origin(tmp_path)
        _retain(_durable(tmp_path), origin, tmp_path, result)
        origin.close()
        _durable(tmp_path).begin_intent(
            version_id=result.version_id, intent_key="claim-never-retained",
            purpose="native_smoke_claim",
            required=(RequiredOriginRow("native_smoke_receipts", {"run_identity": "never"}),))
        with pytest.raises(StrategyLibraryPreviewRefusedError):
            _preview(sr._target(tmp_path), tmp_path, sr._request(result))

    def test_a_latest_failed_smoke_is_not_executable(self, tmp_path, monkeypatch):
        origin, result = _origin(tmp_path, smoke_passed=False)
        _retain(_durable(tmp_path), origin, tmp_path, result)
        origin.close()
        preview = _preview(sr._target(tmp_path), tmp_path, sr._request(result))
        assert sr._criterion(preview, "risk_currency").status == "compatible"
        assert preview.qualified is False and preview.executable is False

    @pytest.mark.parametrize("pin", [None, "0" * 64])
    def test_a_missing_or_wrong_manifest_pin_is_not_executable(self, tmp_path, monkeypatch,
                                                               pin):
        origin, result = _origin(tmp_path)
        _retain(_durable(tmp_path), origin, tmp_path, result)
        origin.close()
        preview = _preview(sr._target(tmp_path), tmp_path,
                           sr._request(result, expected_manifest_sha256=pin))
        assert sr._criterion(preview, "risk_currency").status == "compatible"
        assert preview.executable is False

    def test_a_tampered_commit_still_refuses(self, tmp_path, monkeypatch):
        origin, result = _origin(tmp_path)
        _retain(_durable(tmp_path), origin, tmp_path, result)
        origin.close()
        commit = sr._root(tmp_path) / "authority-commits" / f"{result.version_id}.00000001.json"
        commit.write_bytes(commit.read_bytes().replace(b'"sequence":1', b'"sequence":2'))
        with pytest.raises(StrategyLibraryPreviewRefusedError):
            _preview(sr._target(tmp_path), tmp_path, sr._request(result))


# --------------------------------------------------------------------------
# the local preview and the authority share ONE derivation
# --------------------------------------------------------------------------


def test_the_local_preview_and_the_authority_share_one_derivation(tmp_path, monkeypatch):
    from rtb.strategy_library import preview as preview_module
    from rtb.strategy_library.authored_account import derive_authored_account

    assert authority_module.derive_authored_account is derive_authored_account
    assert preview_module.derive_authored_account is derive_authored_account
    origin, result = _origin(tmp_path, currency="JPY")
    local = sr._preview_service(origin, tmp_path).preview_reuse(sr._request(result))
    evidence = sr._criterion(local, "risk_currency").evidence

    account, reason = derive_authored_account(origin, _newest_context(origin, result.version_id))

    assert (evidence["authored_currency"], account.currency, reason) == ("JPY", "JPY", "")


def test_an_unbound_campaign_gives_the_same_reason_locally_and_to_the_authority(
    tmp_path, monkeypatch
):
    from rtb.strategy_library.authored_account import derive_authored_account

    origin, result = _origin(tmp_path, bind=False)
    local = sr._preview_service(origin, tmp_path).preview_reuse(sr._request(result))
    evidence = sr._criterion(local, "risk_currency").evidence

    account, reason = derive_authored_account(origin, _newest_context(origin, result.version_id))

    assert account is None and evidence["authored_currency"] is None
    assert reason == evidence["authored_currency_unavailable_reason"]
    assert "has no bound execution profile" in reason


def test_automatic_retention_after_publication_attests_the_account(tmp_path, monkeypatch):
    from tests import test_strategy_library_durable_retention as ret

    monkeypatch.setattr(pub, "_service", lambda conn, path: ret._service(conn, path, _signer()))
    origin = db.connect(tmp_path / "origin.db")
    service, result, _smoke = pub._published_with_native_smoke(origin, tmp_path)
    assert _account_files(tmp_path) == []  # retained automatically, no account bound yet
    _bind(origin)

    pub._native_smoke_run(origin, tmp_path, service=service, design_id=_DESIGN,
                          now_fn=pub._advancing_clock(start_second=600))

    assert len(_account_files(tmp_path)) == 1
    assert _durable(tmp_path).load(result.version_id).authored_account.currency == "USD"
    origin.close()


def _newest_context(conn, version_id: str):
    row = conn.execute(
        "SELECT context_json FROM strategy_library_technical_evidence WHERE version_id = ? "
        "ORDER BY id DESC LIMIT 1", (version_id,)).fetchone()
    return json.loads(row[0])
