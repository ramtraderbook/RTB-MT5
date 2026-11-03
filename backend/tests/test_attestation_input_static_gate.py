"""S4/S5: a source missing a kernel input keeps its structured static rejection.

The MCP mint path instruments and compiles before its blocking static check, so
the observer must never introduce a reference to a kernel input the authored
source does not declare (independent verification of 9e35636e reproduced the
regression). The compiler here models only that one undeclared reference; it is
not native compilation.
"""

from rtb.flow.verification import freeze_and_mint
from rtb.storage import db
from rtb.tester.errors import CompileError
from tests import test_flow_verification as support
from tests.test_production_path_integration import _bind_profile_to_campaign


def test_missing_kernel_input_keeps_structured_static_rejection(tmp_path):
    path = tmp_path / "probe.sqlite"
    conn = db.connect(path)
    design = support._design()
    source = "\n".join(
        line
        for line in support._GOOD_SOURCE.splitlines()
        if "input double InpRiskPerTrade" not in line
    )
    assert "input double InpRiskPerTrade" not in source
    source += "\n// RTB_DEPENDENCY iMA PERIOD_M15 g_ma_handle 0 1 10\n"
    campaign = support._register_and_author(
        conn, tmp_path, design=design, design_id="missing-kernel", source=source
    )
    _bind_profile_to_campaign(path, campaign)
    support._write_fake_ex5(tmp_path, "missing-kernel", design.strategy_id)

    def compile_fn(compiled_path):
        if 'StringFormat("%.17g",InpRiskPerTrade)' in compiled_path.read_text(encoding="utf-8"):
            raise CompileError("undeclared InpRiskPerTrade in observer")
        return support._default_compile_fn(compiled_path)

    try:
        result = freeze_and_mint(
            support._verification_workspace(conn, tmp_path),
            support._make_deps(compile_fn=compile_fn),
            design_id="missing-kernel",
            campaign_id=campaign.campaign_id,
            candidate_id="missing-kernel-candidate",
            now_utc="2020-02-02T00:00:00Z",
            usage_fn=support._usage_fn,
            generation=1,
            complexity_score=1.0,
        )
        assert result["status"] == "rejected"
        assert result["stage"] == "static"
    finally:
        conn.close()


def test_inactive_kernel_declaration_keeps_static_rejection(tmp_path, monkeypatch):
    """Round-2 verifier regression: a declaration inside an inactive #ifdef."""
    register = support._register_and_author

    def with_inactive_declaration(*args, **kwargs):
        source = kwargs["source"]
        assert "RTB_ABSENT_INPUT_FLAG" not in source
        kwargs["source"] = source + (
            "\n#ifdef RTB_ABSENT_INPUT_FLAG\ninput double InpRiskPerTrade=50.0;\n#endif\n"
        )
        return register(*args, **kwargs)

    monkeypatch.setattr(support, "_register_and_author", with_inactive_declaration)
    test_missing_kernel_input_keeps_structured_static_rejection(tmp_path)
