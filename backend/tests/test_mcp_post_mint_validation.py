"""In-process MCP grant creation against temporary native publication chains."""
from __future__ import annotations

import hashlib
import json
from dataclasses import asdict, dataclass, replace
from datetime import datetime, timedelta

import pytest

from rtb.campaign.manifest import hash_ea_source
from rtb.flow.run_limits import DEFAULT_TESTER_RUN_LIMITS
from rtb.flow.run_limits import TesterRunLimits as RunLimits
from rtb.flow.verification import SmokeEvidenceClaim
from rtb.mcp.research_workflow import ResearchWorkflowContext
from rtb.mcp.server import RtbMcpServer, ToolNotFoundError
from rtb.mcp.session import (
    LiveResearchSessionRef,
    ResearchBindingValues,
    ResearchSessionInfrastructure,
    build_live_research_session,
)
from rtb.mcp.verification import build_post_mint_validation_tool_definitions
from rtb.registry.models import Mode
from rtb.storage.campaigns import (
    CampaignExecutionProfileInput,
    CampaignRepository,
    ExecutionProfileRepository,
)
from rtb.storage.missions import MissionRepository
from rtb.tester.errors import BacktestError
from tests import test_post_mint_validation_service as service_tests
from tests import test_strategy_library_publication as native
from tests.test_mcp_server import _CallCountingMT5Spy, _connected, _terminal_config
from tests.test_storage_post_mint_validation import old_history

TOOL = "grant_post_mint_validation"
native_subject = service_tests.subject


@pytest.fixture
def wired(native_subject, tmp_path, fake_mt5):
    subject = native_subject
    conn, service, result, context, clock, *_ = subject
    calls = []

    def unused(*args, **kwargs):
        calls.append("external")
        raise AssertionError("grant creation must not execute native work")

    infrastructure = ResearchSessionInfrastructure(
        conn=conn, approved=object(), binding_path=tmp_path / "binding.json",
        workspace_root=service.publication.workspace_root,
        kernel_root=service.publication.kernel_root,
        library_artifact_root=service.publication.artifact_root,
        report_base_url="http://127.0.0.1:8010", reports_enabled=False,
        now_fn=lambda: clock[0].isoformat().replace('+00:00', 'Z'),
        compile_factory=lambda *args, **kwargs: unused,
        smoke_factory=lambda *args, **kwargs: unused,
        diagnostic_factory=lambda *args, **kwargs: unused,
    )
    bound = context[0]
    values = ResearchBindingValues(bound.campaign_id, bound.symbol, bound.period,
                                   bound.from_date, bound.to_date, bound.smoke_minimum,
                                   str(tmp_path / "staging"))
    campaign = CampaignRepository(conn).get(result.campaign_id)
    session = build_live_research_session(infrastructure, campaign, min_trades=1,
                                         staging_root=values.staging_root, startup_values=values)
    reference = LiveResearchSessionRef(session)
    spy = _CallCountingMT5Spy(fake_mt5)
    server = RtbMcpServer(
        _terminal_config(Mode.RESEARCH, "research_01"), _connected(spy),
        authoring_context=session.authoring_context, request_context=session.request_context,
        verification_context=session.verification_context, live_session=reference,
        research_workflow_context=ResearchWorkflowContext(
            conn=conn, now_fn=infrastructure.now_fn, live_session=reference,
            session_infrastructure=infrastructure, binding_path=infrastructure.binding_path,
        ),
    )
    sdk_calls_after_fake_connect = spy.call_count
    yield subject, server, reference, infrastructure, calls
    assert spy.call_count == sdk_calls_after_fake_connect
    assert calls == []


@dataclass(frozen=True)
class BoundedFakeSmoke:
    run: object
    clones: list
    limits: RunLimits = DEFAULT_TESTER_RUN_LIMITS

    def with_limits(self, limits):
        self.clones.append(limits)
        return replace(self, limits=limits)

    def __call__(self, path, inputs):
        return self.run(path, inputs, self.limits)


@pytest.fixture
def consuming(wired):
    subject, server, reference, infrastructure, _ = wired
    conn = subject[0]
    events, clones = [], []

    def smoke(path, inputs, limits):
        assert not conn.in_transaction
        assert conn.execute(
            'SELECT count(*) FROM post_mint_validation_reservations').fetchone() == (1,)
        assert conn.execute(
            'SELECT count(*) FROM post_mint_validation_claim_links').fetchone() == (1,)
        assert conn.execute("SELECT count(*) FROM strategy_library_native_smoke_receipts "
                            "WHERE phase='claimed'").fetchone() == (1,)
        events.append(('tester', limits, dict(inputs)))
        return native.SmokeReport(passed=True, trades=5, messages=())

    session = reference.current()
    context = session.verification_context
    sink = context.smoke_evidence_sink

    def audited_sink(request):
        assert not conn.in_transaction
        assert conn.execute(
            'SELECT count(*) FROM post_mint_validation_reservations').fetchone() == (1,)
        events.append(('sink', type(request.evidence).__name__, request.run_identity))
        return sink(request)

    adapter = BoundedFakeSmoke(smoke, clones)
    context = replace(context, deps=replace(context.deps, smoke_fn=adapter),
                      smoke_evidence_sink=audited_sink)
    reference.publish(replace(session, verification_context=context))
    return subject, server, reference, infrastructure, events, clones


