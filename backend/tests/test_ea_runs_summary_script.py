from __future__ import annotations

import hashlib
import importlib.util
import json
import sqlite3
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

SCRIPT = Path(__file__).parents[2] / "scripts" / "ea_runs_summary.py"


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _new_db(path: Path):
    from rtb.storage import db
    from rtb.storage.repositories import StrategyRepository

    path.parent.mkdir(parents=True, exist_ok=True)
    conn = db.connect(path)
    StrategyRepository(conn).register(
        strategy_id="s",
        version=1,
        magic_number=1,
        symbol="EURUSD",
        timeframe="H1",
        created_at_utc="2020-01-01T00:00:00Z",
    )
    return conn


def _seed_version(
    conn,
    *,
    version_id: str,
    library_strategy_id: str,
    source_sha: str,
    provenance_sha: str,
) -> str:
    from rtb.storage.strategy_library import (
        LibraryDependency,
        LibraryDependencyManifest,
        LibrarySupportedInput,
        build_version_manifest,
        version_manifest_payload,
    )

    if conn.execute(
        "SELECT 1 FROM strategy_library_strategies WHERE library_strategy_id=?",
        (library_strategy_id,),
    ).fetchone() is None:
        conn.execute(
            "INSERT INTO strategy_library_strategies "
            "(library_strategy_id,name,description,created_at_utc) VALUES (?,?,?,?)",
            (library_strategy_id, "Fixture strategy", "Fixture strategy", "2020-01-01T00:00:00Z"),
        )
    manifest = build_version_manifest(
        library_strategy_id=library_strategy_id,
        version_id=version_id,
        description="Fixture immutable version",
        source_sha256=source_sha,
        dependencies=LibraryDependencyManifest(
            kernel_version="1.0.0",
            dependencies=(
                LibraryDependency(path="Include/RTB/Context.mqh", sha256="a" * 64),
            ),
        ),
        supported_inputs=(
            LibrarySupportedInput(name="InpRiskUsd", kind="float", required=True, minimum=0.01),
        ),
        provenance_sha256=provenance_sha,
    )
    payload = version_manifest_payload(manifest)
    conn.execute(
        "INSERT INTO strategy_library_versions (version_id, library_strategy_id, "
        "registration_request_id, description, source_sha256, dependencies_json, "
        "dependencies_sha256, supported_inputs_json, supported_inputs_sha256, "
        "provenance_sha256, manifest_json, manifest_sha256, created_at_utc) "
        "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (
            version_id,
            library_strategy_id,
            f"req-{version_id}",
            manifest.description,
            source_sha,
            payload.dependencies_json,
            payload.dependencies_sha256,
            payload.supported_inputs_json,
            payload.supported_inputs_sha256,
            provenance_sha,
            payload.manifest_json,
            payload.manifest_sha256,
            "2020-01-01T00:00:00Z",
        ),
    )
    conn.commit()
    return payload.manifest_sha256


def _campaign(conn, campaign_id: str, *, symbol: str, timeframe: str, candidate_id=None,
              candidate_state=None, design_id=None):
    from rtb.storage.strategy_designs import StrategyDesignRepository
    from tests.test_campaign_machine import _make_candidate, make_v4_campaign

    campaign = make_v4_campaign(conn, campaign_id)
    design_id = design_id or f"design-{campaign_id}"
    StrategyDesignRepository(conn).draft(
        campaign_id=campaign.id,
        design_id=design_id,
        design_json=json.dumps({
            "schema_version": 2,
            "strategy_id": design_id,
            "market": {"symbol": symbol, "timeframe": timeframe},
        }),
        created_at_utc="2020-01-01T00:00:00Z",
    )
    candidate = None
    if candidate_id is not None:
        candidate = _make_candidate(
            conn, campaign.id, state=candidate_state or "OPTIMIZED", candidate_id=candidate_id,
        )
    return campaign, candidate, design_id


def _link_version(conn, *, campaign_row_id: int, version_id: str, manifest_sha: str,
                  link_id: str, candidate_row_id: int | None = None):
    inputs = "{}"
    conn.execute(
        "INSERT INTO strategy_library_evaluation_links (evaluation_link_id, version_id, "
        "manifest_sha256, campaign_id, design_id, candidate_id, symbol, timeframe, "
        "effective_inputs_json, effective_inputs_sha256, native_result_reference, "
        "created_at_utc) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
        (
            link_id,
            version_id,
            manifest_sha,
            campaign_row_id,
            None,
            candidate_row_id,
            None,
            None,
            inputs,
            _sha(inputs),
            None,
            "2020-01-02T00:00:00Z",
        ),
    )
    conn.commit()


def _bind_authored(conn, *, version_id: str, provenance_sha: str, source_sha: str,
                   design_id: str, campaign_public_id: str, candidate_public_id: str):
    context = "{}"
    detail = "{}"
    conn.execute(
        "INSERT INTO strategy_library_technical_evidence (evidence_id, version_id, "
        "provenance_sha256, check_kind, state, subject_source_sha256, subject_ex5_sha256, "
        "design_id, campaign_id, candidate_id, context_json, context_sha256, detail_json, "
        "detail_sha256, observed_at_utc, recorded_at_utc) "
        "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (
            f"ev-{design_id}",
            version_id,
            provenance_sha,
            "compile",
            "passed",
            source_sha,
            "b" * 64,
            design_id,
            campaign_public_id,
            candidate_public_id,
            context,
            _sha(context),
            detail,
            _sha(detail),
            "2020-01-02T00:00:00Z",
            "2020-01-02T00:00:00Z",
        ),
    )
    conn.commit()


def _bind_pending(conn, *, design_id: str, campaign_public_id: str, candidate_public_id: str,
                  library_strategy_id: str, provenance_sha: str, authored_source_sha: str):
    missing = "[]"
    conn.execute(
        "INSERT INTO strategy_library_registration_pending (pending_id, library_strategy_id, "
        "design_id, campaign_id, candidate_id, provenance_sha256, authored_source_sha256, "
        "missing_metadata_json, missing_metadata_sha256, reason, created_at_utc) "
        "VALUES (?,?,?,?,?,?,?,?,?,?,?)",
        (
            f"pending-{design_id}",
            library_strategy_id,
            design_id,
            campaign_public_id,
            candidate_public_id,
            provenance_sha,
            authored_source_sha,
            missing,
            _sha(missing),
            "operator confirmation pending",
            "2020-01-02T00:00:00Z",
        ),
    )
    conn.commit()


