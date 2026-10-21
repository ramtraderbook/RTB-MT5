"""Offline same-version qualification: real native storage, synthetic tester only."""
from __future__ import annotations

import hashlib
import json
from dataclasses import replace
from datetime import datetime

import pytest

from rtb.flow.verification import SmokeEvidenceClaim
from rtb.strategy_library.models import NativeSmokeClaim
from rtb.tester.errors import BacktestError
from tests import test_mcp_post_mint_validation as mcp
from tests import test_strategy_library_publication as native
from tests.test_storage_post_mint_validation import old_history

# Module-bound aliases preserve fixture dependencies without redefining imports.
native_subject = mcp.native_subject
wired = mcp.wired
consuming = mcp.consuming


@pytest.fixture(autouse=True)
def declared_native_fixture(monkeypatch):
    """Use the existing fully-qualifiable source, without changing its strategy."""
    source = '// RTB_DEPENDENCY EMA PERIOD_H1 g_ma_handle 0 1 20\n' + native._GOOD_SOURCE
    mint, install = native._native_mint, native._install_generation_authority

    def mint_declared(*args, **kwargs):
        return mint(*args, **dict(kwargs, source=source))

    def install_declared(*args, **kwargs):
        return install(*args, **dict(kwargs, source=source))

    monkeypatch.setattr(native, '_native_mint', mint_declared)
    monkeypatch.setattr(native, '_install_generation_authority', install_declared)


def immutable_subject(subject):
    conn, service, result, *_ = subject
    tables = ('candidates', 'strategy_designs', 'strategy_library_versions',
              'generation_attempts')
    mission = conn.execute(
        'SELECT authorization_json,expires_at_utc FROM unattended_missions WHERE mission_id=?',
        (subject[6].mission_id,),
    ).fetchone()
    assert datetime.fromisoformat(mission[1].replace('Z', '+00:00')) < subject[4][0]
    budget = json.loads(mission[0])['execution_budget']
    assert budget['model1_dispatches'] == 3
    assert budget['drive_admissions'] == 0
    assert budget['model4_revalidation_dispatches'] == budget['final_oos_dispatches'] == 0
    assert conn.execute(
        'SELECT count(*) FROM unattended_mission_budget_reservations WHERE mission_id=?',
        (subject[6].mission_id,),
    ).fetchone() == (3,)
    pins = service.resolve_subject(result.version_id)
    files = service.publication.workspace_root.rglob('*')
    hashes = {str(p): hashlib.sha256(p.read_bytes()).hexdigest() for p in files if p.is_file()}
    rows = {t: conn.execute(f'SELECT * FROM {t}').fetchall() for t in tables}
    return old_history(conn), rows, pins, hashes


def registered(subject):
    _, service, result, _, clock, *_ = subject
    return service.publication.register_native_authorship(
        design_id=result.design_id, campaign_id=result.campaign_id,
        candidate_id=result.candidate_id, now_utc=clock[0].isoformat().replace('+00:00', 'Z'),
        metadata=native._METADATA,
    )


def counters(conn):
    return tuple(conn.execute(f'SELECT count(*) FROM {table}').fetchone()[0] for table in (
        'post_mint_validation_grants', 'post_mint_validation_reservations',
        'post_mint_validation_claim_links',
    )) + tuple(conn.execute(
        'SELECT count(*) FROM strategy_library_native_smoke_receipts WHERE phase=?',
        (phase,),
    ).fetchone()[0] for phase in ('claimed', 'observed'))


def test_finite_grant_qualifies_same_native_version_without_another_mint(consuming):
    subject, server, _, _, events, clones = consuming
    conn, _, result, *_ = subject
    before = immutable_subject(subject)
    initial = registered(subject)
    assert initial.technical_qualification.qualified is False
    initial_counts = counters(conn)
    grant = mcp.dispatch(server, mcp.arguments(result))
    assert grant['ok'] is True, grant
    assert counters(conn) == (1, 0, 0, *initial_counts[3:])
    assert registered(subject).technical_qualification.qualified is False
    args = dict(design_id=result.design_id, validation_authorization_id=grant['grant_id'])
    response = mcp.smoke_dispatch(server, args)
    assert response['ok'] is True, response
    assert response['passed'] is True
    persisted = conn.serialize()
    for tool in ('run_semantic', 'freeze_and_mint'):
        refused = json.loads(server.dispatch(tool, args)[0].text)
        assert refused['ok'] is False
        assert conn.serialize() == persisted
    rejected_policy = mcp.dispatch(server, dict(mcp.arguments(result), model=4))
    assert rejected_policy['ok'] is False
    assert conn.serialize() == persisted
    completed = registered(subject)
    assert completed.created is False
    assert completed.version_id == result.version_id
    checks = completed.technical_qualification.checks
    assert len(checks) == 4
    assert {check.state for check in checks} == {'passed'}
    assert completed.technical_qualification.qualified is True
    assert counters(conn) == (1, 1, 1, initial_counts[3] + 1, initial_counts[4] + 1)
    document, run_identity = conn.execute(
        'SELECT receipt_json,run_identity FROM strategy_library_native_smoke_receipts '
        "WHERE phase='claimed'",
    ).fetchone()
    claim = NativeSmokeClaim.from_document(json.loads(document))
    assert len(claim.to_document()) == 13
    assert claim.run_identity == run_identity == events[0][2] == events[2][2]
    assert conn.execute(
        'SELECT run_identity FROM post_mint_validation_claim_links',
    ).fetchone() == (run_identity,)
    assert [event[0] for event in events] == ['sink', 'tester', 'sink']
    assert len(clones) == 1
    assert immutable_subject(subject) == before
    persisted = conn.serialize()
    assert mcp.smoke_dispatch(server, args)['ok'] is False
    assert conn.serialize() == persisted
    assert [event[0] for event in events].count('tester') == 1


@pytest.mark.parametrize('failure', ['tester', 'observation'])
def test_uncertain_native_attempt_is_spent_without_qualification_or_retry(consuming, failure):
    subject, server, reference, _, events, _ = consuming
    conn = subject[0]
    before = immutable_subject(subject)
    initial_counts = counters(conn)
    session = reference.current()
    context = session.verification_context
    adapter, sink = context.deps.smoke_fn, context.smoke_evidence_sink

    def fail_run(path, inputs, limits):
        events.append(('tester-error',))
        raise BacktestError('synthetic SDK failure; no native execution')

    def lose_observation(request):
        if not isinstance(request.evidence, SmokeEvidenceClaim):
            raise ValueError('synthetic observation capture loss')
        return sink(request)

    if failure == 'tester':
        context = replace(
            context, deps=replace(context.deps, smoke_fn=replace(adapter, run=fail_run)),
        )
    else:
        context = replace(context, smoke_evidence_sink=lose_observation)
    reference.publish(replace(session, verification_context=context))
    grant = mcp.dispatch(server, mcp.arguments(subject[2]))
    args = dict(design_id=subject[2].design_id, validation_authorization_id=grant['grant_id'])
    response = mcp.smoke_dispatch(server, args)
    assert response['post_mint_validation']['consumed'] is True
    assert response['post_mint_validation']['smoke_qualified'] is False
    assert registered(subject).technical_qualification.qualified is False
    assert counters(conn) == (1, 1, 1, initial_counts[3] + 1, initial_counts[4])
    assert immutable_subject(subject) == before
    persisted, event_count = conn.serialize(), len(events)
    assert mcp.smoke_dispatch(server, args)['ok'] is False
    assert conn.serialize() == persisted
    assert len(events) == event_count
