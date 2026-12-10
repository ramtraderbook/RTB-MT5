"""Offline checks for the EA31337 MA preparation."""
import ast
import json
import re
import subprocess
import sys
from pathlib import Path

from rtb.dependency_timeframes import timeframe_portable
from rtb.flow.models import StrategyDesign
from rtb.flow.staticcheck import run_static_checks
from rtb.flow.validator import validate_strategy_design_for_registration
from rtb.optimization.grid import generate_optimization_grid
from rtb.orchestrator.bootstrap import load_pipeline_config_file
from rtb.sensitivity.grid import generate_perturbation_grid

ROOT = Path(__file__).parents[1]
SOURCE = ROOT / "mql5/strategies/ea31337_ma/ea31337_ma.mq5"
DESIGN = SOURCE.with_name("design.example.json")
MISSIONS = ROOT.parents[2] / "backend/var/missions"


def test_approved_cost_ceilings():
    missions = ROOT.parents[2] / "backend/var/missions"
    for tf, ceiling in (("m15", (4, 8.4)), ("h1", (5, 8.8))):
        path = missions / f"20261207-eurusd-{tf}-ea31337-ma-002/preparation/validate_costs.py"
        tree = ast.parse(path.read_text(encoding="utf-8"))
        assignments = [node for node in tree.body if isinstance(node, ast.Assign)]
        values = {node.targets[0].id: ast.literal_eval(node.value) for node in assignments
                  if len(node.targets) == 1 and isinstance(node.targets[0], ast.Name)
                  and node.targets[0].id == "CEILINGS"}
        assert values["CEILINGS"]["EURUSD"] == ceiling


def test_cross_market_preparations():
    ceilings = {"XAUUSD": (46, 114.6), "XTIUSD": (6, 129.7),
                "GBPUSD": (19, 7.8), "USDJPY": (16, 37)}
    for symbol, ceiling in ceilings.items():
        name = f"20261209-{symbol.lower()}-h1-ea31337-ma-001"
        mission = MISSIONS / name
        prep = json.loads((mission / "profile-preparation.json").read_text(encoding="utf-8"))
        auth = json.loads((mission / "authorization.json").read_text(encoding="utf-8"))
        assert prep["campaign_id"] == name and prep["symbol"] == symbol
        assert prep["period"] == "H1" and prep["screening_opt_in"] is False
        assert prep["train_start_utc"] == "2022-01-01T00:00:00Z"
        assert prep["train_end_utc"] == "2025-10-31T00:00:00Z"
        assert prep["oos_start_utc"] == "2025-11-01T00:00:00Z"
        assert prep["oos_end_utc"] == "2026-08-30T00:00:00Z"
        assert auth["allow_final_oos"] is True
        assert auth["prior_family_policy"] == auth["prior_family_unverified_policy"] == "stop"
        assert prep["spec"]["reference_capital"] == 10000
        assert prep["spec"]["risk_per_operation_usd"] == 50
        pipe = json.loads((mission / "config/pipeline.json").read_text(encoding="utf-8"))
        baseline = json.loads((MISSIONS / "20261207-eurusd-h1-ea31337-ma-002/config/pipeline.json")
                              .read_text(encoding="utf-8"))
        assert pipe == baseline and pipe["optimization"]["max_grid_points"] == 81
        assert pipe["oos_promotion_policy"] == "professional"
        assert pipe["execution_fidelity"]["name"] == "funnel-v1"
        risk = pipe["monte_carlo"]["risk_policy"]
        assert (risk["max_drawdown_pct"], risk["min_profit_p10_pct"],
                risk["ruin_critical_loss_pct"], risk["ruin_max_frequency_pct"]) == (25, 1, 75, 5)
        runner = json.loads((mission / "preparation/runner-template.json")
                            .read_text(encoding="utf-8"))["prepare"]
        assert runner["source_mode"] == "library"
        assert runner["candidate_id"] == name.removesuffix("001") + "c001"
        assert runner["library_declaration"]["symbol"] == symbol
        assert runner["drive_arguments"]["oos_spend_confirmed"] is True
        source = (mission / "preparation/validate_costs.py").read_text(encoding="utf-8")
        nodes = ast.parse(source).body
        values = next(ast.literal_eval(n.value) for n in nodes if isinstance(n, ast.Assign)
                      and isinstance(n.targets[0], ast.Name) and n.targets[0].id == "CEILINGS")
        assert values[symbol] == ceiling
        binding = (mission / "preparation/set_library.py").read_text(encoding="utf-8")
        assert "v-a3d7616c8cb12b7800092b8218fc665c" in binding
        assert "d80a7d003d76706e2a747ad2a6facd19669e008875113cf9a731eb1816dce0ab" in binding