def smoke_dispatch(server, args):
    return json.loads(server.dispatch('run_smoke', args)[0].text)


def test_consumption_reserves_before_actual_claim_and_links_before_fake_dispatch(consuming):
    subject, server, _, _, events, clones = consuming
    conn, _, result, *_ = subject
    before = old_history(conn)
    grant = dispatch(server, arguments(result))
    response = smoke_dispatch(server, dict(design_id=result.design_id,
                                          validation_authorization_id=grant['grant_id']))
    assert response['ok'] is True, json.dumps(response)
    assert response['passed'] is True
    assert [event[0] for event in events] == ['sink', 'tester', 'sink']
    assert clones == [RunLimits(timeout_seconds=60, capture_limit_bytes=1024)]
    assert old_history(conn) == before
    assert response['post_mint_validation']['consumed'] is True
    assert response['post_mint_validation']['smoke_qualified'] is True


def consume_arguments(consuming, **changes):
    subject, server, *_ = consuming
    grant = dispatch(server, arguments(subject[2]))
    assert grant['ok'] is True
    args = dict(design_id=subject[2].design_id, validation_authorization_id=grant['grant_id'])
    args.update(changes)
    return args


def assert_unconsumed(consuming, args):
    subject, server, _, _, events, _ = consuming
    conn = subject[0]
    before = conn.serialize()
    response = smoke_dispatch(server, args)
    assert response['ok'] is False, response
    assert conn.serialize() == before
    assert events == []
    return response


@pytest.mark.parametrize('value', [None, '', True, False, 1, [], 'missing-grant'])
def test_consumption_presence_never_falls_back_to_legacy(consuming, value):
    args = consume_arguments(consuming, validation_authorization_id=value)
    assert_unconsumed(consuming, args)


@pytest.mark.parametrize('extra', [
    {'mission_id': None}, {'idempotency_key': None}, {'mission_id': 'foreign'},
    {'tester_timeout_seconds': 59}, {'tester_timeout_seconds': 61},
    {'tester_timeout_seconds': True}, {'tester_timeout_seconds': '60'},
    {'tester_timeout_seconds': None}, {'tester_timeout_seconds': float('nan')},
    {'diagnostic_capture_limit_bytes': 1023}, {'diagnostic_capture_limit_bytes': 1025},
    {'diagnostic_capture_limit_bytes': True}, {'diagnostic_capture_limit_bytes': '1024'},
    {'diagnostic_capture_limit_bytes': None}, {'smoke_diagnostics': True},
    {'smoke_diagnostics': None}, {'native_run_identity': 'a' * 32}, {'profile_id': 1},
    {'from_date': '2020-01-01'}, {'passed': True},
])
def test_consumption_invalid_closed_arguments_are_effect_free(consuming, extra):
    assert_unconsumed(consuming, consume_arguments(consuming, **extra))


@pytest.mark.parametrize('missing', ['cloner', 'sink', 'service', 'foreign-design'])
def test_consumption_missing_preconditions_do_not_reserve(consuming, missing):
    args = consume_arguments(consuming)
    reference = consuming[2]
    session = reference.current()
    ctx = session.verification_context
    if missing == 'cloner':
        ctx = replace(ctx, deps=replace(ctx.deps, smoke_fn=lambda *args: None))
    elif missing == 'sink':
        ctx = replace(ctx, smoke_evidence_sink=None)
    elif missing == 'service':
        ctx = replace(ctx, post_mint_validation_service=None)
    else:
        args['design_id'] = 'unrelated-design'
    reference.publish(replace(session, verification_context=ctx))
    assert_unconsumed(consuming, args)


@pytest.mark.parametrize('clonable', [True, False])
def test_consumption_default_caps_always_require_the_bounded_adapter(consuming, clonable):
    subject, server, reference, _, events, clones = consuming
    grant = dispatch(server, arguments(subject[2], runtime_seconds=300,
                                      capture_bytes=8388608, total_wall_seconds=600,
                                      expires_at_utc='2026-10-19T01:00:00Z'))
    args = dict(design_id=subject[2].design_id, validation_authorization_id=grant['grant_id'])
    if not clonable:
        session = reference.current()
        ctx = session.verification_context
        ctx = replace(ctx, deps=replace(ctx.deps, smoke_fn=lambda *args: None))
        reference.publish(replace(session, verification_context=ctx))
        assert_unconsumed(consuming, args)
    else:
        response = smoke_dispatch(server, args)
        assert response['ok'] is True, response
        assert clones == [DEFAULT_TESTER_RUN_LIMITS]
        assert events[1][1] == DEFAULT_TESTER_RUN_LIMITS


