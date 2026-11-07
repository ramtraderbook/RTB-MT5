"""Independent S1/S2 probes; synthetic external adapters only."""
import dataclasses
import hashlib

import pytest

from rtb.flow.authoring import AuthoringWorkspace, register_strategy_design
from rtb.flow.generation import DEFAULT_KERNEL_ROOT
from rtb.mcp.campaign_binding import BoundCampaign
from rtb.mcp.server import RtbMcpServer
from rtb.mcp.strategy_library import StrategyLibraryContext
from rtb.storage.campaigns import ExecutionProfileRepository
from rtb.storage.evidence import HmacEvidenceAuthority
from rtb.strategy_library.authority import DurableVersionAuthority, RequiredOriginRow
from rtb.strategy_library.preview import StrategyLibraryPreviewService
from rtb.strategy_library.service import StrategyLibraryPublicationService
from tests import test_mcp_strategy_library as mcp
from tests import test_strategy_library_durable_reuse as reuse
from tests import test_strategy_library_publication as pub
from tests.test_strategy_library_durable_reuse import (  # noqa: F401
    _no_real_local_authority,
    _verified_semantic_example,
)


def _source_hashes(root):
    return {p.relative_to(root).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
            for name in ('authority-objects', 'authority-commits', 'sources')
            for p in sorted((root / name).rglob('*')) if p.is_file()}


def _validated(tmp_path, monkeypatch, fake_mt5, *, same_origin=False):
    register = pub._register
    monkeypatch.setattr(pub, '_register', lambda *a, **kw: register(
        *a, **{'source': mcp._RETAINED_EMA_SOURCE, **kw}))
    origin, version = reuse._origin(tmp_path)
    original_rows = reuse._db_state(origin)
    if same_origin:
        campaign = pub._campaign(origin, campaign_id=reuse._TARGET_CAMPAIGN)
        profile_id, profile = reuse._target_profile(origin, monkeypatch)
        ExecutionProfileRepository(origin).bind_once(
            campaign.id, profile=profile, recorded_at_utc='2020-01-01T00:00:00Z')
        register_strategy_design(AuthoringWorkspace(
            conn=origin, workspace_root=pub._workspace_root(tmp_path),
            kernel_root=DEFAULT_KERNEL_ROOT), design=pub._design(
                strategy_id=reuse._TARGET_STRATEGY), design_id=reuse._TARGET_DESIGN,
            campaign_id=campaign.id, created_at_utc=reuse._NOW)
        target = reuse._Target(origin, campaign.id, profile_id, 'EURUSD')
    else:
        origin.close()
        target = reuse._target(tmp_path, monkeypatch, bind=True)
    bound = BoundCampaign(target.campaign_row_id, reuse._TARGET_CAMPAIGN)
    service = StrategyLibraryPublicationService(
        conn=target.conn, artifacts=pub._artifacts(tmp_path),
        workspace_root=pub._workspace_root(tmp_path), kernel_root=DEFAULT_KERNEL_ROOT,
        durable_authority=reuse._durable(tmp_path))
    server = RtbMcpServer(
        mcp._terminal_config(mcp.Mode.RESEARCH, 'research_independent_01'),
        mcp._connected(fake_mt5),
        authoring_context=dataclasses.replace(mcp._authoring_context(
            target.conn, tmp_path), campaign=bound),
        verification_context=dataclasses.replace(mcp._verification_context(
            target.conn, tmp_path, deps=pub._deps()), campaign=bound),
        strategy_library_context=StrategyLibraryContext(
            target.conn, service, lambda: reuse._NOW, bound))
    request = reuse._reuse(version, target)
    arguments = dataclasses.asdict(request)
    arguments.pop('library_strategy_id')
    arguments['evaluation_windows'] = [list(w) for w in request.evaluation_windows]
    arguments.update(design_id=reuse._TARGET_DESIGN, campaign_id=reuse._TARGET_CAMPAIGN)
    materialized = mcp._dispatch(server, arguments, tool='materialize_strategy_version')
    assert materialized['outcome'] == 'materialized', materialized
    for tool, key, value in [('run_static_checks','passed',True),
                             ('compile_project','status','ok'),
                             ('run_smoke','passed',True),
                             ('run_semantic','outcome','VERIFIED')]:
        payload = mcp._dispatch(server, {'design_id': reuse._TARGET_DESIGN}, tool=tool)
        assert payload[key] == value, payload
    return target, service, version, original_rows


def _mint(target, service, tmp_path):
    return pub.freeze_and_mint(pub.VerificationWorkspace(
        conn=target.conn, workspace_root=pub._workspace_root(tmp_path),
        kernel_root=DEFAULT_KERNEL_ROOT), pub._deps(), design_id=reuse._TARGET_DESIGN,
        campaign_id=reuse._TARGET_CAMPAIGN, candidate_id=reuse._CANDIDATE,
        generation=1, complexity_score=1.0, now_utc=reuse._NOW, usage_fn=pub._usage_fn,
        publication_sink=service.mint_publication_sink(metadata=pub._METADATA))


def _retry(target, service):
    return service.register_native_authorship(
        design_id=reuse._TARGET_DESIGN, campaign_id=reuse._TARGET_CAMPAIGN,
        candidate_id=reuse._CANDIDATE, now_utc=reuse._NOW).to_payload()


@pytest.mark.parametrize('fault', [None, 'pending', 'signature', 'missing_commit',
                                  'foreign_signer', 'catalog_conflict'])
