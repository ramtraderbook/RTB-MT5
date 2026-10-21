"""Temporary actual native sink storage, with no SDK or external execution."""
from __future__ import annotations

import json
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from dataclasses import FrozenInstanceError, replace
from uuid import uuid4

import pytest

from rtb.flow.verification import (
    SmokeEvidenceClaim,
    SmokeEvidenceObservation,
    SmokeEvidenceRequest,
)
from rtb.storage import schema
from rtb.storage.campaigns import CampaignRepository
from rtb.storage.post_mint_validation import (
    ClaimLinkState,
    PostMintValidationRepository,
)
from rtb.storage.strategy_designs import StrategyDesignRepository
from tests import test_strategy_library_publication as native
from tests.test_post_mint_validation_service import NOW, issue
from tests.test_post_mint_validation_service import subject as subject  # noqa: F401
from tests.test_storage_post_mint_validation import old_history, reserve


def claim_request(subject, **changes):
    _, service, result, *_ = subject
    pins = service.resolve_subject(result.version_id)
    native = service.publication.resolve_provenance(
        design_id=result.design_id, campaign_id=result.campaign_id,
        candidate_id=result.candidate_id,
    )
    evidence = SmokeEvidenceClaim(
        subject_source_sha256=pins.instrumented_source_sha256,
        subject_ex5_sha256=pins.ex5_sha256,
        receipt_source_sha256=pins.instrumented_source_sha256,
        receipt_ex5_sha256=pins.ex5_sha256,
        generation_attempt_id=pins.generation_attempt_id,
        symbol=native.symbol, timeframe=native.timeframe, kernel_version=native.kernel_version,
    )
    request = SmokeEvidenceRequest(
        design_id=pins.design_id, campaign_id=pins.campaign_id,
        campaign_row_id=pins.campaign_row_id, strategy_id=native.strategy_id,
        run_identity=uuid4().hex, evidence=evidence,
    )
    return replace(request, **changes)


def persist_claim(subject, request=None):
    if request is None:
        request = claim_request(subject)
    payload = subject[1].publication.record_native_smoke_evidence(
        request, now_utc=NOW.isoformat().replace('+00:00', 'Z'),
    )
    assert payload['created'] is True
    assert payload['phase'] == 'claimed'
    return request, payload


def prepared(subject):
    conn = subject[0]
    repo = PostMintValidationRepository(conn)
    grant = issue(subject)
    reservation = reserve(repo, grant, grant.subject)
    return conn, repo, reservation


def test_actual_native_claim_links_to_committed_new_reservation(subject):
    before = old_history(subject[0])
    conn, repo, reservation = prepared(subject)
    assert conn.execute(
        'SELECT count(*) FROM strategy_library_native_smoke_receipts').fetchone() == (0,)
    request, payload = persist_claim(subject)
    link = repo.link_claim(reservation.reservation_id,
                           smoke_receipt_id=payload['smoke_receipt_id'],
                           actual_run_identity=request.run_identity)
    assert link is not None, 'actual native claim requires durable reservation correlation'
    assert link.reservation_id == reservation.reservation_id
    assert link.smoke_receipt_id == payload['smoke_receipt_id']
    assert link.run_identity == request.run_identity
    assert link.state.value == 'created_non_dispatch'
    assert not conn.in_transaction
    assert old_history(conn) == before
    assert len(before['unattended_mission_budget_reservations']) == 3
    assert not link.dispatch_authorized
    assert len(json.loads(conn.execute(
        'SELECT receipt_json FROM strategy_library_native_smoke_receipts '
        'WHERE smoke_receipt_id=?', (link.smoke_receipt_id,),
    ).fetchone()[0])) == 13
    assert subject[1].publication.qualification_for_version(subject[2].version_id).state_of(
        'smoke') != 'passed'


def link(repo, reservation, request, payload):
    return repo.link_claim(reservation.reservation_id,
                           smoke_receipt_id=payload['smoke_receipt_id'],
                           actual_run_identity=request.run_identity)