@pytest.mark.parametrize('drift', ['expired', 'receipt-bytes', 'window', 'minimum', 'rebind'])
def test_consumption_drift_before_reservation_has_zero_effects(consuming, drift):
    args = consume_arguments(consuming)
    subject, _, reference, *_ = consuming
    session = reference.current()
    service = session.verification_context.post_mint_validation_service
    if drift == 'expired':
        subject[4][0] += timedelta(hours=1)
    elif drift == 'receipt-bytes':
        receipt = service.publication.workspace_root / subject[2].design_id / (
            '.rtb-verification/compile-receipt.json')
        receipt.write_text(json.dumps(json.loads(receipt.read_text()), indent=5))
    elif drift in ('window', 'minimum'):
        current = service.context()
        changes = {'from_date': '2020-01-02'} if drift == 'window' else {'smoke_minimum': 2}
        service.context = lambda: replace(current, **changes)
    else:
        ctx = replace(session.verification_context,
                      campaign=replace(session.binding, public_id='another-campaign'))
        reference.publish(replace(session, verification_context=ctx))
    assert_unconsumed(consuming, args)


def test_consumption_replay_is_readback_not_second_execution(consuming, monkeypatch):
    args = consume_arguments(consuming)
    import rtb.mcp.verification as verification
    monkeypatch.setattr(verification, '_with_mission_model1_reservation',
                        lambda *args, **kwargs: pytest.fail('new grant touched old mission'))
    conn = consuming[0][0]
    history = old_history(conn)
    first = smoke_dispatch(consuming[1], args)
    assert first['ok'] is True
    before = conn.serialize()
    replay = smoke_dispatch(consuming[1], args)
    assert replay['ok'] is False
    assert conn.serialize() == before
    assert len(consuming[4]) == 3
    assert old_history(conn) == history


@pytest.mark.parametrize('drift', ['expired', 'receipt-bytes', 'kernel', 'window', 'rebind'])
def test_consumption_after_reserve_drift_stays_spent_without_claim_or_dispatch(
    consuming, monkeypatch, drift,
):
    args = consume_arguments(consuming)
    subject, server, reference, _, events, _ = consuming
    service = reference.current().verification_context.post_mint_validation_service
    original = service.reserve_consumption
    def reserve_then_change(*args, **kwargs):
        reservation = original(*args, **kwargs)
        if drift == 'expired':
            subject[4][0] += timedelta(hours=1)
        elif drift == 'receipt-bytes':
            receipt = service.publication.workspace_root / subject[2].design_id / (
                '.rtb-verification/compile-receipt.json')
            receipt.write_text(json.dumps(json.loads(receipt.read_text()), indent=5))
        elif drift == 'kernel':
            kernel = service.publication.workspace_root / subject[2].design_id / (
                'Include/RTB/StrategyContext.mqh')
            kernel.write_bytes(kernel.read_bytes() + b'\n// temporary drift\n')
        elif drift == 'window':
            current = service.context()
            service.context = lambda: replace(current, from_date='2020-01-02')
        else:
            session = reference.current()
            reference.publish(replace(session, verification_context=replace(
                session.verification_context)))
        return reservation
    monkeypatch.setattr(service, 'reserve_consumption', reserve_then_change)
    response = smoke_dispatch(server, args)
    assert response['ok'] is False
    assert response['post_mint_validation']['consumed'] is True
    assert subject[0].execute(
        'SELECT count(*) FROM post_mint_validation_reservations').fetchone() == (1,)
    assert subject[0].execute(
        'SELECT count(*) FROM strategy_library_native_smoke_receipts').fetchone() == (0,)
    assert events == []


@pytest.mark.parametrize('bad', ['created-false', 'phase', 'receipt', 'run', 'link-error'])
def test_consumption_invalid_native_claim_ack_never_dispatches(consuming, monkeypatch, bad):
    args = consume_arguments(consuming)
    subject, server, reference, _, events, _ = consuming
    session = reference.current()
    ctx = session.verification_context
    original = ctx.smoke_evidence_sink
    def sink(request):
        payload = original(request)
        assert type(request.evidence) is SmokeEvidenceClaim
        if bad == 'created-false':
            payload['created'] = False
        elif bad == 'phase':
            payload['phase'] = 'observed'
        elif bad == 'receipt':
            payload['smoke_receipt_id'] = 'not-the-persisted-claim'
        elif bad == 'run':
            payload['run_identity'] = 'f' * 32
        return payload
    if bad == 'link-error':
        def refuse(*args, **kwargs):
            raise ValueError('synthetic link failure')
        monkeypatch.setattr(ctx.post_mint_validation_service, 'link_native_claim', refuse)
    reference.publish(replace(session, verification_context=replace(ctx, smoke_evidence_sink=sink)))
    response = smoke_dispatch(server, args)
    assert response['ok'] is False
    assert response['post_mint_validation']['consumed'] is True
    assert not any(event[0] == 'tester' for event in events)
    assert subject[0].execute(
        'SELECT count(*) FROM post_mint_validation_claim_links').fetchone() == (0,)
    assert subject[0].execute(
        'SELECT count(*) FROM strategy_library_native_smoke_receipts').fetchone() == (1,)