def _backtest(conn, *, run_hash: str, symbol: str, timeframe: str, closes: tuple[float, ...],
              profit_factor: float, max_drawdown_percent: float) -> int:
    from rtb.storage.repositories import BacktestOpeningRepository, BacktestRepository

    net = sum(closes)
    gross_profit = sum(value for value in closes if value > 0)
    gross_loss = sum(value for value in closes if value < 0)
    backtest_id = BacktestRepository(conn).create(
        run_hash=run_hash,
        strategy_id="s",
        strategy_version=1,
        magic_number=1,
        symbol=symbol,
        timeframe=timeframe,
        ingested_at_utc="2020-01-01T00:00:00Z",
        total_net_profit=net,
        gross_profit=gross_profit,
        gross_loss=gross_loss,
        profit_factor=profit_factor,
        expected_payoff=net / max(len(closes), 1),
        total_trades=len(closes),
        max_drawdown=5.0,
        max_drawdown_percent=max_drawdown_percent,
    ).id
    balance = 10000.0
    seq = 0
    for index, profit in enumerate(closes):
        for kind, direction, value in (
            ("buy", "in", 0.0),
            ("sell", "out", profit),
        ):
            seq += 1
            balance += value
            conn.execute(
                "INSERT INTO deals (backtest_id, seq, time_utc, deal_ticket, symbol, type, "
                "direction, volume, price, commission, swap, profit, balance) "
                "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    backtest_id,
                    seq,
                    f"2020-01-{index + 2:02d}T00:00:00Z",
                    seq,
                    symbol,
                    kind,
                    direction,
                    0.1,
                    1.0,
                    0.0,
                    0.0,
                    value,
                    balance,
                ),
            )
    BacktestOpeningRepository(conn).record(
        backtest_id=backtest_id,
        opening_balance=10000.0,
        opening_balance_at_utc="2020-01-01T00:00:00Z",
    )
    conn.commit()
    return backtest_id


def _record_is(conn, candidate, *, symbol: str, timeframe: str, run_hash: str,
               closes: tuple[float, ...] = (15.0, -5.0), profit_factor: float = 1.5,
               max_drawdown_percent: float = 12.5) -> int:
    from rtb.storage.campaigns import CandidateBacktestRepository

    backtest_id = _backtest(
        conn, run_hash=run_hash, symbol=symbol, timeframe=timeframe, closes=closes,
        profit_factor=profit_factor, max_drawdown_percent=max_drawdown_percent,
    )
    CandidateBacktestRepository(conn).record(
        candidate_id=candidate.id,
        stage="in-sample",
        backtest_id=backtest_id,
        recorded_at_utc="2020-01-02T00:00:00Z",
    )
    conn.commit()
    return backtest_id


def _record_oos(conn, campaign, candidate, *, symbol: str, timeframe: str, run_hash: str,
                closes: tuple[float, ...] = (25.0, 5.0), profit_factor: float = 2.5,
                max_drawdown_percent: float = 8.0) -> int:
    backtest_id = _backtest(
        conn, run_hash=run_hash, symbol=symbol, timeframe=timeframe, closes=closes,
        profit_factor=profit_factor, max_drawdown_percent=max_drawdown_percent,
    )
    conn.execute(
        "INSERT INTO oos_results (campaign_id, candidate_id, backtest_id, passed, "
        "metrics_json, recorded_at_utc) VALUES (?,?,?,?,?,?)",
        (campaign.id, candidate.id, backtest_id, 0, "{}", "2020-01-02T00:00:00Z"),
    )
    conn.commit()
    return backtest_id


def _reject(conn, campaign, candidate, *,
            reason: str = "optimization:rejected:profit:value=-1:threshold=0"):
    from rtb.storage.campaigns import TransitionLogRepository

    TransitionLogRepository(conn).append(
        campaign_id=campaign.id,
        candidate_id=candidate.id,
        from_state="OPTIMIZED",
        to_state="CANDIDATE_REJECTED",
        reason=reason,
        occurred_at_utc="2020-01-02T00:00:00Z",
    )
    conn.commit()


def _mission_transition(conn, *, state: str, measured_outcome: str | None = None,
                        mission_id: str = "mission-1",
                        expires_at_utc: str = "2099-01-01T00:00:00+00:00"):
    from rtb.storage.schema import mission_write_authority

    with mission_write_authority(conn):
        conn.execute(
            "INSERT INTO unattended_missions (mission_id, digest, state, readiness, "
            "measured_outcome, pending_action, authorization_json, expires_at_utc) "
            "VALUES (?,?,?,?,?,?,?,?)",
            (
                mission_id,
                _sha(mission_id),
                state,
                "ready_for_pipeline_admission",
                measured_outcome,
                None,
                "{}",
                expires_at_utc,
            ),
        )
        conn.execute(
            "INSERT INTO unattended_mission_transitions (mission_id, ordinal, from_state, "
            "to_state, readiness, measured_outcome, effect_id, recorded_at_utc) "
            "VALUES (?,?,?,?,?,?,?,?)",
            (
                mission_id,
                1,
                "AUTHORIZED",
                state,
                "ready_for_pipeline_admission",
                measured_outcome,
                None,
                "2020-01-02T00:00:00Z",
            ),
        )
        conn.commit()


def _job(conn, *, campaign_public_id: str, candidate_public_id: str,
         state: str = "failed"):
    conn.execute(
        "INSERT INTO operator_jobs (id, kind, state, candidate_public_id, "
        "campaign_public_id, arguments_json, created_at_utc, finished_at_utc, "
        "exit_code, deadline_at_utc) VALUES (?,?,?,?,?,?,?,?,?,?)",
        (
            f"job-{campaign_public_id}",
            "drive",
            state,
            candidate_public_id,
            campaign_public_id,
            "{}",
            "2020-01-02T00:00:00Z",
            "2020-01-02T00:01:00Z",
            1 if state == "failed" else None,
            "2020-01-03T00:00:00Z",
        ),
    )
    conn.commit()