def test_design_and_portable_static_checks():
    design = StrategyDesign.model_validate_json(DESIGN.read_text(encoding="utf-8"))
    validate_strategy_design_for_registration(design)
    source = SOURCE.read_text(encoding="utf-8")
    assert timeframe_portable(source)
    report = run_static_checks(source, design, require_dependency_declarations=True)
    assert report.passed, report
    for token in (
        "iMA(_Symbol,PERIOD_CURRENT",
        "Trade_OpenLongChecked",
        "Trade_OpenShortChecked",
        "Trade_CloseAllOwn",
        "Risk_LotForCashRisk",
        "EMPTY_VALUE",
    ):
        assert token in source


def test_weighted_price_and_ma_method_fixed_defaults():
    paths = [
        DESIGN,
        MISSIONS / "20261207-eurusd-m15-ea31337-ma-002/preparation/design.json",
    ]
    for path in paths:
        design = StrategyDesign.model_validate_json(path.read_text(encoding="utf-8"))
        params = {p.name: p for p in design.parameters}
        for name, value in (("AppliedPrice", 7), ("MaMethod", 3)):
            param = params[name]
            assert (param.default, param.minimum, param.maximum, param.optimizable) == (
                value, value, value, False
            )
    h1_builder = MISSIONS / (
        "20261207-eurusd-h1-ea31337-ma-002/preparation/build_submission.py"
    )
    builder = h1_builder.read_text(encoding="utf-8")
    assert "20261207-eurusd-m15-ea31337-ma-002" in builder
    assert 'SOURCE.parent / "design.json"' in builder


def test_approved_grid_contract():
    design = StrategyDesign.model_validate_json(DESIGN.read_text(encoding="utf-8"))
    params = {p.name: p for p in design.parameters}
    for name, expected in {
        "MaPeriod": (26, 14, 38, 6),
        "OpenLevelPips": (0.2, 0, 0.4, 0.1),
        "CloseLossPips": (80, 20, 140, 20),
        "CloseTimeBars": (30, 10, 50, 10),
    }.items():
        p = params[name]
        assert (p.default, p.minimum, p.maximum, p.step) == expected


def test_source_is_chart_relative_and_checks_closed_bar_inputs():
    source = SOURCE.read_text(encoding="utf-8")
    assert not re.search(r"EURUSD|PERIOD_(M|H|D|W)\d*\b|D'\d{4}", source)
    for fragment in (
        "CopyBuffer(g_ma,0,1,3,ma)==3",
        "iOpen(_Symbol,PERIOD_CURRENT,i+1)",
        "i<3 && valid",
        "!MathIsValidNumber(ma[i])",
        "!MathIsValidNumber(op[i])",
        "ma[i]==EMPTY_VALUE",
        "op[i]==EMPTY_VALUE",
        "if(!valid)",
        "ma[0]>ma[1] && ma[1]>ma[2]",
        "ma[0]<ma[1] && ma[1]<ma[2]",
        "Trade_OpenLongChecked(g_ctx,lot,sl,tp)",
        "Trade_OpenShortChecked(g_ctx,lot,sl,tp)",
        "Trade_CloseAllOwn(g_ctx)!=1",
    ):
        assert fragment in source
    assert not re.search(r"\b(?:OrderSend|OrderSendAsync|PositionClose)\s*\(", source)


def test_mission_profiles_and_grid():
    design = StrategyDesign.model_validate_json(DESIGN.read_text(encoding="utf-8"))
    params = {p.name: p.default for p in design.parameters}
    for tf in ("m15", "h1"):
        suffix = "002"
        mission = MISSIONS / f"20261207-eurusd-{tf}-ea31337-ma-{suffix}"
        prep = json.loads((mission / "profile-preparation.json").read_text(encoding="utf-8"))
        auth = json.loads((mission / "authorization.json").read_text(encoding="utf-8"))
        pipe = load_pipeline_config_file(mission / "config/pipeline.json")
        assert prep["campaign_id"] == mission.name
        assert prep["period"] == tf.upper() and prep["symbol"] == "EURUSD"
        assert prep["spec"]["reference_capital"] == 10000
        assert prep["spec"]["risk_per_operation_usd"] == 50
        assert prep["screening_opt_in"] is False
        assert (prep["train_start_utc"], prep["train_end_utc"]) == (
            "2022-01-01T00:00:00Z", "2025-10-31T00:00:00Z"
        )
        assert (prep["oos_start_utc"], prep["oos_end_utc"]) == (
            "2025-11-01T00:00:00Z", "2026-08-30T00:00:00Z"
        )
        assert auth["allow_final_oos"] is True
        assert auth["prior_family_policy"] == auth["prior_family_unverified_policy"] == "stop"
        raw_pipeline = json.loads((mission / "config/pipeline.json").read_text(encoding="utf-8"))
        assert raw_pipeline["oos_promotion_policy"] == "professional"
        assert raw_pipeline["execution_fidelity"]["name"] == "funnel-v1"
        risk = raw_pipeline["monte_carlo"]["risk_policy"]
        assert (risk["max_drawdown_pct"], risk["min_profit_p10_pct"],
                risk["ruin_critical_loss_pct"], risk["ruin_max_frequency_pct"]) == (25, 1, 75, 5)
        points = generate_optimization_grid(params, pipe.optimization)
        assert len(points) == 81
        for name, expected in {
            "MaPeriod": {20, 26, 32}, "OpenLevelPips": {0.1, 0.2, 0.3},
            "CloseLossPips": {40, 80, 120}, "CloseTimeBars": {20, 30, 40},
        }.items():
            assert {round(p.params[name], 4) for p in points} == expected
        for point in points:
            assert len(generate_perturbation_grid(point.params, pipe.sensitivity)) == 9
        costs = (mission / "preparation/validate_costs.py").read_text(encoding="utf-8")
        assert ('CEILINGS = {"EURUSD": (4, 8.4)}' if tf == "m15" else
                'CEILINGS = {"EURUSD": (5, 8.8)}') in costs
        assert '(0, 4, 0, 8.4)' in costs