@pytest.mark.parametrize('failure', ['tester', 'observation', 'after-expiry'])
def test_consumption_execution_uncertainty_and_late_observation(consuming, failure):
    args = consume_arguments(consuming)
    subject, server, reference, _, events, _ = consuming
    session = reference.current()
    ctx = session.verification_context
    adapter = ctx.deps.smoke_fn
    original_run = adapter.run
    def run(path, inputs, limits):
        if failure == 'tester':
            events.append(('tester-error',))
            raise BacktestError('synthetic tester failure')
        result = original_run(path, inputs, limits)
        if failure == 'after-expiry':
            subject[4][0] += timedelta(hours=1)
        return result
    sink = ctx.smoke_evidence_sink
    def evidence(request):
        if failure == 'observation' and type(request.evidence) is not SmokeEvidenceClaim:
            raise ValueError('synthetic observation loss')
        return sink(request)
    ctx = replace(ctx, deps=replace(ctx.deps, smoke_fn=replace(adapter, run=run)),
                  smoke_evidence_sink=evidence)
    reference.publish(replace(session, verification_context=ctx))
    response = smoke_dispatch(server, args)
    assert response['post_mint_validation']['consumed'] is True
    assert response['post_mint_validation']['smoke_qualified'] is (failure == 'after-expiry')
    assert response['ok'] is (failure != 'tester')
    if failure == 'observation':
        assert response['passed'] is True  # Mechanical fake result, not persisted qualification.
        assert response['smoke_evidence']['status'] != 'recorded'
    assert subject[0].execute(
        'SELECT count(*) FROM post_mint_validation_reservations').fetchone() == (1,)
    assert smoke_dispatch(server, args)['ok'] is False


def test_consumption_native_generation_none_preserves_canonical_compatibility(
    consuming, monkeypatch,
):
    import rtb.flow.verification as flow
    monkeypatch.setattr(flow, '_smoke_generation_attempt_id', lambda *args, **kwargs: None)
    response = smoke_dispatch(consuming[1], consume_arguments(consuming))
    assert response['ok'] is True, response
    assert response['post_mint_validation']['smoke_qualified'] is True


@pytest.mark.parametrize('field', [
    'subject_source_sha256', 'subject_ex5_sha256', 'receipt_source_sha256',
    'receipt_ex5_sha256', 'kernel_version', 'symbol', 'timeframe', 'generation_attempt_id',
    'design_id', 'campaign_id', 'campaign_row_id', 'strategy_id',
])
def test_consumption_rejects_foreign_flow_claim_before_delegating_sink(
    consuming, monkeypatch, field,
):
    import rtb.mcp.verification as verification
    original = verification.verify_smoke
    def altered(workspace, deps, **kwargs):
        sink = kwargs['evidence_sink']
        def mutate(request):
            if type(request.evidence) is SmokeEvidenceClaim:
                if field in request.evidence.__dataclass_fields__:
                    value = ('f' * 64 if field.endswith('sha256') or field.endswith('_id')
                             else 'foreign')
                    request = replace(request, evidence=replace(request.evidence, **{field: value}))
                else:
                    value = 987654 if field == 'campaign_row_id' else 'foreign'
                    request = replace(request, **{field: value})
            return sink(request)
        kwargs['evidence_sink'] = mutate
        return original(workspace, deps, **kwargs)
    monkeypatch.setattr(verification, 'verify_smoke', altered)
    response = smoke_dispatch(consuming[1], consume_arguments(consuming))
    assert response['ok'] is False
    assert response['post_mint_validation']['consumed'] is True
    assert consuming[4] == []
    assert consuming[0][0].execute(
        'SELECT count(*) FROM strategy_library_native_smoke_receipts').fetchone() == (0,)


@pytest.mark.parametrize('drift', ['expired', 'receipt-bytes', 'window'])
def test_consumption_lastmile_rechecks_after_durable_link(consuming, monkeypatch, drift):
    args = consume_arguments(consuming)
    subject, server, reference, _, events, _ = consuming
    service = reference.current().verification_context.post_mint_validation_service
    original = service.link_native_claim
    def link_then_change(*args, **kwargs):
        linked = original(*args, **kwargs)
        if drift == 'expired':
            subject[4][0] += timedelta(hours=1)
        elif drift == 'receipt-bytes':
            receipt = service.publication.workspace_root / subject[2].design_id / (
                '.rtb-verification/compile-receipt.json')
            receipt.write_text(json.dumps(json.loads(receipt.read_text()), indent=5))
        else:
            context = service.context()
            service.context = lambda: replace(context, from_date='2020-01-02')
        return linked
    monkeypatch.setattr(service, 'link_native_claim', link_then_change)
    response = smoke_dispatch(server, args)
    assert response['ok'] is False
    assert response['post_mint_validation']['consumed'] is True
    assert not any(event[0] == 'tester' for event in events)
    assert subject[0].execute(
        'SELECT count(*) FROM post_mint_validation_claim_links').fetchone() == (1,)