def test_real_source_faults_never_export_target(tmp_path, monkeypatch, fake_mt5, fault):
    target, service, version, _ = _validated(tmp_path, monkeypatch, fake_mt5)
    root = service.artifact_root
    source = service.durable_authority.load(version.version_id)
    source_db = tmp_path / 'origin.db'
    before_origin = hashlib.sha256(source_db.read_bytes()).hexdigest()
    if fault == 'pending':
        service.durable_authority.begin_intent(
            version_id=version.version_id, intent_key='independent-unsettled',
            purpose='native_smoke_claim', required=(RequiredOriginRow(
                'native_smoke_receipts', {'run_identity': 'not-written'}),))
    elif fault in ('signature', 'missing_commit'):
        commit = root / 'authority-commits' / f'{version.version_id}.00000001.json'
        if fault == 'signature':
            data = commit.read_bytes()
            altered = data.replace(b'"sequence":1', b'"sequence":2', 1)
            assert altered != data
            commit.write_bytes(altered)
        else:
            commit.rename(commit.with_suffix('.held'))
    elif fault == 'foreign_signer':
        service._durable = DurableVersionAuthority(
            root, authority=HmacEvidenceAuthority(b'independent-foreign-authority-key-001'))
    elif fault == 'catalog_conflict':
        target.conn.execute('DROP TRIGGER strategy_library_strategies_no_update')
        target.conn.execute("UPDATE strategy_library_strategies SET name='Hand-edited name'")
    before = _source_hashes(root)
    calls = []
    def forbid_target(*args, **kwargs):
        calls.append((args, kwargs))
        raise AssertionError('an imported target must not retain any source')
    monkeypatch.setattr(service.durable_authority, 'retain', forbid_target)
    minted = _mint(target, service, tmp_path)
    assert minted['status'] == 'minted', minted
    publication = minted['publication']
    assert publication['status'] == 'linked', publication
    expected = 'retained' if fault is None else 'pending' if fault == 'pending' else 'unavailable'
    assert publication['durable_authority'] == expected, publication
    code = publication.get('durable_authority_code')
    assert code == (None if fault is None else 'durable_update_pending' if fault == 'pending'
                    else 'durable_authority_unavailable'), publication
    assert not calls and _source_hashes(root) == before
    assert hashlib.sha256(source_db.read_bytes()).hexdigest() == before_origin
    counts = {t: target.conn.execute(f'SELECT COUNT(*) FROM {t}').fetchone()[0]
              for t in ('strategy_library_versions', 'strategy_library_technical_evidence',
                        'strategy_library_native_semantic_attestations')}
    assert list(counts.values()) == [1, 0, 1]
    assert target.conn.execute('SELECT COUNT(*) FROM strategy_library_evaluation_links '
                              'WHERE candidate_id IS NOT NULL').fetchone()[0] == 1
    assert not service.qualification_for_version(version.version_id).qualified
    if fault is None:
        resolved = StrategyLibraryPreviewService(
            target.conn, artifact_root=root, kernel_root=DEFAULT_KERNEL_ROOT,
            durable_authority=service.durable_authority).resolve_source(version.version_id)
        assert resolved.qualification == source.qualification and resolved.qualification.qualified
    before_replay = reuse._snapshot(target, tmp_path)
    retry = _retry(target, service)
    assert retry['durable_authority'] == expected and not retry['created']
    assert reuse._snapshot(target, tmp_path) == before_replay
    print('independent', fault, expected, counts, 'source/replay hashes unchanged')


def test_same_origin_reuse_retains_its_own_history(tmp_path, monkeypatch, fake_mt5):
    target, service, version, original = _validated(
        tmp_path, monkeypatch, fake_mt5, same_origin=True)
    calls, retain = [], service.durable_authority.retain
    def observe(conn, **kwargs):
        calls.append(conn is target.conn)
        return retain(conn, **kwargs)
    monkeypatch.setattr(service.durable_authority, 'retain', observe)
    before = _source_hashes(service.artifact_root)
    minted = _mint(target, service, tmp_path)
    assert minted['publication']['status'] == 'linked', minted
    assert minted['publication']['durable_authority'] == 'retained', minted
    assert calls == [True] and _source_hashes(service.artifact_root) == before
    assert reuse._db_state(target.conn)['strategy_library_technical_evidence'] == original[
        'strategy_library_technical_evidence']


def test_open_target_transaction_defers_without_closing_it(tmp_path, monkeypatch, fake_mt5):
    target, service, _, _ = _validated(tmp_path, monkeypatch, fake_mt5)
    assert _mint(target, service, tmp_path)['publication']['durable_authority'] == 'retained'
    rows, files = reuse._db_state(target.conn), _source_hashes(service.artifact_root)
    target.conn.execute('BEGIN')
    payload = _retry(target, service)
    assert payload['durable_authority'] == 'deferred'
    assert payload['durable_authority_code'] == 'durable_retention_deferred'
    assert target.conn.in_transaction
    assert reuse._db_state(target.conn) == rows
    assert _source_hashes(service.artifact_root) == files
    target.conn.rollback()


def test_without_authority_link_keeps_prior_payload(tmp_path, monkeypatch, fake_mt5):
    target, _, _, _ = _validated(tmp_path, monkeypatch, fake_mt5)
    service = pub._service(target.conn, tmp_path)
    before = _source_hashes(service.artifact_root)
    minted = _mint(target, service, tmp_path)
    payload = minted['publication']
    assert payload['status'] == 'linked', minted
    assert 'durable_authority' not in payload and 'durable_authority_code' not in payload
    assert _source_hashes(service.artifact_root) == before