def test_runner_templates_and_operator_flow():
    missions = MISSIONS
    for tf in ("m15", "h1"):
        suffix = "002"
        mission = missions / f"20261207-eurusd-{tf}-ea31337-ma-{suffix}"
        runner = json.loads((mission / "runner-prepare.json").read_text(encoding="utf-8"))[
            "prepare"
        ]
        assert runner["source_mode"] == ("authored" if tf == "m15" else "library")
        assert runner["candidate_id"] == mission.name.removesuffix(suffix) + "c" + suffix
        assert runner["drive_arguments"]["oos_spend_confirmed"] is True
        if tf == "h1":
            assert (mission / "config/pipeline-ready.json").is_file()
        for name in ("build_submission.py", "validate_costs.py"):
            assert (mission / "preparation" / name).is_file()
        if tf == "h1":
            decl = runner["library_declaration"]
            assert decl["version_id"] == "v-a3d7616c8cb12b7800092b8218fc665c"
            assert decl["expected_manifest_sha256"] == (
                "d80a7d003d76706e2a747ad2a6facd19669e008875113cf9a731eb1816dce0ab"
            )
            assert decl["profile_id"] is not None and decl["evaluation_windows"]
            assert decl["requested_inputs"]["MaPeriod"] == 26
            assert decl["requested_inputs"]["OpenLevelPips"] == 0.2
            assert (mission / "preparation/set_library.py").is_file()
            assert (mission / "preparation/register_exact_version.py").is_file()
        else:
            assert (mission / runner["source_path"]).read_bytes() == SOURCE.read_bytes()
    for name in ("run_m15_002.sh", "register_m15.sh", "run_h1_002.sh", "cumulative_table.py",
                 "batch_preflight.py"):
        assert (missions / f"ea31337_ma_{name}").is_file()
    h1 = (missions / "ea31337_ma_run_h1_002.sh").read_text(encoding="utf-8")
    assert 'set_library.py" --check' in h1
    assert "validate_costs.py" in h1 and "rtb.doctor" in h1


def test_cumulative_table_marks_selected_pending_mission(tmp_path):
    script = MISSIONS / "ea31337_ma_cumulative_table.py"
    copy = tmp_path / script.name
    copy.write_text(script.read_text(encoding="utf-8"), encoding="utf-8")
    for mission in (
        "20261207-eurusd-m15-ea31337-ma-002",
        "20261207-eurusd-h1-ea31337-ma-001",
        *(f"20261209-{sym}-h1-ea31337-ma-001" for sym in ("xauusd", "xtiusd", "gbpusd", "usdjpy")),
    ):
        folder = tmp_path / mission / "config"
        folder.mkdir(parents=True)
        (folder / "pipeline.json").write_text("{}", encoding="utf-8")
    result = subprocess.run(
        [sys.executable, "-B", "-X", "utf8", str(copy), "--new",
         "20261207-eurusd-m15-ea31337-ma-002"],
        capture_output=True, text=True, encoding="utf-8", check=False,
    )
    assert result.returncode == 0, result.stderr
    assert "| ▶ EURUSD | M15 | en curso |" in result.stdout
    assert "| EURUSD | H1 | en curso |" in result.stdout
    for symbol in ("XAUUSD", "XTIUSD", "GBPUSD", "USDJPY"):
        assert f"| {symbol} | H1 | en curso |" in result.stdout
    assert result.stdout.count("▶") == 1
    assert result.stderr == ""