def raw_link(conn, reservation_id, receipt_id, run_identity):
    conn.execute('INSERT INTO post_mint_validation_claim_links VALUES(?,?,?)',
                 (reservation_id, receipt_id, run_identity))


def test_link_is_durable_and_exact_replay_never_authorizes_dispatch(subject):
    conn, repo, reservation = prepared(subject)
    request, payload = persist_claim(subject)
    first = link(repo, reservation, request, payload)
    observer = sqlite3.connect(conn.execute('PRAGMA database_list').fetchone()[2])
    try:
        assert observer.execute('SELECT * FROM post_mint_validation_claim_links').fetchall() == [
            (reservation.reservation_id, payload['smoke_receipt_id'], request.run_identity)]
    finally:
        observer.close()
    replay = link(repo, reservation, request, payload)
    read = repo.get_claim_link(reservation.reservation_id)
    assert first.state is ClaimLinkState.CREATED
    assert replay == read
    assert replay.state is ClaimLinkState.REPLAYED
    assert not replay.dispatch_authorized
    assert not read.dispatch_authorized
    with pytest.raises(FrozenInstanceError):
        read.run_identity = uuid4().hex
    assert repo.get_claim_link('unknown-reservation') is None


@pytest.mark.parametrize('field', [
    'subject_source_sha256', 'subject_ex5_sha256', 'receipt_source_sha256',
    'receipt_ex5_sha256', 'kernel_version', 'symbol', 'timeframe', 'generation_attempt_id',
])
def test_mismatched_actual_native_body_cannot_link_even_via_authorized_sql(subject, field):
    conn, repo, reservation = prepared(subject)
    request = claim_request(subject)
    value = 'f' * 64 if field.endswith('sha256') or field == 'generation_attempt_id' else 'foreign'
    request = replace(request, evidence=replace(request.evidence, **{field: value}))
    request, payload = persist_claim(subject, request)
    native_before = conn.execute('SELECT * FROM strategy_library_native_smoke_receipts').fetchall()
    with pytest.raises(ValueError):
        link(repo, reservation, request, payload)
    with schema.mission_write_authority(conn), pytest.raises(sqlite3.IntegrityError):
        raw_link(conn, reservation.reservation_id, payload['smoke_receipt_id'],
                 request.run_identity)
    conn.rollback()
    assert repo.get_claim_link(reservation.reservation_id) is None
    assert conn.execute(
        'SELECT * FROM strategy_library_native_smoke_receipts').fetchall() == native_before
    assert conn.execute('SELECT count(*) FROM post_mint_validation_reservations').fetchone() == (1,)


def test_canonical_optional_generation_none_still_matches_postmint_identity(subject):
    conn, repo, reservation = prepared(subject)
    request = claim_request(subject)
    request = replace(request, evidence=replace(request.evidence, generation_attempt_id=None))
    request, payload = persist_claim(subject, request)
    assert link(repo, reservation, request, payload).state is ClaimLinkState.CREATED
    assert not conn.in_transaction


@pytest.mark.parametrize('missing', ['reservation', 'claim', 'run', 'observed'])
def test_no_link_without_exact_reserved_claim_phase_and_actual_run(subject, missing):
    conn, repo, reservation = prepared(subject)
    request, payload = persist_claim(subject)
    receipt_id = payload['smoke_receipt_id']
    reservation_id = reservation.reservation_id
    run = request.run_identity
    if missing == 'reservation':
        reservation_id = 'absent-reservation'
    elif missing == 'claim':
        receipt_id = 'absent-claim'
    elif missing == 'run':
        run = uuid4().hex
    else:
        observed = SmokeEvidenceObservation(passed=True, trades=5, **{
            name: getattr(request.evidence, name)
            for name in request.evidence.__dataclass_fields__
        })
        observation = subject[1].publication.record_native_smoke_evidence(
            replace(request, evidence=observed), now_utc=NOW.isoformat().replace('+00:00', 'Z'),
        )
        receipt_id = observation['smoke_receipt_id']
    conn.execute('PRAGMA foreign_keys=OFF')
    assert conn.execute('PRAGMA foreign_keys').fetchone() == (0,)
    with pytest.raises(ValueError):
        repo.link_claim(reservation_id, smoke_receipt_id=receipt_id, actual_run_identity=run)
    with schema.mission_write_authority(conn), pytest.raises(sqlite3.IntegrityError):
        raw_link(conn, reservation_id, receipt_id, run)
    conn.rollback()
    assert repo.get_claim_link(reservation.reservation_id) is None