def _smoke_receipt(conn, *, campaign, design_id: str, subject_source_sha256: str,
                   subject_ex5_sha256: str, run_identity: str = "run-smoke-1"):
    receipt = {
        "campaign_id": campaign.campaign_id,
        "design_id": design_id,
        "observed_at_utc": "2020-01-02T00:00:00Z",
        "run_identity": run_identity,
        "strategy_id": design_id,
        "subject_ex5_sha256": subject_ex5_sha256,
        "subject_source_sha256": subject_source_sha256,
    }
    receipt_json = json.dumps(receipt, sort_keys=True, separators=(",", ":"))
    conn.execute(
        "INSERT INTO strategy_library_native_smoke_receipts (smoke_receipt_id, "
        "run_identity, phase, design_id, campaign_row_id, campaign_id, strategy_id, "
        "generation_attempt_id, subject_source_sha256, subject_ex5_sha256, "
        "receipt_source_sha256, receipt_ex5_sha256, passed, trades, receipt_json, "
        "receipt_sha256, observed_at_utc, recorded_at_utc) "
        "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (
            f"claim-{run_identity}",
            run_identity,
            "claimed",
            design_id,
            campaign.id,
            campaign.campaign_id,
            design_id,
            None,
            subject_source_sha256,
            subject_ex5_sha256,
            subject_source_sha256,
            subject_ex5_sha256,
            None,
            None,
            receipt_json,
            hashlib.sha256(receipt_json.encode()).hexdigest(),
            "2020-01-02T00:00:00Z",
            "2020-01-02T00:00:00Z",
        ),
    )
    conn.commit()


def _registry(tmp_path: Path, entries: list[tuple[str, str]]) -> Path:
    path = tmp_path / "sources.json"
    path.write_text(
        json.dumps({
            "schema_version": 1,
            "sources": [
                {"id": source_id, "label": source_id, "database": relpath}
                for source_id, relpath in entries
            ],
        }),
        encoding="utf-8",
    )
    return path


def _run(tmp_path: Path, registry: Path, campaign_id: str, *extra: str):
    return subprocess.run(
        [
            sys.executable,
            str(SCRIPT),
            "--sources", str(registry),
            "--campaign-id", campaign_id,
            *extra,
        ],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        encoding="utf-8",
    )


def _module():
    spec = importlib.util.spec_from_file_location("ea_runs_summary_script", SCRIPT)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def _bytes(paths: list[Path]) -> dict[Path, bytes]:
    return {path: path.read_bytes() for path in paths}


def test_table_covers_same_version_across_assets_and_excludes_other_version(tmp_path):
    a = tmp_path / "a.db"
    b = tmp_path / "b.db"
    c = tmp_path / "c.db"
    pending = tmp_path / "pending.db"
    v1_manifest = None
    v1_source, v1_provenance = _sha("source-v1"), _sha("prov-v1")
    v2_source, v2_provenance = _sha("source-v2"), _sha("prov-v2")

    conn = _new_db(a)
    campaign, candidate, _ = _campaign(
        conn, "run-a", symbol="EURUSD", timeframe="H1",
        candidate_id="run-a-c001", candidate_state="CANDIDATE_REJECTED",
    )
    v1_manifest = _seed_version(
        conn, version_id="v-one", library_strategy_id="library-one",
        source_sha=v1_source, provenance_sha=v1_provenance,
    )
    _link_version(
        conn, campaign_row_id=campaign.id, version_id="v-one", manifest_sha=v1_manifest,
        link_id="reuse-run-a", candidate_row_id=candidate.id,
    )
    _record_is(conn, candidate, symbol="EURUSD", timeframe="H1", run_hash="run-a-is")
    _reject(conn, campaign, candidate)
    conn.close()

    conn = _new_db(b)
    campaign, candidate, _ = _campaign(
        conn, "run-b", symbol="XAUUSD", timeframe="M15",
        candidate_id="run-b-c001", candidate_state="CANDIDATE_REJECTED",
    )
    _seed_version(
        conn, version_id="v-one", library_strategy_id="library-one",
        source_sha=v1_source, provenance_sha=v1_provenance,
    )
    _link_version(
        conn, campaign_row_id=campaign.id, version_id="v-one", manifest_sha=v1_manifest,
        link_id="reuse-run-b", candidate_row_id=candidate.id,
    )
    _record_is(
        conn, candidate, symbol="XAUUSD", timeframe="M15", run_hash="run-b-is",
        closes=(20.0, -40.0), profit_factor=0.75, max_drawdown_percent=20.0,
    )
    _reject(
        conn, campaign, candidate,
        reason="sensitivity:rejected:robust_point_fraction:value=0.5:threshold=0.8",
    )
    conn.close()

    conn = _new_db(c)
    campaign, candidate, _ = _campaign(
        conn, "run-c", symbol="GBPUSD", timeframe="M15",
        candidate_id="run-c-c001", candidate_state="CANDIDATE_REJECTED",
    )
    v2_manifest = _seed_version(
        conn, version_id="v-two", library_strategy_id="library-two",
        source_sha=v2_source, provenance_sha=v2_provenance,
    )
    _link_version(
        conn, campaign_row_id=campaign.id, version_id="v-two", manifest_sha=v2_manifest,
        link_id="reuse-run-c", candidate_row_id=candidate.id,
    )
    _record_is(conn, candidate, symbol="GBPUSD", timeframe="M15", run_hash="run-c-is")
    _reject(conn, campaign, candidate)
    conn.close()

    conn = _new_db(pending)
    campaign, _, _ = _campaign(conn, "run-pending", symbol="USDJPY", timeframe="H4")
    _seed_version(
        conn, version_id="v-one", library_strategy_id="library-one",
        source_sha=v1_source, provenance_sha=v1_provenance,
    )
    _link_version(
        conn, campaign_row_id=campaign.id, version_id="v-one", manifest_sha=v1_manifest,
        link_id="reuse-run-pending",
    )
    _mission_transition(
        conn, state="ACTIVE", mission_id="mission-run-pending",
        expires_at_utc="2099-01-01T00:00:00+00:00",
    )
    conn.close()

    registry = _registry(tmp_path, [
        ("source-a", "a.db"), ("source-b", "b.db"), ("source-c", "c.db"),
        ("source-pending", "pending.db"),
    ])
    before = _bytes([a, b, c, pending])
    result = _run(tmp_path, registry, "run-a")

    assert result.returncode == 0, result.stderr
    assert result.stderr == ""
    assert "GBPUSD" not in result.stdout
    assert "Neto OOS" not in result.stdout
    assert "PF OOS" not in result.stdout
    assert "Trades OOS" not in result.stdout
    lines = result.stdout.strip().splitlines()
    assert lines[0] == (
        "| Activo | TF | Resultado | Etapa del rechazo | Profit IS (USD) | PF | Trades | "
        "DD máx | Win rate |"
    )
    assert (
        "| ▶ EURUSD | H1 | REJECTED | optimization | 10.00 | 1.50 | 2 | 12.50% | 50.0% |"
    ) in lines
    assert (
        "IS metrics (Profit IS, PF, Trades, DD máx, Win rate) are the base in-sample "
        "backtest, not the optimized point."
    ) in lines
    assert any(
        line.startswith("| XAUUSD | M15 | REJECTED | sensitivity |")
        and line.endswith("| -20.00 | 0.75 | 2 | 20.00% | 50.0% |")
        for line in lines[2:]
    )
    assert (
        "| USDJPY | H4 | en curso | — | unavailable | unavailable | unavailable | "
        "unavailable | unavailable |"
    ) in lines
    assert _bytes([a, b, c, pending]) == before


