"""T7a independent regression probes: S2/S3/S5; synthetic state only."""
import hashlib

import pytest

from tests import test_strategy_library_materialization as m
from tests import test_strategy_library_preview as p


def state(root):
    return {str(f.relative_to(root)): hashlib.sha256(f.read_bytes()).hexdigest()
            for f in root.rglob('*') if f.is_file()}


@pytest.mark.parametrize('lot,expected', [(0.1, 'compatible'), (0.015, 'incompatible')])
def test_original_lot_not_target_guess_and_missing_smoke_never_executes(
    tmp_path, lot, expected,
):
    original = p._design().model_copy(update={
        'risk': p._design().risk.model_copy(update={'fixed_lot': lot})})
    env = p._build_env(tmp_path, supported_inputs=p._FAST_PERIOD_ONLY_CONTRACT,
                       design=original, checks={'compile': 'passed', 'static': 'passed'})
    request = p._request(env, direction='LONG', requested_capital=p._DEPOSIT)
    before = state(tmp_path)
    answer = env.service().preview_reuse(request)
    volume = answer.criterion('volume_prerequisites')
    assert volume.status == expected
    assert volume.evidence['declared_lot_inputs'] == {}
    assert volume.evidence['pinned_lot_inputs'] == {'InpFixedLot': lot}
    assert not answer.qualified and not answer.executable
    assert state(tmp_path) == before
    print('PREVIEW', lot, volume.status, volume.reason, answer.blockers)


def test_absent_original_is_unknown_and_read_only(tmp_path):
    env = p._build_env(tmp_path)
    version = p._publish_version(tmp_path, env.conn, version_suffix='-independent-bare',
                                provenance=None, supported_inputs=p._FAST_PERIOD_ONLY_CONTRACT)
    env.conn.commit()
    request = p._request(env, version_id=version,
                        expected_manifest_sha256=(
                            env.service().get_version(version).version.manifest_sha256))
    before = state(tmp_path)
    answer = env.service().preview_reuse(request)
    assert answer.criterion('volume_prerequisites').status == 'unknown'
    assert not answer.executable
    assert state(tmp_path) == before
    print('MISSING_ORIGINAL', answer.criterion('volume_prerequisites').reason)


@pytest.mark.parametrize('case', ['explicit-equal', 'target-drift', 'missing', 'malformed'])
def test_omitted_or_invalid_inputs_refuse_without_changing_any_stored_byte(tmp_path, case):
    target = m._target_design()
    if case == 'target-drift':
        target = target.model_copy(update={
            'risk': target.risk.model_copy(update={'fixed_lot': 0.05})})
    env = m._materialization_env(tmp_path, target_design=target,
                                supported_inputs=m._CONTRACT_OMITTING_EVERY_KERNEL_INPUT)
    # Finish the fixture's first SQLite read before measuring refusal immutability.
    env.service().get_version(env.version_id)
    before = state(tmp_path)
    overrides = {'requested_inputs': {'FastPeriod': 10, 'InpFixedLot': 0.1}}
    if case == 'target-drift':
        overrides = {}
    elif case == 'missing':
        overrides = {'requested_inputs': None}
    elif case == 'malformed':
        overrides = {'requested_inputs': ['FastPeriod', 10]}
    with pytest.raises((m.StrategyLibraryMaterializationRefusedError,
                        m.StrategyLibraryPreviewContractError)) as refused:
        m._materialize(env, **overrides)
    assert state(tmp_path) == before
    assert not m._source_path(env).exists()
    print('REFUSAL', case, type(refused.value).__name__, str(refused.value))


def test_inherited_pin_materializes_only_source_not_native_target_proof(tmp_path):
    env = m._materialization_env(tmp_path,
                                supported_inputs=m._CONTRACT_OMITTING_EVERY_KERNEL_INPUT)
    result = m._materialize(env)
    assert m._source_path(env).read_bytes() == m._MATERIALIZED_SOURCE
    assert m._linked_effective_inputs(env)['InpFixedLot'] == 0.1
    target = m._workspace_root(env) / m._TARGET_DESIGN_ID
    assert not list(target.rglob('*.ex5'))
    assert not list(target.rglob('compile-receipt.json'))
    print('SOURCE_ONLY', result.version_id)