@pytest.mark.parametrize('stage', ['before-reserve', 'before-claim', 'lastmile'])
@pytest.mark.parametrize('deadline_kind', ['expiry', 'wall'])
@pytest.mark.parametrize('remaining', [-1, 59, 60], ids=['expired', 'short-runtime', 'exact-floor'])
def test_deadline_latency_after_unchanged_native_resolution(
    consuming, monkeypatch, stage, deadline_kind, remaining,
):
    subject, server, reference, _, events, _ = consuming
    conn, _, result, _, clock, *_ = subject
    service = reference.current().verification_context.post_mint_validation_service
    expiry = service_tests.NOW + timedelta(seconds=120 if deadline_kind == 'expiry' else 600)
    grant = dispatch(server, arguments(
        result, expires_at_utc=expiry.isoformat().replace('+00:00', 'Z'),
        total_wall_seconds=600 if deadline_kind == 'expiry' else 120,
    ))
    assert grant['ok'] is True
    deadline = datetime.fromisoformat(grant['deadline_utc'].replace('Z', '+00:00'))
    assert deadline == service_tests.NOW + timedelta(seconds=120)
    before = old_history(conn)
    active, advanced, entries = [False], [False], []
    resolution_count = [0]
    resolve = service.publication.resolve_provenance

    def delayed_resolution(*args, **kwargs):
        native = resolve(*args, **kwargs)  # Actual unchanged canonical result, not fake pins.
        if active[0]:
            resolution_count[0] += 1
            target = 2 if stage == 'before-claim' else 1
            if resolution_count[0] == target:
                clock[0] = deadline - timedelta(seconds=remaining)
                advanced[0] = True
        return native

    monkeypatch.setattr(service.publication, 'resolve_provenance', delayed_resolution)
    name = {'before-reserve': 'prepare_consumption', 'before-claim': 'validate_native_request',
            'lastmile': 'require_smoke_artifact'}[stage]
    prepare = getattr(service, name)

    def latency_scope(*args, **kwargs):
        # Advance only once at the selected real preparation boundary.
        active[0] = not advanced[0]
        resolution_count[0] = 0
        try:
            return prepare(*args, **kwargs)
        finally:
            active[0] = False

    monkeypatch.setattr(service, name, latency_scope)
    session = reference.current()
    ctx = session.verification_context
    adapter = ctx.deps.smoke_fn
    run = adapter.run

    def entered(path, inputs, limits):
        entries.append({'started_at': clock[0].isoformat(),
                        'remaining_seconds': (deadline - clock[0]).total_seconds()})
        return run(path, inputs, limits)

    reference.publish(replace(session, verification_context=replace(
        ctx, deps=replace(ctx.deps, smoke_fn=replace(adapter, run=entered)))))
    response = smoke_dispatch(server, dict(design_id=result.design_id,
                                          validation_authorization_id=grant['grant_id']))
    assert advanced[0], 'test must exercise actual canonical resolver latency'
    assert old_history(conn) == before
    assert len(before['unattended_mission_budget_reservations']) == 3
    accepted = remaining == 60
    assert response['ok'] is accepted, json.dumps(response)
    assert len(entries) == int(accepted), entries
    assert all(entry['remaining_seconds'] >= 60 for entry in entries)
    counts = [conn.execute('SELECT count(*) FROM ' + table).fetchone()[0] for table in (
        'post_mint_validation_reservations', 'post_mint_validation_claim_links',
        'strategy_library_native_smoke_receipts',
    )]
    if accepted:
        assert counts == [1, 1, 2]
    else:
        assert not any(event[0] == 'tester' for event in events)
        expected = {'before-reserve': [0, 0, 0], 'before-claim': [1, 0, 0],
                    'lastmile': [1, 1, 1]}[stage]
        assert counts == expected
        if stage != 'before-reserve':
            assert response['post_mint_validation']['consumed'] is True
            assert response['post_mint_validation']['smoke_qualified'] is False


@pytest.mark.parametrize('remaining', [-1, 59, 60])
def test_deadline_latency_in_owned_scope_preparation_precedes_final_guard(
    consuming, monkeypatch, remaining,
):
    import rtb.mcp.verification as verification
    args = consume_arguments(consuming)
    subject, server, _, _, events, _ = consuming
    deadline = service_tests.NOW + timedelta(seconds=120)
    prepare_owned = verification._with_target_owned_magic

    def delayed_owned(*args, **kwargs):
        prepared = prepare_owned(*args, **kwargs)
        def scope_then_dispatch(path, inputs):
            # Keep real ownership preparation; add elapsed time, not fake authority.
            subject[4][0] = deadline - timedelta(seconds=remaining)
            return prepared.smoke_fn(path, inputs)
        return replace(prepared, smoke_fn=scope_then_dispatch)

    monkeypatch.setattr(verification, '_with_target_owned_magic', delayed_owned)
    history = old_history(subject[0])
    response = smoke_dispatch(server, args)
    assert response['ok'] is (remaining == 60), json.dumps(response)
    assert response['post_mint_validation']['consumed'] is True
    assert old_history(subject[0]) == history
    assert sum(event[0] == 'tester' for event in events) == int(remaining == 60)
    if remaining < 60:
        assert response['post_mint_validation']['smoke_qualified'] is False


