"""The observer attests every input the dispatch authority names (library reuse).

A linked library-reuse dispatch authorizes the design parameters PLUS the
kernel-reserved inputs (including the target-owned magic), while the
instrumented observer used to serialize only the design parameters. The exact
equality in `IndependentRunObserver._verify_actual` therefore refused every
attested Model4 dispatch of a reused candidate. These tests pin the corrected
contract: the observer also reports the kernel inputs, every authorized input
must be observed with exactly that value, and only a kernel-reserved input may
be observed without being named by the authority.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from rtb.flow.generation import observer_input_kinds
from rtb.flow.models import StrategyDesign
from rtb.flow.staticcheck import _RESERVED_INPUT_TYPES
from rtb.flow.validator import RESERVED_INPUT_NAMES
from rtb.tester.attestation import (
    KERNEL_INPUT_TYPES,
    IndependentRunObserver,
    TickAttestationError,
    mql_tick_attestation_source,
)
from rtb.tester.receipt import EffectiveRunInputs

_DESIGN_PARAMETERS = {
    "InpAtrPeriod": 14,
    "InpMacdFast": 14,
    "InpMacdSignal": 9,
    "InpMacdSlow": 21,
    "InpRsiMidline": 50.0,
}
_KERNEL_VALUES = {
    "InpDiagnosticMode": False,
    "InpFixedLot": 0.0,
    "InpMagicNumber": 7,
    "InpMaxPositions": 1,
    "InpRiskPerTrade": 50.0,
}
_H1 = 16385


def _observer(parameters: dict[str, object]) -> IndependentRunObserver:
    return IndependentRunObserver(
        Path("tester.log"),
        None,
        "XAUUSD",
        -1,
        "a" * 64,
        "attempt-1",
        4,
        (),
        expected_inputs=EffectiveRunInputs(
            "H1",
            json.dumps(parameters, sort_keys=True, separators=(",", ":")),
            "2022-01-01T00:00:00Z",
            "2025-10-31T00:00:00Z",
        ),
    )


def _start(inputs: dict[str, object], period: int = _H1) -> dict[str, object]:
    return {"actual": {"inputs": inputs, "period": period}}


def test_linked_reuse_authority_with_kernel_inputs_matches_the_full_observation() -> None:
    authority = {**_DESIGN_PARAMETERS, **_KERNEL_VALUES}
    _observer(authority)._verify_actual(_start(dict(authority)))


def test_authored_authority_accepts_observed_kernel_inputs_it_does_not_name() -> None:
    observed = {**_DESIGN_PARAMETERS, **_KERNEL_VALUES}
    _observer(dict(_DESIGN_PARAMETERS))._verify_actual(_start(observed))


def test_an_authorized_input_that_was_not_observed_is_refused() -> None:
    authority = {**_DESIGN_PARAMETERS, **_KERNEL_VALUES}
    with pytest.raises(TickAttestationError, match="observed parameters or period differ"):
        _observer(authority)._verify_actual(_start(dict(_DESIGN_PARAMETERS)))


@pytest.mark.parametrize(
    ("name", "value"),
    [("InpMagicNumber", 8), ("InpRiskPerTrade", 75.0), ("InpMacdFast", 12)],
)
def test_an_observed_value_differing_from_the_authority_is_refused(
    name: str, value: object
) -> None:
    authority = {**_DESIGN_PARAMETERS, **_KERNEL_VALUES}
    with pytest.raises(TickAttestationError, match="observed parameters or period differ"):
        _observer(authority)._verify_actual(_start({**authority, name: value}))


def test_an_observed_non_kernel_input_the_authority_does_not_name_is_refused() -> None:
    observed = {**_DESIGN_PARAMETERS, **_KERNEL_VALUES, "InpUnexpected": 3}
    with pytest.raises(TickAttestationError, match="observed parameters or period differ"):
        _observer(dict(_DESIGN_PARAMETERS))._verify_actual(_start(observed))


def test_a_different_observed_period_is_still_refused() -> None:
    authority = {**_DESIGN_PARAMETERS, **_KERNEL_VALUES}
    with pytest.raises(TickAttestationError, match="observed parameters or period differ"):
        _observer(authority)._verify_actual(_start(dict(authority), period=16388))


def test_non_object_observed_inputs_are_refused() -> None:
    with pytest.raises(TickAttestationError, match="observed parameters or period differ"):
        _observer(dict(_DESIGN_PARAMETERS))._verify_actual(_start([]))  # type: ignore[arg-type]


def test_kernel_input_types_agree_with_the_static_contract() -> None:
    assert KERNEL_INPUT_TYPES == _RESERVED_INPUT_TYPES
    assert set(KERNEL_INPUT_TYPES) == set(RESERVED_INPUT_NAMES)


def test_observer_serializes_long_inputs_as_integers() -> None:
    source = mql_tick_attestation_source({"InpMagicNumber": "long"})
    assert '"\\"InpMagicNumber\\":"+IntegerToString(InpMagicNumber)' in source


def _design() -> StrategyDesign:
    from tests.funnel_test_support import synthetic_design_json

    return StrategyDesign.model_validate_json(synthetic_design_json(strategy_id="kernel-inputs"))


_KERNEL_DECLARATIONS = """
input long InpMagicNumber = 1;
input int InpMaxPositions = 1;
input double InpRiskPerTrade = 50.0;
input double InpFixedLot = 0.0;
input bool InpDiagnosticMode = false;
"""


def test_observer_input_kinds_cover_design_parameters_and_kernel_inputs() -> None:
    design = _design()
    kinds = observer_input_kinds(design, _KERNEL_DECLARATIONS)
    expected = {
        parameter.name: {"integer": "int", "float": "double"}.get(
            parameter.type.value, parameter.type.value
        )
        for parameter in design.parameters
    }
    assert kinds == {**expected, **KERNEL_INPUT_TYPES}


def test_every_input_a_linked_reuse_dispatch_authorizes_is_observed() -> None:
    """The real linked dispatch map and the real observer kinds agree.

    Builds the linked effective inputs exactly as materialization does, overlays
    the optimizer-selected design parameters and the target-owned magic through
    the production dispatch seam, then feeds an observation of every input the
    observer reports back to the verifier.
    """
    from rtb.orchestrator.preflight import _dispatch_parameters
    from rtb.strategy_library.materialization import _effective_inputs

    design = _design()
    linked = {**_effective_inputs(design, {}), "InpMagicNumber": 7}
    declared = frozenset(parameter.name for parameter in design.parameters)
    selected = {parameter.name: parameter.default for parameter in design.parameters}
    authority = _dispatch_parameters(selected, 7, linked, declared)

    kinds = observer_input_kinds(design, _KERNEL_DECLARATIONS)
    assert set(authority) <= set(kinds)
    observed = {name: authority[name] for name in kinds}
    _observer(authority)._verify_actual(_start(observed))


@pytest.mark.parametrize(
    "source",
    [
        _KERNEL_DECLARATIONS.replace("input double InpRiskPerTrade = 50.0;\n", ""),
        _KERNEL_DECLARATIONS.replace("input double InpRiskPerTrade", "input int InpRiskPerTrade"),
        _KERNEL_DECLARATIONS + "input double InpRiskPerTrade = 25.0;\n",
        _KERNEL_DECLARATIONS.replace(
            "input double InpRiskPerTrade = 50.0;", "// input double InpRiskPerTrade = 50.0;"
        ),
    ],
    ids=["missing", "mistyped", "duplicated", "commented"],
)
def test_an_unsound_kernel_declaration_is_never_referenced_by_the_observer(source: str) -> None:
    kinds = observer_input_kinds(_design(), source)
    assert "InpRiskPerTrade" not in kinds
    assert set(KERNEL_INPUT_TYPES) - {"InpRiskPerTrade"} <= set(kinds)
    assert "InpRiskPerTrade" not in mql_tick_attestation_source(kinds)


def test_an_authority_naming_an_unobserved_kernel_input_is_refused() -> None:
    authority = {**_DESIGN_PARAMETERS, **_KERNEL_VALUES}
    observed = {name: value for name, value in authority.items() if name != "InpRiskPerTrade"}
    with pytest.raises(TickAttestationError, match="observed parameters or period differ"):
        _observer(authority)._verify_actual(_start(observed))