@pytest.mark.parametrize('foreign_campaign', [False, True])
def test_other_valid_native_design_campaign_strategy_cannot_link(subject, foreign_campaign):
    conn, repo, reservation = prepared(subject)
    request = claim_request(subject)
    campaign_row, campaign_id = request.campaign_row_id, request.campaign_id
    if foreign_campaign:
        campaign = CampaignRepository(conn).create(
            campaign_id='foreign-campaign', spec_json='{}', limits=native._LIMITS,
            train_start_utc='2020-01-01T00:00:00Z', train_end_utc='2021-01-01T00:00:00Z',
            validation_start_utc='2021-01-01T00:00:00Z', validation_end_utc='2021-06-01T00:00:00Z',
            oos_start_utc='2021-06-01T00:00:00Z', oos_end_utc='2022-01-01T00:00:00Z',
            created_at_utc='2020-01-01T00:00:00Z',
        )
        campaign_row, campaign_id = campaign.id, campaign.campaign_id
    design = native._design(strategy_id='foreign-strategy')
    StrategyDesignRepository(conn).draft(
        campaign_id=campaign_row, design_id='foreign-design', design_json=design.model_dump_json(),
        created_at_utc='2020-01-01T00:00:00Z',
    )
    request = replace(request, design_id='foreign-design', strategy_id='foreign-strategy',
                      campaign_row_id=campaign_row, campaign_id=campaign_id)
    request, payload = persist_claim(subject, request)
    with pytest.raises(ValueError):
        link(repo, reservation, request, payload)
    conn.execute('PRAGMA foreign_keys=OFF')
    with schema.mission_write_authority(conn), pytest.raises(sqlite3.IntegrityError):
        raw_link(conn, reservation.reservation_id, payload['smoke_receipt_id'],
                 request.run_identity)
    conn.rollback()
    assert repo.get_claim_link(reservation.reservation_id) is None


def test_claim_and_reservation_are_both_one_use_without_refund(subject):
    conn, repo, reservation = prepared(subject)
    request, payload = persist_claim(subject)
    first = link(repo, reservation, request, payload)
    second_request, second_payload = persist_claim(subject)
    with pytest.raises(ValueError):
        link(repo, reservation, second_request, second_payload)
    grant = issue(subject, idempotency_key='second-grant')
    other = reserve(repo, grant, grant.subject)
    with pytest.raises(ValueError):
        link(repo, other, request, payload)
    assert repo.get_claim_link(other.reservation_id) is None
    assert repo.get_claim_link(reservation.reservation_id).run_identity == first.run_identity
    assert conn.execute('SELECT count(*) FROM post_mint_validation_reservations').fetchone() == (2,)
    assert conn.execute(
        'SELECT count(*) FROM strategy_library_native_smoke_receipts').fetchone() == (2,)


@pytest.mark.parametrize('rowid', [0, -1, -17])
def test_raw_sql_nonpositive_rowids_cannot_create_replaceable_audit_links(subject, rowid):
    conn, repo, reservation = prepared(subject)
    request, payload = persist_claim(subject)
    with schema.mission_write_authority(conn), pytest.raises(sqlite3.IntegrityError):
        conn.execute('INSERT INTO post_mint_validation_claim_links '
                     '(rowid,reservation_id,smoke_receipt_id,run_identity) VALUES(?,?,?,?)',
                     (rowid, reservation.reservation_id, payload['smoke_receipt_id'],
                      request.run_identity))
    conn.rollback()
    assert repo.get_claim_link(reservation.reservation_id) is None