@pytest.mark.parametrize('mutation', ['drop', 'alter'])
def test_observation_comparison_is_derived_from_claim_data_and_fails_closed(
    consuming, monkeypatch, mutation,
):
    """The claim/observation tie compares DATA, so a missing field refuses.

    `asdict` is the production comparison source; wrapping it here removes or
    changes one claim value without inventing a second comparison rule. A
    field present in the claim but ABSENT from the observation must refuse
    rather than be skipped, which is what an enumerated-name comparison would
    silently do once a field is added.
    """
    import rtb.mcp.verification as verification
    from rtb.flow.verification import SmokeEvidenceObservation
    genuine = asdict
    subject, server, *_ = consuming
    args = consume_arguments(consuming)

    def lossy(value):
        data = genuine(value)
        # The CLAIM supplies the authoritative keys; a field of it ABSENT from
        # the observation must refuse rather than be skipped.
        if type(value) is SmokeEvidenceObservation and mutation == 'drop':
            data.pop('symbol')
        elif type(value) is SmokeEvidenceObservation and mutation == 'alter':
            data['timeframe'] = 'H4'
        return data

    monkeypatch.setattr(verification, 'asdict', lossy)
    response = smoke_dispatch(server, args)
    # Flow isolates the OBSERVATION phase by contract (the measurement is already
    # taken), so a refused comparison is reported as an unrecorded observation
    # and never as a fabricated verdict; qualification stays false.
    assert response['passed'] is True
    assert response['smoke_evidence']['status'] == 'failed', json.dumps(response)
    assert response['post_mint_validation']['consumed'] is True
    assert response['post_mint_validation']['smoke_qualified'] is False
    assert subject[0].execute(
        'SELECT count(*) FROM post_mint_validation_claim_links').fetchone() == (1,)
    assert subject[0].execute(
        "SELECT count(*) FROM strategy_library_native_smoke_receipts WHERE phase='observed'"
    ).fetchone() == (0,)


def test_observation_comparison_compares_the_whole_claim_payload(consuming):
    """The genuine observation is accepted, and it carries ONLY the verdict extra.

    Pins the other side of the data comparison: observed keys are a superset of
    the claim's, so requiring equality of the claim's own payload must not
    reject the two legitimate observation-only fields.
    """
    subject, server, _, _, events, _ = consuming
    response = smoke_dispatch(server, consume_arguments(consuming))
    assert response['ok'] is True, json.dumps(response)
    assert response['smoke_evidence']['status'] == 'recorded'
    assert response['post_mint_validation']['smoke_qualified'] is True
    assert [event[0] for event in events] == ['sink', 'tester', 'sink']
    assert subject[0].execute(
        'SELECT count(*) FROM post_mint_validation_claim_links').fetchone() == (1,)


def arguments(result, **changes):
    value = dict(version_id=result.version_id, actor="operator", idempotency_key="mcp-intent-1",
                 expires_at_utc="2026-10-19T00:10:00Z", total_wall_seconds=120,
                 runtime_seconds=60, capture_bytes=1024)
    value.update(changes)
    return value


def dispatch(server, args):
    return json.loads(server.dispatch(TOOL, args)[0].text)


def test_real_session_factory_registers_and_creates_only_independent_permission(wired):
    subject, server, _, _, calls = wired
    conn, _, result, *_ = subject
    before = old_history(conn)
    assert conn.execute("SELECT count(*) FROM post_mint_validation_grants").fetchone() == (0,)
    assert TOOL in server.tool_names
    response = dispatch(server, arguments(result))
    assert response["ok"] is True
    assert response["model"] == 1
    assert response["max_dispatches"] == 1
    assert response["execution_performed"] is False
    assert response["qualification_changed"] is False
    assert conn.execute("SELECT count(*) FROM post_mint_validation_grants").fetchone() == (1,)
    assert conn.execute("SELECT count(*) FROM post_mint_validation_reservations").fetchone() == (0,)
    assert old_history(conn) == before
    assert calls == []


def test_schema_and_metadata_creation_are_closed_and_effect_free(wired):
    subject, _, reference, _, _ = wired
    conn, _, result, *_ = subject
    before = conn.serialize()
    definitions = build_post_mint_validation_tool_definitions(
        lambda: reference.current().verification_context)
    assert len(definitions) == 1
    tool = definitions[0].tool
    assert tool.name == TOOL
    assert set(tool.inputSchema["properties"]) == set(arguments(result))
    assert set(tool.inputSchema["required"]) == set(arguments(result))
    assert tool.inputSchema["additionalProperties"] is False
    assert conn.serialize() == before


