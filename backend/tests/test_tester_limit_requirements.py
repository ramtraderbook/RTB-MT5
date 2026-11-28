"""Offline checks for the temporary fail-closed LIMIT source boundary."""

import pytest

from rtb.flow.limit_requirements import TESTER_LIMIT_CAPABILITY, bind_limit_requirement
from rtb.flow.models import CapabilityDefinition, CapabilityTier
from rtb.flow.staticcheck import StaticCheckCode, run_static_checks
from tests.test_flow_staticcheck import _ONE_PARAM_DESIGN

_SOURCE = b"Trade_PlaceOwnLimit(ctx); Trade_ServiceOwnLimits(ctx); Trade_FinalizeOwnLimits(ctx);"
_REQUIRED = _ONE_PARAM_DESIGN.model_copy(update={"required_capabilities": (
    CapabilityDefinition(name=TESTER_LIMIT_CAPABILITY, tier=CapabilityTier.AUDITED,
                         rationale="test"),
)})


def test_source_evidence_binds_exact_bytes_and_complete_design():
    evidence = bind_limit_requirement(_REQUIRED, _SOURCE)
    assert evidence is not None
    assert evidence.matches(_REQUIRED, _SOURCE)
    assert not evidence.matches(_REQUIRED, _SOURCE + b"\n")
    assert not evidence.matches(_REQUIRED.model_copy(update={"strategy_id": "other"}), _SOURCE)
    assert not evidence.matches(_REQUIRED.model_copy(update={"behavior": "different"}), _SOURCE)
    report = run_static_checks(_SOURCE.decode("utf-8"), _REQUIRED)
    assert any("LIMIT completion" in finding.message for finding in report.findings)
    assert bind_limit_requirement(_ONE_PARAM_DESIGN, b"void OnTick() {}") is None
    assert bind_limit_requirement(_ONE_PARAM_DESIGN, None) is None


@pytest.mark.parametrize("design,source", [
    (_REQUIRED, None),
    (_ONE_PARAM_DESIGN, _SOURCE),
    (_ONE_PARAM_DESIGN, b"// note\rTrade_PlaceOwnLimit(ctx);"),
    (_REQUIRED, b"Trade_PlaceOwnLimit(ctx); Trade_ServiceOwnLimits(ctx);"),
    (_REQUIRED, _SOURCE + b" InpRTBRequireLimitCompletion;"),
    (_REQUIRED, b'// Trade_PlaceOwnLimit Trade_ServiceOwnLimits Trade_FinalizeOwnLimits'),
    (_REQUIRED, _SOURCE + b' /*'),
    (_REQUIRED, b'\xff'),
])
def test_invalid_source_requirement_refuses(design, source):
    with pytest.raises(ValueError):
        bind_limit_requirement(design, source)


def test_comment_and_string_names_are_not_usage():
    assert bind_limit_requirement(
        _ONE_PARAM_DESIGN,
        b'// Trade_PlaceOwnLimit\n'
        b'string s = "Trade_ServiceOwnLimits InpRTBRequireLimitCompletion";',
    ) is None


def test_nonaudited_limit_capability_cannot_claim_source_evidence():
    custom = CapabilityDefinition(name=TESTER_LIMIT_CAPABILITY, tier=CapabilityTier.CUSTOM,
                                  rationale="test")
    design = _ONE_PARAM_DESIGN.model_copy(update={"required_capabilities": (custom,)})
    with pytest.raises(ValueError, match="audited"):
        bind_limit_requirement(design, _SOURCE)


def test_limit_identifier_in_macro_is_refused_without_dispatch_authority():
    report = run_static_checks(
        "#define PLACE Trade_PlaceOwnLimit\nvoid OnTick() {}", _ONE_PARAM_DESIGN
    )
    assert any(
        finding.code == StaticCheckCode.TRADE_BYPASS
        and "LIMIT completion" in finding.message
        for finding in report.findings
    )
