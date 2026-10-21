"""Pure preparation regression; no native execution or profitability proof."""
from __future__ import annotations

import hashlib
import json
from dataclasses import replace
from itertools import product
from pathlib import Path

import pytest

from rtb.campaign.usage import strategy_complexity
from rtb.flow.diagnostics import SignalDecision
from rtb.flow.models import StrategyDesign
from rtb.flow.semantics import evaluate_semantics, reaches_the_evidence_floor
from rtb.flow.staticcheck import run_static_checks
from rtb.flow.validator import validate_strategy_design_for_registration
from tests.test_flow_semantics import _record

ROOT = Path(__file__).resolve().parents[2]
OLD = ROOT / 'config/strategy-20261015-xauusd-h1-bb-atr-r2-001.json'
NEW = ROOT / 'config/research-20261016-xauusd-h1-bb-atr-r2-admission/strategy-design.json'
SOURCE = ROOT / 'config/research-20261015-xauusd-h1-bb-atr-r2/strategy.mq5'


def designs():
    return tuple(StrategyDesign.model_validate_json(p.read_text()) for p in (OLD, NEW))


def test_exact_two_field_delta_and_preserved_artifacts():
    assert hashlib.sha256(OLD.read_bytes()).hexdigest() == (
        '39de1d8a75bfe651845f96371cdc20e6a0981c7d633a859c8d8422cbaf5b0fa3')
    assert hashlib.sha256(SOURCE.read_bytes()).hexdigest() == (
        'c6f8b0cb1cb9b97528d3c775d075a3856678cb734db67920c70e49e981d91afe')
    old, new = (json.loads(p.read_text()) for p in (OLD, NEW))
    expected = json.loads(OLD.read_text())
    changes = {
        'eligible-long-decision': 'expected_short_signal',
        'eligible-short-decision': 'expected_long_signal',
    }
    for example in expected['acceptance_examples']:
        if example['example_id'] in changes:
            field = changes[example['example_id']]
            assert example[field] is False
            example[field] = None
    assert new == expected  # Includes prose, domains, exits, tolerances and all other DTO values.
    assert old != new


def test_preparation_admission_before_any_writer():
    old, new = designs()
    assert strategy_complexity(old) == 102
    assert strategy_complexity(new) == 100
    frozen_maximum = 100
    assert strategy_complexity(old) > frozen_maximum
    assert strategy_complexity(new) <= frozen_maximum  # Pure check: no campaign/writer invoked.
    assert len(new.parameters) == 9
    assert len(new.required_capabilities) == 2
    assert len(new.acceptance_examples) == 9
    assert sum(len(e.conditions or {}) for e in new.acceptance_examples) == 61
    validate_strategy_design_for_registration(new)
    assert not run_static_checks(
        SOURCE.read_text(), new, require_dependency_declarations=True).findings


def signature(evaluation):
    # design metadata differs intentionally; compare operational semantic evidence instead.
    return (evaluation.outcome, evaluation.example_verdicts,
            evaluation.structural_violations, evaluation.records_observed,
            evaluation.records, evaluation.example_matched_sequences,
            reaches_the_evidence_floor(evaluation))


@pytest.mark.parametrize('domain', range(9))
def test_actual_semantics_bounded_record_matrix(domain):
    old, new = designs()
    conditions = dict(new.acceptance_examples[domain].conditions or {})
    variants = tuple(product(SignalDecision, (None, False, True)))
    streams = [()]
    streams.extend((variant,) for variant in variants)
    streams.extend(product(variants, repeat=2))
    for stream in streams:
        for distinct_bars in (False, True):
            records = tuple(_record(
                sequence=index + 1,
                bar_time=f'2024.01.02 {10 + (index if distinct_bars else 0):02d}:00:00',
                signal=signal, exit_reported=exit_reported,
                conditions=conditions, lot=0.0, max_positions=2,
            ) for index, (signal, exit_reported) in enumerate(stream))
            assert signature(evaluate_semantics(old, records)) == signature(
                evaluate_semantics(new, records))


def test_per_record_exclusivity_is_not_pair_wide_exclusivity():
    old, new = designs()
    assert set(SignalDecision) == {
        SignalDecision.NONE, SignalDecision.LONG, SignalDecision.SHORT}
    for design in (old, new):
        records = tuple(_record(
            sequence=index + 1, signal=signal, exit_reported=False, lot=0.0,
            max_positions=2, conditions=dict(design.acceptance_examples[index].conditions),
        ) for index, signal in enumerate((SignalDecision.LONG, SignalDecision.SHORT)))
        evaluation = evaluate_semantics(design, records)
        assert evaluation.example_verdicts['eligible-long-decision'].value == 'VERIFIED'
        assert evaluation.example_verdicts['eligible-short-decision'].value == 'VERIFIED'
        assert not reaches_the_evidence_floor(evaluation)  # Same bar is not repetition.
        repeated = records + tuple(replace(
            record, sequence=index + 3, bar_time='2024.01.02 11:00:00',
        ) for index, record in enumerate(records))
        assert reaches_the_evidence_floor(evaluate_semantics(design, repeated))
        contradictory = records + (_record(
            sequence=3, signal=SignalDecision.SHORT, exit_reported=False, lot=0.0,
            max_positions=2, conditions=dict(design.acceptance_examples[0].conditions),
        ),)
        assert evaluate_semantics(design, contradictory).example_verdicts[
            'eligible-long-decision'].value == 'REFUTED'