def test_exact_replay_preserves_fixed_grant_after_expiry(wired):
    subject, server, *_ = wired
    first = dispatch(server, arguments(subject[2]))
    subject[4][0] += timedelta(days=1)
    assert dispatch(server, arguments(subject[2])) == first
    assert subject[0].execute("SELECT count(*) FROM post_mint_validation_grants").fetchone() == (1,)


@pytest.mark.parametrize("change", [
    {"actor": "other"}, {"expires_at_utc": "2026-10-19T00:09:00Z"},
    {"total_wall_seconds": 121}, {"runtime_seconds": 59}, {"capture_bytes": 2048},
])
def test_changed_permission_terms_refuse_without_mutation(wired, change):
    subject, server, *_ = wired
    assert dispatch(server, arguments(subject[2]))["ok"]
    before = subject[0].serialize()
    response = dispatch(server, arguments(subject[2], **change))
    assert response["ok"] is False
    assert response["status"] == "error"
    assert subject[0].serialize() == before


@pytest.mark.parametrize("extra", [
    "source_sha256", "ex5_sha256", "path", "verdict", "mission_id", "profile_id",
    "from_date", "to_date", "smoke_minimum", "model", "generation_attempt_id",
])
def test_caller_cannot_supply_subject_pins_or_execution_authority(wired, extra):
    subject, server, *_ = wired
    before = subject[0].serialize()
    response = dispatch(server, arguments(subject[2], **{extra: "forged"}))
    assert response["ok"] is False
    assert response["status"] == "error"
    assert subject[0].serialize() == before


@pytest.mark.parametrize("change", [
    {"actor": None}, {"actor": ""}, {"idempotency_key": "../intent"},
    {"expires_at_utc": True}, {"expires_at_utc": "2026-10-19T00:10:00"},
    {"expires_at_utc": "2026-10-19T01:10:00+01:00"},
    {"expires_at_utc": "2026-10-19T00:00:00Z"},
    {"runtime_seconds": True}, {"runtime_seconds": "60"}, {"runtime_seconds": 3601},
    {"total_wall_seconds": float("inf")}, {"capture_bytes": True}, {"capture_bytes": 0},
    {"version_id": "missing-pending-version"},
])
def test_invalid_permission_terms_are_structured_zero_effect_refusals(wired, change):
    subject, server, *_ = wired
    before = subject[0].serialize()
    response = dispatch(server, arguments(subject[2], **change))
    assert response["ok"] is False
    assert response["status"] == "error"
    assert subject[0].serialize() == before


@pytest.mark.parametrize(
    "missing", build_post_mint_validation_tool_definitions(None)[0].tool.inputSchema["required"],
)
def test_each_required_argument_refuses_before_resolution(wired, missing):
    subject, server, *_ = wired
    terms = arguments(subject[2])
    del terms[missing]
    before = subject[0].serialize()
    response = dispatch(server, terms)
    assert response["ok"] is False
    assert response["error"] == "MissingArgumentError"
    assert subject[0].serialize() == before


def test_unbound_live_reference_refuses_without_attribute_error(wired):
    subject, server, reference, *_ = wired
    reference.publish(None)
    before = subject[0].serialize()
    response = dispatch(server, arguments(subject[2]))
    assert response["ok"] is False
    assert response["error"] == "CampaignBindingError"
    assert subject[0].serialize() == before


@pytest.mark.parametrize("context", [None, "without-service"])
def test_optional_context_defaults_refuse_cleanly(wired, context):
    subject, _, reference, *_ = wired
    verification = reference.current().verification_context
    value = None if context is None else replace(verification, post_mint_validation_service=None)
    definition, = build_post_mint_validation_tool_definitions(value)
    before = subject[0].serialize()
    response = json.loads(definition.handler(None, arguments(subject[2]))[0].text)
    assert response["ok"] is False
    assert response["error"] == "ValueError"
    assert subject[0].serialize() == before


def test_canonical_bind_replaces_service_and_uses_new_window(wired):
    subject, server, reference, *_ = wired
    first = dispatch(server, arguments(subject[2]))
    assert first["ok"]
    previous_service = reference.current().verification_context.post_mint_validation_service
    bound = json.loads(server.dispatch(
        "bind_campaign", {"campaign_id": subject[2].campaign_id})[0].text)
    assert bound["ok"]
    current_service = reference.current().verification_context.post_mint_validation_service
    assert current_service is not previous_service
    assert reference.current().values.to_date == "2021-01-01"
    before = subject[0].serialize()
    assert dispatch(server, arguments(subject[2]))["ok"] is False
    assert subject[0].serialize() == before
    assert dispatch(server, arguments(subject[2], idempotency_key="after-bind"))["ok"]
    row = subject[0].execute(
        "SELECT subject_json FROM post_mint_validation_grants WHERE idempotency_key='after-bind'",
    ).fetchone()
    pins = json.loads(row[0])
    assert pins["to_date"] == reference.current().values.to_date
    assert pins["smoke_minimum"] == reference.current().values.min_trades