def test_authored_technical_binding_pending_source_hash_and_library_reuse_match(tmp_path):
    authored = tmp_path / "authored.db"
    pending_authored = tmp_path / "pending-authored.db"
    reuse = tmp_path / "reuse.db"
    source_sha, provenance_sha = _sha("shared-source"), _sha("shared-provenance")
    manifest_sha = None

    conn = _new_db(authored)
    campaign, candidate, design_id = _campaign(
        conn, "authored-run", symbol="AUDUSD", timeframe="H1",
        candidate_id="authored-c001", candidate_state="CANDIDATE_REJECTED",
    )
    manifest_sha = _seed_version(
        conn, version_id="v-shared", library_strategy_id="library-shared",
        source_sha=source_sha, provenance_sha=provenance_sha,
    )
    _bind_authored(
        conn, version_id="v-shared", provenance_sha=provenance_sha, source_sha=source_sha,
        design_id=design_id, campaign_public_id="authored-run",
        candidate_public_id="authored-c001",
    )
    _record_is(conn, candidate, symbol="AUDUSD", timeframe="H1", run_hash="authored-is")
    _reject(conn, campaign, candidate)
    conn.close()

    conn = _new_db(pending_authored)
    campaign, _, design_id = _campaign(
        conn, "pending-authored-run", symbol="NZDUSD", timeframe="H4",
    )
    _bind_pending(
        conn, design_id=design_id, campaign_public_id="pending-authored-run",
        candidate_public_id="pending-authored-c001", library_strategy_id="library-shared",
        provenance_sha=provenance_sha, authored_source_sha=source_sha,
    )
    _mission_transition(
        conn, state="ACTIVE", mission_id="mission-pending-authored",
        expires_at_utc="2099-01-01T00:00:00+00:00",
    )
    conn.close()

    conn = _new_db(reuse)
    campaign, candidate, _ = _campaign(
        conn, "reuse-run", symbol="EURUSD", timeframe="M15",
        candidate_id="reuse-c001", candidate_state="CANDIDATE_REJECTED",
    )
    _seed_version(
        conn, version_id="v-shared", library_strategy_id="library-shared",
        source_sha=source_sha, provenance_sha=provenance_sha,
    )
    _link_version(
        conn, campaign_row_id=campaign.id, version_id="v-shared", manifest_sha=manifest_sha,
        link_id="reuse-link", candidate_row_id=candidate.id,
    )
    _record_is(
        conn, candidate, symbol="EURUSD", timeframe="M15", run_hash="reuse-is",
        closes=(30.0, -5.0), profit_factor=2.0, max_drawdown_percent=7.5,
    )
    _reject(conn, campaign, candidate)
    conn.close()

    registry = _registry(tmp_path, [
        ("authored", "authored.db"),
        ("pending-authored", "pending-authored.db"),
        ("reuse", "reuse.db"),
    ])
    before = _bytes([authored, pending_authored, reuse])
    result = _run(tmp_path, registry, "reuse-run")

    assert result.returncode == 0, result.stderr
    assert result.stderr == ""
    lines = result.stdout.strip().splitlines()
    assert (
        "| ▶ EURUSD | M15 | REJECTED | optimization | 25.00 | 2.00 | 2 | 7.50% | 50.0% |"
    ) in lines
    assert any(line.startswith("| AUDUSD | H1 | REJECTED |") for line in lines)
    assert (
        "| NZDUSD | H4 | en curso | — | unavailable | unavailable | unavailable | "
        "unavailable | unavailable |"
    ) in lines
    assert _bytes([authored, pending_authored, reuse]) == before