@pytest.mark.parametrize('operation', ['unprivileged', 'replace-pk', 'replace-rowid',
                                      'replace-receipt', 'update', 'delete'])
def test_raw_sql_authority_and_full_immutable_axes(subject, operation):
    conn, repo, reservation = prepared(subject)
    request, payload = persist_claim(subject)
    if operation == 'unprivileged':
        with pytest.raises(sqlite3.DatabaseError):
            raw_link(conn, reservation.reservation_id, payload['smoke_receipt_id'],
                     request.run_identity)
        conn.rollback()
        assert repo.get_claim_link(reservation.reservation_id) is None
        return
    link(repo, reservation, request, payload)
    rowid = conn.execute('SELECT rowid FROM post_mint_validation_claim_links').fetchone()[0]
    grant = issue(subject, idempotency_key='other-grant')
    other = reserve(repo, grant, grant.subject)
    other_request, other_payload = persist_claim(subject)
    before = conn.execute('SELECT rowid,* FROM post_mint_validation_claim_links').fetchall()
    with schema.mission_write_authority(conn), pytest.raises(sqlite3.IntegrityError):
        if operation == 'replace-pk':
            conn.execute('INSERT OR REPLACE INTO post_mint_validation_claim_links VALUES(?,?,?)',
                         (reservation.reservation_id, other_payload['smoke_receipt_id'],
                          other_request.run_identity))
        elif operation == 'replace-receipt':
            conn.execute('INSERT OR REPLACE INTO post_mint_validation_claim_links VALUES(?,?,?)',
                         (other.reservation_id, payload['smoke_receipt_id'], request.run_identity))
        elif operation == 'replace-rowid':
            conn.execute('INSERT OR REPLACE INTO post_mint_validation_claim_links '
                         '(rowid,reservation_id,smoke_receipt_id,run_identity) VALUES(?,?,?,?)',
                         (rowid, other.reservation_id, other_payload['smoke_receipt_id'],
                          other_request.run_identity))
        elif operation == 'update':
            conn.execute('UPDATE post_mint_validation_claim_links SET run_identity=?',
                         (other_request.run_identity,))
        else:
            conn.execute('DELETE FROM post_mint_validation_claim_links')
    conn.rollback()
    assert conn.execute('SELECT rowid,* FROM post_mint_validation_claim_links').fetchall() == before


@pytest.mark.parametrize('mode', [True, False])
@pytest.mark.parametrize('after_construction', [True, False])
def test_unsupported_transaction_modes_refuse_link_before_any_write(
    subject, mode, after_construction,
):
    conn, _, reservation = prepared(subject)
    request, payload = persist_claim(subject)
    if not after_construction:
        conn.autocommit = mode
    repo = PostMintValidationRepository(conn)
    if after_construction:
        conn.autocommit = mode
    with pytest.raises(ValueError, match='LEGACY_TRANSACTION_CONTROL'):
        link(repo, reservation, request, payload)
    # Read-only historical access remains usable in either unsupported mode.
    assert repo.get_claim_link(reservation.reservation_id) is None
    conn.autocommit = sqlite3.LEGACY_TRANSACTION_CONTROL
    conn.rollback()