def test_canonical_campaign_switch_uses_new_native_profile_and_subject(
    wired, tmp_path, monkeypatch,
):
    subject, server, reference, *_ = wired
    conn, _, first_version, *_ = subject
    assert dispatch(server, arguments(first_version))["ok"]
    second_campaign = CampaignRepository(conn).create(
        campaign_id="second-native-campaign", spec_json='{"symbol":"EURUSD","timeframe":"M15"}',
        limits=native._LIMITS, train_start_utc="2023-01-01T00:00:00Z",
        train_end_utc="2024-01-01T00:00:00Z", validation_start_utc="2024-01-01T00:00:00Z",
        validation_end_utc="2024-06-01T00:00:00Z", oos_start_utc="2024-06-01T00:00:00Z",
        oos_end_utc="2025-01-01T00:00:00Z", created_at_utc="2020-01-01T00:00:00Z",
    )
    monkeypatch.setattr(native, "_campaign", lambda connection: second_campaign)
    original_receipt = native._write_receipt

    def second_binary(root, design_id, strategy_id):
        original_receipt(root, design_id, strategy_id)
        path = native._ex5_path(root, design_id, strategy_id)
        # Generation code authority correctly requires distinct binary identity.
        path.write_bytes(b"second-native-synthetic-binary")
        native.verification_module._write_compile_receipt(
            path.parent.parent, design_id, strategy_id,
            hash_ea_source(path.with_suffix(".mq5")), hashlib.sha256(path.read_bytes()).hexdigest(),
        )

    monkeypatch.setattr(native, "_write_receipt", second_binary)
    _, second_version = native._published(
        conn, tmp_path, design_id="second-native-design", candidate_id="second-native-candidate",
        strategy_id="second-native-strategy",
    )
    # A second captured profile, not a caller-selected tool argument.
    profile_json = conn.execute(
        "SELECT profile_json FROM tester_execution_profiles WHERE id=?",
        (subject[5].profile_id,),
    ).fetchone()[0]
    fields = json.loads(profile_json)
    fields["deposit"]["value"] = 20000.0
    canonical = json.dumps(fields, sort_keys=True, separators=(",", ":"))
    profiles = ExecutionProfileRepository(conn)
    projection = profiles.bind_once(
        second_campaign.id, profile=CampaignExecutionProfileInput(
            2, 4, canonical, hashlib.sha256(canonical.encode()).hexdigest()),
        recorded_at_utc="2020-01-01T00:00:00Z",
    )
    conn.executemany(
        "INSERT INTO execution_profile_fields VALUES (?,?,?,?,?,?,?)",
        [(projection.profile_id, name, json.dumps(field["value"], separators=(",", ":")),
          field["source_kind"], field["source_identity"], field["captured_at"],
          field["verification"]) for name, field in fields.items()],
    )
    conn.commit()
    original = subject[6]
    mission = MissionRepository(conn).authorize(
        "d" * 64, original.authorization_json, original.expires_at_utc,
    )
    request = conn.execute(
        "INSERT INTO research_requests(request_id,campaign_id,original_instruction,"
        "instruction_sha256,normalized_request_json,assumptions_json,ambiguities_json,"
        "provider_metadata_json,execution_mode,stage,created_at_utc,updated_at_utc) "
        "VALUES('second-request',?,'fixture',?,'{}','[]','[]','{}','AUTOMATIC',"
        "'REQUEST_VALIDATED','2020-01-01T00:00:00Z','2020-01-01T00:00:00Z') RETURNING id",
        (second_campaign.id, "a" * 64),
    ).fetchone()[0]
    MissionRepository(conn).bind_authorization(mission.mission_id, second_campaign.id, request)
    # The first campaign's live context cannot resolve this foreign native chain.
    before = conn.serialize()
    refused = dispatch(server, arguments(second_version, idempotency_key="second-intent"))
    assert refused["ok"] is False
    assert conn.serialize() == before
    bound = json.loads(server.dispatch(
        "bind_campaign", {"campaign_id": second_campaign.campaign_id})[0].text)
    assert bound["ok"]
    before = old_history(conn)
    response = dispatch(server, arguments(second_version, idempotency_key="second-intent"))
    assert response["ok"]
    pins = json.loads(conn.execute(
        "SELECT subject_json FROM post_mint_validation_grants WHERE grant_id=?",
        (response["grant_id"],),
    ).fetchone()[0])
    assert pins["campaign_id"] == second_campaign.campaign_id
    assert pins["profile_id"] == projection.profile_id != subject[5].profile_id
    assert pins["profile_sha256"] == projection.profile_sha256 != subject[5].profile_sha256
    assert pins["mission_id"] == mission.mission_id
    assert pins["from_date"] == reference.current().values.from_date == "2023-01-01"
    assert pins["to_date"] == reference.current().values.to_date == "2024-01-01"
    assert old_history(conn) == before


def test_audit_mode_has_no_grant_tool(fake_mt5):
    server = RtbMcpServer(_terminal_config(Mode.AUDIT_READONLY, "audit"), _connected(fake_mt5))
    assert TOOL not in server.tool_names
    with pytest.raises(ToolNotFoundError):
        server.dispatch(TOOL, {})