def test_oos_columns_appear_when_a_run_reached_oos_and_are_ordered_distinctly(tmp_path):
    with_oos = tmp_path / "with-oos.db"
    is_only = tmp_path / "is-only.db"
    source_sha, provenance_sha = _sha("source-oos"), _sha("prov-oos")
    manifest_sha = None

    conn = _new_db(with_oos)
    campaign, candidate, _ = _campaign(
        conn, "oos-run", symbol="EURUSD", timeframe="H1",
        candidate_id="oos-c001", candidate_state="OPTIMIZED",
    )
    manifest_sha = _seed_version(
        conn, version_id="v-oos", library_strategy_id="library-oos",
        source_sha=source_sha, provenance_sha=provenance_sha,
    )
    _link_version(
        conn, campaign_row_id=campaign.id, version_id="v-oos", manifest_sha=manifest_sha,
        link_id="reuse-oos", candidate_row_id=candidate.id,
    )
    _record_is(
        conn, candidate, symbol="EURUSD", timeframe="H1", run_hash="oos-run-is",
        closes=(15.0, -5.0), profit_factor=1.5, max_drawdown_percent=12.5,
    )
    _record_oos(
        conn, campaign, candidate, symbol="EURUSD", timeframe="H1", run_hash="oos-run-oos",
        closes=(25.0, 5.0), profit_factor=2.5, max_drawdown_percent=8.0,
    )
    conn.close()

    conn = _new_db(is_only)
    campaign, candidate, _ = _campaign(
        conn, "is-only-run", symbol="USDJPY", timeframe="M15",
        candidate_id="is-only-c001", candidate_state="CANDIDATE_REJECTED",
    )
    _seed_version(
        conn, version_id="v-oos", library_strategy_id="library-oos",
        source_sha=source_sha, provenance_sha=provenance_sha,
    )
    _link_version(
        conn, campaign_row_id=campaign.id, version_id="v-oos", manifest_sha=manifest_sha,
        link_id="reuse-is-only", candidate_row_id=candidate.id,
    )
    _record_is(conn, candidate, symbol="USDJPY", timeframe="M15", run_hash="is-only-is")
    _reject(conn, campaign, candidate)
    conn.close()

    registry = _registry(tmp_path, [("with-oos", "with-oos.db"), ("is-only", "is-only.db")])
    before = _bytes([with_oos, is_only])
    result = _run(tmp_path, registry, "oos-run")

    assert result.returncode == 0, result.stderr
    lines = result.stdout.strip().splitlines()
    assert lines[0] == (
        "| Activo | TF | Resultado | Etapa del rechazo | Profit IS (USD) | PF | Trades | "
        "DD máx | Win rate | Neto OOS | PF OOS | Trades OOS |"
    )
    assert any(
        line.startswith("| ▶ EURUSD | H1 |") and line.endswith("| 30.00 | 2.50 | 2 |")
        for line in lines[2:]
    )
    assert any(
        line.startswith("| USDJPY | M15 | REJECTED | optimization |")
        and line.endswith("| unavailable | unavailable | unavailable |")
        for line in lines[2:]
    )
    assert _bytes([with_oos, is_only]) == before


def test_resultado_distinguishes_rejection_technical_stop_inconclusive_and_approval(tmp_path):
    paths = [
        tmp_path / name
        for name in ("rejected.db", "stop.db", "inconclusive.db", "approved.db")
    ]
    source_sha, provenance_sha = _sha("source-mixed"), _sha("prov-mixed")
    manifest_sha = None

    conn = _new_db(paths[0])
    campaign, candidate, _ = _campaign(
        conn, "mixed-rejected", symbol="EURUSD", timeframe="H1",
        candidate_id="mixed-rejected-c001", candidate_state="CANDIDATE_REJECTED",
    )
    manifest_sha = _seed_version(
        conn, version_id="v-mixed", library_strategy_id="library-mixed",
        source_sha=source_sha, provenance_sha=provenance_sha,
    )
    _link_version(
        conn, campaign_row_id=campaign.id, version_id="v-mixed", manifest_sha=manifest_sha,
        link_id="link-rejected", candidate_row_id=candidate.id,
    )
    _reject(conn, campaign, candidate)
    conn.close()

    conn = _new_db(paths[1])
    campaign, candidate, _ = _campaign(
        conn, "mixed-stop", symbol="EURUSD", timeframe="H1",
        candidate_id="mixed-stop-c001", candidate_state="OPTIMIZED",
    )
    _seed_version(
        conn, version_id="v-mixed", library_strategy_id="library-mixed",
        source_sha=source_sha, provenance_sha=provenance_sha,
    )
    _link_version(
        conn, campaign_row_id=campaign.id, version_id="v-mixed", manifest_sha=manifest_sha,
        link_id="link-stop", candidate_row_id=candidate.id,
    )
    _mission_transition(
        conn, state="INSUFFICIENT_EVIDENCE", measured_outcome="technical_execution_failure",
    )
    conn.close()

    conn = _new_db(paths[2])
    campaign, candidate, _ = _campaign(
        conn, "mixed-inconclusive", symbol="EURUSD", timeframe="H1",
        candidate_id="mixed-inconclusive-c001", candidate_state="CANDIDATE_POSITIVE_INCONCLUSIVE",
    )
    _seed_version(
        conn, version_id="v-mixed", library_strategy_id="library-mixed",
        source_sha=source_sha, provenance_sha=provenance_sha,
    )
    _link_version(
        conn, campaign_row_id=campaign.id, version_id="v-mixed", manifest_sha=manifest_sha,
        link_id="link-inconclusive", candidate_row_id=candidate.id,
    )
    conn.close()

    conn = _new_db(paths[3])
    campaign, candidate, _ = _campaign(
        conn, "mixed-approved", symbol="EURUSD", timeframe="H1",
        candidate_id="mixed-approved-c001", candidate_state="OPTIMIZED",
    )
    _seed_version(
        conn, version_id="v-mixed", library_strategy_id="library-mixed",
        source_sha=source_sha, provenance_sha=provenance_sha,
    )
    _link_version(
        conn, campaign_row_id=campaign.id, version_id="v-mixed", manifest_sha=manifest_sha,
        link_id="link-approved", candidate_row_id=candidate.id,
    )
    _mission_transition(
        conn, state="APPROVED", measured_outcome="native_final_oos_approved",
    )
    conn.close()

    registry = _registry(tmp_path, [
        ("rejected", "rejected.db"), ("stop", "stop.db"),
        ("inconclusive", "inconclusive.db"), ("approved", "approved.db"),
    ])
    result = _run(tmp_path, registry, "mixed-rejected")

    assert result.returncode == 0, result.stderr
    lines = result.stdout.strip().splitlines()
    assert any("| REJECTED | optimization |" in line for line in lines[2:])
    assert any("| INSUFFICIENT_EVIDENCE | — |" in line for line in lines[2:])
    assert any("| POSITIVE_INCONCLUSIVE | — |" in line for line in lines[2:])
    assert any("| APPROVED | — |" in line for line in lines[2:])
    assert not any("INSUFFICIENT_EVIDENCE | optimization" in line for line in lines[2:])