@pytest.mark.parametrize('mutation', ['missing-generation', 'body-generation', 'body-receipt'])
def test_native_column_body_disagreement_never_becomes_a_link(subject, mutation):
    conn, repo, reservation = prepared(subject)
    request = claim_request(subject)
    document = native._smoke_document(
        design_id=request.design_id, campaign_id=request.campaign_id,
        strategy_id=request.strategy_id, attempt_id=None,
        subject_source_sha256=request.evidence.subject_source_sha256,
        subject_ex5_sha256=request.evidence.subject_ex5_sha256,
        run_identity=request.run_identity, phase='claimed', observed_at_utc=native._NOW,
        passed=False, trades=0,
    )
    if mutation == 'missing-generation':
        document['foreign-key'] = document.pop('generation_attempt_id')
    elif mutation == 'body-generation':
        document['generation_attempt_id'] = 'f' * 64
    else:
        document['receipt_source_sha256'] = 'f' * 64
    native._smoke_receipt_insert(
        conn, receipt_id='raw-forged-claim', design_id=request.design_id,
        campaign_row_id=request.campaign_row_id, campaign_id=request.campaign_id,
        strategy_id=request.strategy_id, attempt_id=None,
        subject_source_sha256=request.evidence.subject_source_sha256,
        subject_ex5_sha256=request.evidence.subject_ex5_sha256,
        run_identity=request.run_identity, phase='claimed', document=document,
    )
    conn.commit()
    with pytest.raises(ValueError):
        repo.link_claim(reservation.reservation_id, smoke_receipt_id='raw-forged-claim',
                        actual_run_identity=request.run_identity)
    conn.execute('PRAGMA foreign_keys=OFF')
    with schema.mission_write_authority(conn), pytest.raises(sqlite3.IntegrityError):
        raw_link(conn, reservation.reservation_id, 'raw-forged-claim', request.run_identity)
    conn.rollback()
    assert repo.get_claim_link(reservation.reservation_id) is None


@pytest.mark.parametrize('run', ['F' * 32, 'a' * 31, '', True, None, 'z' * 32])
def test_program_identity_shape_refuses_before_any_link(subject, run):
    conn, repo, reservation = prepared(subject)
    request, payload = persist_claim(subject)
    with pytest.raises(ValueError):
        repo.link_claim(reservation.reservation_id, smoke_receipt_id=payload['smoke_receipt_id'],
                        actual_run_identity=run)
    assert repo.get_claim_link(reservation.reservation_id) is None
    assert not conn.in_transaction


def test_outer_transaction_never_returns_a_tentative_link(subject):
    conn, repo, reservation = prepared(subject)
    request, payload = persist_claim(subject)
    conn.execute('BEGIN IMMEDIATE')
    with pytest.raises(ValueError, match='own durable transaction'):
        link(repo, reservation, request, payload)
    assert conn.in_transaction
    assert repo.get_claim_link(reservation.reservation_id) is None
    conn.rollback()


@pytest.mark.parametrize('isolation_level', [None, ''])
def test_legacy_modes_commit_and_reopen_without_second_created_link(subject, isolation_level):
    conn, _, reservation = prepared(subject)
    request, payload = persist_claim(subject)
    conn.isolation_level = isolation_level
    created = link(PostMintValidationRepository(conn), reservation, request, payload)
    assert created.state is ClaimLinkState.CREATED
    path = conn.execute('PRAGMA database_list').fetchone()[2]
    reopened = sqlite3.connect(path, isolation_level=isolation_level)
    try:
        schema.apply_migrations(reopened)
        replay = link(PostMintValidationRepository(reopened), reservation, request, payload)
        assert replay.state is ClaimLinkState.REPLAYED
        assert not reopened.in_transaction
    finally:
        reopened.close()


def test_concurrent_exact_links_commit_one_created_and_one_readback(subject):
    conn, _, reservation = prepared(subject)
    request, payload = persist_claim(subject)
    path = conn.execute('PRAGMA database_list').fetchone()[2]
    def bind(_):
        connection = sqlite3.connect(path, timeout=30)
        try:
            # Registers connection-local UDFs without touching old/native rows.
            schema.apply_migrations(connection)
            correlated = link(
                PostMintValidationRepository(connection), reservation, request, payload,
            )
            return correlated.state
        finally:
            connection.close()
    with ThreadPoolExecutor(max_workers=2) as pool:
        states = list(pool.map(bind, range(2)))
    assert sorted(states) == sorted([ClaimLinkState.CREATED, ClaimLinkState.REPLAYED])