def test_unreadable_database_and_unproven_identity_are_reported(tmp_path):
    good = tmp_path / "good.db"
    broken = tmp_path / "broken.db"
    unproven = tmp_path / "unproven.db"
    source_sha, provenance_sha = _sha("source-good"), _sha("prov-good")

    conn = _new_db(good)
    campaign, candidate, _ = _campaign(
        conn, "good-run", symbol="EURUSD", timeframe="H1",
        candidate_id="good-c001", candidate_state="CANDIDATE_REJECTED",
    )
    manifest_sha = _seed_version(
        conn, version_id="v-good", library_strategy_id="library-good",
        source_sha=source_sha, provenance_sha=provenance_sha,
    )
    _link_version(
        conn, campaign_row_id=campaign.id, version_id="v-good", manifest_sha=manifest_sha,
        link_id="reuse-good", candidate_row_id=candidate.id,
    )
    _record_is(conn, candidate, symbol="EURUSD", timeframe="H1", run_hash="good-is")
    _reject(conn, campaign, candidate)
    conn.close()

    broken.write_bytes(b"this is not a sqlite database")

    conn = _new_db(unproven)
    _campaign(
        conn, "mystery-run", symbol="GBPUSD", timeframe="H4",
        candidate_id="mystery-c001", candidate_state="CANDIDATE_REJECTED",
    )
    conn.close()

    registry = _registry(tmp_path, [
        ("good", "good.db"), ("broken", "broken.db"), ("unproven", "unproven.db"),
    ])
    before = _bytes([good, broken, unproven])
    result = _run(tmp_path, registry, "good-run")

    assert result.returncode == 0, result.stderr
    assert "▶ EURUSD" in result.stdout
    assert "mystery-run" not in result.stdout
    assert "unreadable sources=1" in result.stderr
    assert "unproven identity=1" in result.stderr
    assert "--verbose" in result.stderr
    assert "mystery-run" not in result.stderr
    assert "broken" not in result.stderr

    verbose = _run(tmp_path, registry, "good-run", "--verbose")
    assert verbose.returncode == 0, verbose.stderr
    assert verbose.stdout == result.stdout
    assert "broken" in verbose.stderr
    assert "mystery-run" in verbose.stderr
    assert _bytes([good, broken, unproven]) == before

    target_problem = _run(tmp_path, registry, "mystery-run")
    assert target_problem.returncode == 1
    assert "mystery-run" in target_problem.stderr
    assert "identity not proven" in target_problem.stderr.lower()
    assert _bytes([good, broken, unproven]) == before


def test_unknown_campaign_exits_nonzero_and_missing_measurements_are_unavailable(tmp_path):
    missing = tmp_path / "missing.db"
    source_sha, provenance_sha = _sha("source-missing"), _sha("prov-missing")

    conn = _new_db(missing)
    campaign, candidate, _ = _campaign(
        conn, "missing-measurement", symbol="EURUSD", timeframe="H1",
        candidate_id="missing-c001", candidate_state="OPTIMIZED",
    )
    manifest_sha = _seed_version(
        conn, version_id="v-missing", library_strategy_id="library-missing",
        source_sha=source_sha, provenance_sha=provenance_sha,
    )
    _link_version(
        conn, campaign_row_id=campaign.id, version_id="v-missing", manifest_sha=manifest_sha,
        link_id="reuse-missing", candidate_row_id=candidate.id,
    )
    conn.close()
    registry = _registry(tmp_path, [("missing", "missing.db")])

    unknown = _run(tmp_path, registry, "does-not-exist")
    assert unknown.returncode != 0
    assert "unknown campaign" in unknown.stderr.lower()
    assert "does-not-exist" in unknown.stderr

    before = _bytes([missing])
    result = _run(tmp_path, registry, "missing-measurement")
    assert result.returncode == 0, result.stderr
    lines = result.stdout.strip().splitlines()
    assert (
        "| ▶ EURUSD | H1 | sin cierre registrado | — | unavailable | unavailable | "
        "unavailable | unavailable | unavailable |"
    ) in lines
    assert "0.00" not in result.stdout
    assert (
        "IS metrics (Profit IS, PF, Trades, DD máx, Win rate) are the base in-sample "
        "backtest, not the optimized point."
    ) in lines
    assert _bytes([missing]) == before


def test_pending_requires_unexpired_authorization_and_otherwise_reports_stop_or_no_closure(
    tmp_path,
):
    names = (
        "expired-stop", "failed-job-stop", "future-pending", "no-closure",
    )
    paths = [tmp_path / f"{name}.db" for name in names]
    source_sha, provenance_sha = _sha("source-state"), _sha("prov-state")
    manifest_sha = None

    conn = _new_db(paths[0])
    campaign, _, _ = _campaign(conn, "expired-stop", symbol="GBPUSD", timeframe="M15")
    manifest_sha = _seed_version(
        conn, version_id="v-state", library_strategy_id="library-state",
        source_sha=source_sha, provenance_sha=provenance_sha,
    )
    _link_version(
        conn, campaign_row_id=campaign.id, version_id="v-state", manifest_sha=manifest_sha,
        link_id="link-expired-stop",
    )
    _mission_transition(
        conn, state="ACTIVE", mission_id="mission-expired",
        expires_at_utc="2026-12-22T00:00:00+00:00",
    )
    conn.close()

    conn = _new_db(paths[1])
    campaign, candidate, _ = _campaign(
        conn, "failed-job-stop", symbol="XAUUSD", timeframe="H4",
        candidate_id="failed-job-c001", candidate_state="GENERATED",
    )
    _seed_version(
        conn, version_id="v-state", library_strategy_id="library-state",
        source_sha=source_sha, provenance_sha=provenance_sha,
    )
    _link_version(
        conn, campaign_row_id=campaign.id, version_id="v-state", manifest_sha=manifest_sha,
        link_id="link-failed-job", candidate_row_id=candidate.id,
    )
    _mission_transition(
        conn, state="ACTIVE", mission_id="mission-failed-job",
        expires_at_utc="2099-01-01T00:00:00+00:00",
    )
    _job(
        conn, campaign_public_id="failed-job-stop",
        candidate_public_id="failed-job-c001",
    )
    conn.close()

    conn = _new_db(paths[2])
    campaign, _, _ = _campaign(conn, "future-pending", symbol="EURUSD", timeframe="H1")
    _seed_version(
        conn, version_id="v-state", library_strategy_id="library-state",
        source_sha=source_sha, provenance_sha=provenance_sha,
    )
    _link_version(
        conn, campaign_row_id=campaign.id, version_id="v-state", manifest_sha=manifest_sha,
        link_id="link-future-pending",
    )
    _mission_transition(
        conn, state="ACTIVE", mission_id="mission-future",
        expires_at_utc="2099-01-01T00:00:00+00:00",
    )
    conn.close()

    conn = _new_db(paths[3])
    campaign, candidate, _ = _campaign(
        conn, "no-closure", symbol="USDJPY", timeframe="H4",
        candidate_id="no-closure-c001", candidate_state="GENERATED",
    )
    _seed_version(
        conn, version_id="v-state", library_strategy_id="library-state",
        source_sha=source_sha, provenance_sha=provenance_sha,
    )
    _link_version(
        conn, campaign_row_id=campaign.id, version_id="v-state", manifest_sha=manifest_sha,
        link_id="link-no-closure", candidate_row_id=candidate.id,
    )
    conn.close()

    registry = _registry(tmp_path, [
        ("expired-stop", "expired-stop.db"),
        ("failed-job-stop", "failed-job-stop.db"),
        ("future-pending", "future-pending.db"),
        ("no-closure", "no-closure.db"),
    ])
    before = _bytes(paths)
    result = _run(
        tmp_path, registry, "future-pending",
        "--now", "2026-12-23T00:00:00Z",
    )
    assert result.returncode == 0, result.stderr
    lines = result.stdout.strip().splitlines()
    assert (
        "| GBPUSD | M15 | parada técnica | — | unavailable | unavailable | unavailable | "
        "unavailable | unavailable |"
    ) in lines
    assert (
        "| XAUUSD | H4 | parada técnica | — | unavailable | unavailable | unavailable | "
        "unavailable | unavailable |"
    ) in lines
    assert (
        "| ▶ EURUSD | H1 | en curso | — | unavailable | unavailable | unavailable | "
        "unavailable | unavailable |"
    ) in lines
    assert (
        "| USDJPY | H4 | sin cierre registrado | — | unavailable | unavailable | "
        "unavailable | unavailable | unavailable |"
    ) in lines
    assert _bytes(paths) == before


def test_pre_mint_smoke_receipt_subject_source_is_not_used_as_identity(tmp_path):
    target = tmp_path / "target.db"
    premint = tmp_path / "premint.db"
    source_sha, provenance_sha = _sha("shared-source-smoke"), _sha("prov-smoke")
    manifest_sha = None

    conn = _new_db(target)
    campaign, candidate, _ = _campaign(
        conn, "reuse-target", symbol="EURUSD", timeframe="M15",
        candidate_id="reuse-target-c001", candidate_state="CANDIDATE_REJECTED",
    )
    manifest_sha = _seed_version(
        conn, version_id="v-smoke", library_strategy_id="library-smoke",
        source_sha=source_sha, provenance_sha=provenance_sha,
    )
    _link_version(
        conn, campaign_row_id=campaign.id, version_id="v-smoke", manifest_sha=manifest_sha,
        link_id="link-reuse-target", candidate_row_id=candidate.id,
    )
    _record_is(conn, candidate, symbol="EURUSD", timeframe="M15", run_hash="target-is")
    _reject(conn, campaign, candidate)
    conn.close()

    conn = _new_db(premint)
    campaign, _, design_id = _campaign(
        conn, "pre-mint-only", symbol="NZDUSD", timeframe="H4",
    )
    _smoke_receipt(
        conn, campaign=campaign, design_id=design_id,
        subject_source_sha256=source_sha, subject_ex5_sha256="c" * 64,
    )
    conn.close()

    registry = _registry(tmp_path, [("target", "target.db"), ("premint", "premint.db")])
    before = _bytes([target, premint])
    result = _run(tmp_path, registry, "reuse-target")
    assert result.returncode == 0, result.stderr
    assert "NZDUSD" not in result.stdout
    assert "unproven identity=1" in result.stderr
    assert "--verbose" in result.stderr

    verbose = _run(tmp_path, registry, "reuse-target", "--verbose")
    assert verbose.returncode == 0, verbose.stderr
    assert "pre-mint-only" in verbose.stderr
    assert "instrumented" in verbose.stderr
    assert _bytes([target, premint]) == before


def test_operational_database_option_reads_readonly_and_missing_stays_reported(tmp_path):
    operational = tmp_path / "op.db"
    valid = tmp_path / "valid.db"
    source_sha, provenance_sha = _sha("source-op"), _sha("prov-op")

    def seed(path: Path, campaign_id: str, symbol: str):
        conn = _new_db(path)
        campaign, candidate, _ = _campaign(
            conn, campaign_id, symbol=symbol, timeframe="H1",
            candidate_id=f"{campaign_id}-c001", candidate_state="CANDIDATE_REJECTED",
        )
        manifest_sha = _seed_version(
            conn, version_id="v-op", library_strategy_id="library-op",
            source_sha=source_sha, provenance_sha=provenance_sha,
        )
        _link_version(
            conn, campaign_row_id=campaign.id, version_id="v-op",
            manifest_sha=manifest_sha, link_id=f"link-{campaign_id}",
            candidate_row_id=candidate.id,
        )
        _record_is(
            conn, candidate, symbol=symbol, timeframe="H1",
            run_hash=f"{campaign_id}-is",
        )
        _reject(conn, campaign, candidate)
        conn.close()

    seed(operational, "operational-run", "EURUSD")
    seed(valid, "valid-run", "XAUUSD")
    op_registry = tmp_path / "operational-sources.json"
    op_registry.write_text(json.dumps({
        "schema_version": 1,
        "sources": [{"id": "operational", "label": "Operational", "database": "api"}],
    }), encoding="utf-8")
    combined = tmp_path / "combined-sources.json"
    combined.write_text(json.dumps({
        "schema_version": 1,
        "sources": [
            {"id": "operational", "label": "Operational", "database": "api"},
            {"id": "valid", "label": "Valid", "database": "valid.db"},
        ],
    }), encoding="utf-8")
    before = _bytes([operational, valid])

    found = _run(
        tmp_path, op_registry, "operational-run", "--operational-db", "op.db",
    )
    assert found.returncode == 0, found.stderr
    assert found.stderr == ""
    assert "▶ EURUSD | H1 | REJECTED | optimization | 10.00 | 1.50 | 2 | 12.50% | 50.0%" in (
        found.stdout
    )

    missing = _run(
        tmp_path, combined, "valid-run", "--operational-db", "missing-op.db",
    )
    assert missing.returncode == 0, missing.stderr
    assert "▶ XAUUSD" in missing.stdout
    assert "unreadable sources=1" in missing.stderr
    assert "--verbose" in missing.stderr
    missing_verbose = _run(
        tmp_path, combined, "valid-run", "--operational-db", "missing-op.db", "--verbose",
    )
    assert missing_verbose.returncode == 0, missing_verbose.stderr
    assert "missing-op.db" in missing_verbose.stderr
    assert _bytes([operational, valid]) == before


def test_default_registry_uses_repository_root_operational_database(tmp_path, monkeypatch, capsys):
    research = tmp_path / "research.db"
    conn = _new_db(research)
    campaign, candidate, _ = _campaign(
        conn, "root-operational", symbol="EURUSD", timeframe="H1",
        candidate_id="root-operational-c001", candidate_state="CANDIDATE_REJECTED",
    )
    manifest_sha = _seed_version(
        conn, version_id="v-root", library_strategy_id="library-root",
        source_sha=_sha("root-source"), provenance_sha=_sha("root-prov"),
    )
    _link_version(
        conn, campaign_row_id=campaign.id, version_id="v-root",
        manifest_sha=manifest_sha, link_id="link-root",
        candidate_row_id=candidate.id,
    )
    _record_is(conn, candidate, symbol="EURUSD", timeframe="H1", run_hash="root-is")
    _reject(conn, campaign, candidate)
    conn.close()
    config = tmp_path / "config"
    config.mkdir()
    (config / "final-results-sources.json").write_text(json.dumps({
        "schema_version": 1,
        "sources": [{"id": "operational", "label": "Operational", "database": "api"}],
    }), encoding="utf-8")

    module = _module()
    monkeypatch.setattr(module, "_configure_output", lambda: None)
    monkeypatch.setattr(module, "SCRIPT_REPO_ROOT", tmp_path)
    monkeypatch.setattr(module, "DEFAULT_SOURCES", config / "final-results-sources.json")
    rc = module.main(["--campaign-id", "root-operational"])
    captured = capsys.readouterr()
    assert rc == 0, captured.err
    assert "▶ EURUSD" in captured.out
    assert captured.err == ""


def test_error_projection_is_never_pending_and_projection_failure_is_always_printed(
    tmp_path, monkeypatch, capsys,
):
    path = tmp_path / "projection.db"
    conn = _new_db(path)
    campaign, candidate, _ = _campaign(
        conn, "projection-run", symbol="EURUSD", timeframe="H1",
        candidate_id="projection-c001", candidate_state="GENERATED",
    )
    manifest_sha = _seed_version(
        conn, version_id="v-proj", library_strategy_id="library-proj",
        source_sha=_sha("proj-source"), provenance_sha=_sha("proj-prov"),
    )
    _link_version(
        conn, campaign_row_id=campaign.id, version_id="v-proj",
        manifest_sha=manifest_sha, link_id="link-projection",
        candidate_row_id=candidate.id,
    )
    _mission_transition(
        conn, state="ACTIVE", mission_id="mission-projection",
        expires_at_utc="2099-01-01T00:00:00+00:00",
    )
    conn.close()
    registry = _registry(tmp_path, [("projection", "projection.db")])
    module = _module()
    monkeypatch.setattr(module, "_configure_output", lambda: None)
    monkeypatch.chdir(tmp_path)

    monkeypatch.setattr(
        module, "project",
        lambda *args, **kwargs: SimpleNamespace(
            outcome="error",
            stages=(),
            in_sample=SimpleNamespace(summary=None),
            out_of_sample=SimpleNamespace(status="not recorded", summary=None),
        ),
    )
    assert module.main([
        "--sources", str(registry), "--campaign-id", "projection-run",
        "--now", "2026-12-23T00:00:00Z",
    ]) == 0
    captured = capsys.readouterr()
    assert "en curso" not in captured.out
    assert "| parada técnica |" in captured.out

    def fail_project(*args, **kwargs):
        raise sqlite3.OperationalError("boom")

    monkeypatch.setattr(module, "project", fail_project)
    assert module.main([
        "--sources", str(registry), "--campaign-id", "projection-run",
        "--now", "2026-12-23T00:00:00Z",
    ]) == 0
    captured = capsys.readouterr()
    assert "projection unavailable" in captured.err
    assert "projection-run" in captured.err
    assert "| unavailable |" in captured.out


def test_unverified_discovery_root_check_failure_is_reported(tmp_path, monkeypatch, capsys):
    path = tmp_path / "root-check.db"
    conn = _new_db(path)
    campaign, candidate, _ = _campaign(
        conn, "root-check-run", symbol="EURUSD", timeframe="H1",
        candidate_id="root-check-c001", candidate_state="CANDIDATE_REJECTED",
    )
    manifest_sha = _seed_version(
        conn, version_id="v-root-check", library_strategy_id="library-root-check",
        source_sha=_sha("root-check-source"), provenance_sha=_sha("root-check-prov"),
    )
    _link_version(
        conn, campaign_row_id=campaign.id, version_id="v-root-check",
        manifest_sha=manifest_sha, link_id="link-root-check",
        candidate_row_id=candidate.id,
    )
    _reject(conn, campaign, candidate)
    conn.close()
    registry = _registry(tmp_path, [("root-check", "root-check.db")])
    module = _module()
    monkeypatch.setattr(module, "_configure_output", lambda: None)
    monkeypatch.chdir(tmp_path)

    def fail_roots(*args, **kwargs):
        raise OSError("root check exploded")

    monkeypatch.setattr(module, "unverified_discovery_roots", fail_roots)
    assert module.main([
        "--sources", str(registry), "--campaign-id", "root-check-run",
    ]) == 0
    default = capsys.readouterr()
    assert "discovery root checks=1" in default.err
    assert "--verbose" in default.err

    assert module.main([
        "--sources", str(registry), "--campaign-id", "root-check-run", "--verbose",
    ]) == 0
    verbose = capsys.readouterr()
    assert "root check exploded" in verbose.err
