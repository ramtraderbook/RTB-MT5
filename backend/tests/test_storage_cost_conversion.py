"""Append-only historical FX conversion evidence (T2 / FX2).

One immutable, digest-identified evidence batch per evaluated Monte Carlo input:
the batch holds only the quotes selected for the closes of that input, is signed
by the program's evidence authority, and is bound to the exact candidate and the
backtest whose deals were resampled. Recording derives the evaluated closes
from those native deals and keeps only quotes some close selects, so a batch can
neither point at closes nobody evaluated nor carry unused raw quotes.

Every quote, profile and deal below is SYNTHETIC test data.
"""

from __future__ import annotations

import dataclasses
import hashlib
import json
import sqlite3

import pytest

from rtb.robustness.config import MonteCarloConfig
from rtb.robustness.conversion import ConversionEvidenceError, conversion_evidence_sha256
from rtb.robustness.costs import CostCoverageError, cost_facts_from_profile
from rtb.robustness.input import extract_pnl_series
from rtb.storage import db
from rtb.storage.campaigns import (
    CampaignExecutionProfileInput,
    CampaignRepository,
    CandidateBacktestRepository,
    CandidateRepository,
    ExecutionProfileRepository,
)
from rtb.storage.cost_conversion import (
    CostConversionEvidenceError,
    load_bound_evidence,
    record_evidence,
)
from rtb.storage.evidence import HmacEvidenceAuthority
from rtb.storage.repositories import BacktestRepository, DealRepository, StrategyRepository
from tests.test_monte_carlo_costs import _STRESS, _profile
from tests.test_montecarlo_gate import _LIMITS

AUTHORITY = HmacEvidenceAuthority(b"fx2-test-authority-key-0123456789abcdef")
OTHER_AUTHORITY = HmacEvidenceAuthority(b"another-authority-key-0123456789abcdef!")
PROVENANCE = {
    "terminal_id": "research_01",
    "terminal_build": 5000,
    "data_server": "Synthetic-Server",
    "captured_at_utc": "2020-04-01T00:00:00Z",
    "capture_operation_id": "op-test-1",
}
# (entry, exit) broker-server times; the profile clock is UTC.
_TRADES = [("2020-03-02T10:00:00", "2020-03-02T11:00:00"),
           ("2020-03-03T10:00:00", "2020-03-04T10:00:00")]
_CLOSES = ["2020-03-02T11:00:00Z", "2020-03-04T10:00:00Z"]


def _jpy_profile(**changes):
    return _profile(symbol="USDJPY", currency_profit="JPY", point=0.001, **changes)


def _deals(trades, symbol="USDJPY"):
    rows = []
    for index, (entry, exit_) in enumerate(trades):
        for offset, (time, type_, direction, profit) in enumerate(
            ((entry, "buy", "in", 0.0), (exit_, "sell", "out", 10.0))
        ):
            seq = index * 2 + offset
            rows.append({"seq": seq, "time_utc": time, "deal_ticket": 1000 + seq,
                         "symbol": symbol, "type": type_, "direction": direction,
                         "volume": 1.0, "price": 110.0, "order_ticket": 2000 + seq,
                         "commission": 0.0, "swap": 0.0, "profit": profit,
                         "balance": None, "comment": ""})
    return rows


@dataclasses.dataclass
class World:
    conn: sqlite3.Connection
    campaign_id: int
    profile_id: int
    profile_sha256: str
    candidate_id: int
    backtest_id: int


def _campaign(conn, name, profile):
    campaign = CampaignRepository(conn).create(
        campaign_id=name, spec_json="{}", limits=_LIMITS,
        train_start_utc="2020-01-01T00:00:00Z", train_end_utc="2020-06-01T00:00:00Z",
        validation_start_utc="2020-06-01T00:00:00Z",
        validation_end_utc="2020-07-01T00:00:00Z",
        oos_start_utc="2020-07-01T00:00:00Z", oos_end_utc="2020-12-31T00:00:00Z",
        created_at_utc="2020-01-01T00:00:00Z",
    )
    repository = ExecutionProfileRepository(conn)
    repository.bind_once(
        campaign.id,
        profile=CampaignExecutionProfileInput(
            schema_version=profile.schema_version, model=profile.model,
            profile_json=profile.canonical_json(), profile_sha256=profile.canonical_sha256(),
        ),
        recorded_at_utc="2020-01-01T00:00:00Z",
    )
    return campaign, repository.project_for_campaign(campaign.id).profile_id


def _backtest(conn, run_hash, trades):
    strategy = StrategyRepository(conn).register(
        strategy_id=f"strat_{run_hash}", version=1, magic_number=abs(hash(run_hash)) % 10**6,
        symbol="USDJPY", timeframe="H1", created_at_utc="2020-01-01T00:00:00Z",
    )
    backtest = BacktestRepository(conn).create(
        run_hash=run_hash, strategy_id=strategy.strategy_id, strategy_version=1,
        magic_number=strategy.magic_number, symbol="USDJPY", timeframe="H1",
        ingested_at_utc="2020-01-01T00:00:00Z", total_net_profit=20.0, gross_profit=20.0,
        gross_loss=0.0, total_trades=len(trades), max_drawdown=0.0,
    )
    DealRepository(conn).create_many(backtest.id, _deals(trades))
    return backtest.id


def _owned_backtest(conn, candidate_row_id, stage, run_hash, trades=_TRADES):
    backtest_id = _backtest(conn, run_hash, trades)
    CandidateBacktestRepository(conn).record(
        candidate_id=candidate_row_id, stage=stage, backtest_id=backtest_id,
        recorded_at_utc="2020-01-01T00:00:00Z", inputs_json="{}",
        evaluation_from_utc="2020-01-01", evaluation_to_utc="2020-06-01",
    )
    return backtest_id


@pytest.fixture
def world() -> World:
    conn = db.connect(":memory:")
    profile = _jpy_profile()
    campaign, profile_id = _campaign(conn, "camp_fx", profile)
    candidate = CandidateRepository(conn).create(
        campaign_id=campaign.id, candidate_id="cand_fx", params_json="{}", generation=1,
        parameter_count=1, complexity_score=1.0, created_at_utc="2020-01-01T00:00:00Z",
    )
    backtest_id = _owned_backtest(conn, candidate.id, "sensitivity:0", "hash_fx")
    sha = ExecutionProfileRepository(conn).runtime_projection(profile_id).campaign_profile_sha256
    return World(conn, campaign.id, profile_id, sha, candidate.id, backtest_id)


def _document(world: World, quotes=None, **changes) -> dict[str, object]:
    document: dict[str, object] = {
        "version": 1,
        "profile_sha256": world.profile_sha256,
        "account_currency": "USD",
        "profit_currency": "JPY",
        "profile_symbol": "USDJPY",
        "window_from_utc": "2020-03-02T10:59:00Z",
        "window_to_utc": "2020-03-04T10:00:00Z",
        "instruments": [{"symbol": "USDJPY", "currency_base": "USD",
                         "currency_profit": "JPY", "trade_calc_mode": 0}],
        "quotes": {"USDJPY": quotes if quotes is not None else [
            {"time_utc": "2020-03-02T10:59:00Z", "bid": 125.0, "ask": 125.1},
            {"time_utc": "2020-03-04T10:00:00Z", "bid": 100.0, "ask": 100.1},
        ]},
    }
    document.update(changes)
    return document


def _snapshot(conn) -> str:
    rows = []
    for table in ("cost_conversion_evidence", "cost_conversion_evidence_bindings"):
        rows.append(conn.execute(f"SELECT * FROM {table} ORDER BY id").fetchall())  # noqa: S608
    return hashlib.sha256(json.dumps(rows, default=str).encode()).hexdigest()


def _record(world: World, document=None, provenance=PROVENANCE, authority=AUTHORITY, *,
            backtest_id=None, candidate_id=None):
    return record_evidence(
        world.conn, candidate_id=candidate_id or world.candidate_id,
        backtest_id=backtest_id or world.backtest_id, document=document or _document(world),
        provenance=provenance, authority=authority, recorded_at_utc="2020-04-01T00:00:00Z")


def _load(world: World, authority=AUTHORITY, *, backtest_id=None):
    return load_bound_evidence(world.conn, candidate_id=world.candidate_id,
                               backtest_id=backtest_id or world.backtest_id, authority=authority)


# --------------------------------------------------------------------------
# recording a batch for one evaluated input
# --------------------------------------------------------------------------


class TestRecordEvidence:
    def test_a_compact_batch_is_stored_and_bound_to_the_evaluated_input(self, world) -> None:
        stored = _record(world)
        assert stored.evidence_sha256 == conversion_evidence_sha256(_document(world))
        assert stored.closes == tuple(_CLOSES)
        assert world.conn.execute(
            "SELECT profile_id, profit_currency, provenance_json FROM cost_conversion_evidence"
        ).fetchall() == [(world.profile_id, "JPY", json.dumps(PROVENANCE, sort_keys=True,
                                                              separators=(",", ":")))]
        assert world.conn.execute(
            "SELECT candidate_id, backtest_id, closes_json FROM cost_conversion_evidence_bindings"
        ).fetchall() == [(world.candidate_id, world.backtest_id,
                          json.dumps(_CLOSES, separators=(",", ":")))]

    def test_recording_the_same_batch_again_is_idempotent(self, world) -> None:
        first = _record(world)
        before = _snapshot(world.conn)
        assert _record(world) == first
        assert _snapshot(world.conn) == before

    def test_the_same_digest_with_other_provenance_keeps_the_original(self, world) -> None:
        _record(world)
        before = _snapshot(world.conn)
        with pytest.raises(CostConversionEvidenceError, match="provenance"):
            _record(world, provenance={**PROVENANCE, "capture_operation_id": "op-other"})
        assert _snapshot(world.conn) == before

    @pytest.mark.parametrize("changes", [
        {"profile_sha256": "0" * 64},
        {"profile_symbol": "EURJPY"},
        {"account_currency": "EUR"},
    ])
    def test_evidence_for_another_profile_binding_is_refused(self, world, changes) -> None:
        before = _snapshot(world.conn)
        with pytest.raises(CostConversionEvidenceError):
            _record(world, document=_document(world, **changes))
        assert _snapshot(world.conn) == before

    def test_malformed_evidence_is_refused_by_the_fx1_rules(self, world) -> None:
        before = _snapshot(world.conn)
        bad = _document(world, quotes=[{"time_utc": "2020-03-02T10:59:00Z",
                                        "bid": 125.2, "ask": 125.1}])
        with pytest.raises(ConversionEvidenceError):
            _record(world, document=bad)
        assert _snapshot(world.conn) == before

    @pytest.mark.parametrize("provenance", [{}, {"terminal_id": ""}, "research_01"])
    def test_provenance_must_be_a_non_empty_object(self, world, provenance) -> None:
        with pytest.raises(CostConversionEvidenceError, match="provenance"):
            _record(world, provenance=provenance)

    def test_a_same_currency_campaign_takes_no_conversion_evidence(self) -> None:
        conn = db.connect(":memory:")
        campaign, profile_id = _campaign(conn, "camp_usd", _profile())  # EURUSD on USD
        candidate = CandidateRepository(conn).create(
            campaign_id=campaign.id, candidate_id="cand_usd", params_json="{}", generation=1,
            parameter_count=1, complexity_score=1.0, created_at_utc="2020-01-01T00:00:00Z")
        backtest_id = _owned_backtest(conn, candidate.id, "sensitivity:0", "hash_usd")
        projection = ExecutionProfileRepository(conn).runtime_projection(profile_id)
        document = {"version": 1, "profile_sha256": projection.campaign_profile_sha256,
                    "account_currency": "USD", "profit_currency": "USD",
                    "profile_symbol": "EURUSD", "window_from_utc": "2020-03-02T00:00:00Z",
                    "window_to_utc": "2020-03-03T00:00:00Z", "instruments": [], "quotes": {}}
        with pytest.raises(CostConversionEvidenceError, match="same"):
            record_evidence(conn, candidate_id=candidate.id, backtest_id=backtest_id,
                            document=document, provenance=PROVENANCE, authority=AUTHORITY,
                            recorded_at_utc="2020-04-01T00:00:00Z")


# --------------------------------------------------------------------------
# what a batch must prove about the evaluated input
# --------------------------------------------------------------------------


class TestBatchProof:
    def test_a_batch_that_does_not_answer_every_close_is_refused(self, world) -> None:
        before = _snapshot(world.conn)
        with pytest.raises(CostCoverageError, match="2020-03-04T10:00:00Z"):
            _record(world, document=_document(world, quotes=[
                {"time_utc": "2020-03-02T10:59:00Z", "bid": 125.0, "ask": 125.1}]))
        assert _snapshot(world.conn) == before

    def test_a_quote_no_close_selects_is_never_stored(self, world) -> None:
        document = _document(world)
        quotes = document["quotes"]["USDJPY"]
        quotes.insert(1, {"time_utc": "2020-03-02T10:59:30Z", "bid": 124.0, "ask": 124.1})
        quotes.insert(2, {"time_utc": "2020-03-03T12:00:00Z", "bid": 121.0, "ask": 121.1})
        before = _snapshot(world.conn)
        with pytest.raises(CostConversionEvidenceError, match="selects"):
            _record(world, document=document)
        assert _snapshot(world.conn) == before

    def test_the_sixty_second_boundary_is_inclusive(self, world) -> None:
        # 10:59:00 is exactly 60 s before the 11:00:00 close and is accepted.
        assert _record(world).closes[0] == "2020-03-02T11:00:00Z"
        later = _owned_backtest(world.conn, world.candidate_id, "sensitivity:2", "hash_fx_61",
                                trades=[("2020-03-06T10:00:00", "2020-03-06T12:00:00")])
        with pytest.raises(CostCoverageError, match="60"):
            _record(world, backtest_id=later, document=_document(
                world, window_from_utc="2020-03-06T11:58:59Z",
                window_to_utc="2020-03-06T12:00:00Z",
                quotes=[{"time_utc": "2020-03-06T11:58:59Z", "bid": 110.0, "ask": 110.1}]))

    def test_a_bound_input_is_never_rebound_to_other_evidence(self, world) -> None:
        _record(world)
        before = _snapshot(world.conn)
        with pytest.raises(CostConversionEvidenceError, match="already bound"):
            _record(world, document=_document(world, quotes=[
                {"time_utc": "2020-03-02T11:00:00Z", "bid": 120.0, "ask": 120.1},
                {"time_utc": "2020-03-04T09:59:30Z", "bid": 101.0, "ask": 101.1},
            ]))
        assert _snapshot(world.conn) == before

    def test_a_later_evaluated_backtest_gets_its_own_batch(self, world) -> None:
        _record(world)
        later = _owned_backtest(world.conn, world.candidate_id, "sensitivity:1", "hash_fx_2",
                                trades=[("2020-03-05T10:00:00", "2020-03-05T12:00:00")])
        stored = _record(world, backtest_id=later, document=_document(
            world, window_from_utc="2020-03-05T11:59:00Z", window_to_utc="2020-03-05T12:00:00Z",
            quotes=[{"time_utc": "2020-03-05T11:59:30Z", "bid": 110.0, "ask": 110.1}]))
        assert stored.closes == ("2020-03-05T12:00:00Z",)
        assert world.conn.execute(
            "SELECT count(*) FROM cost_conversion_evidence_bindings").fetchone() == (2,)

    def test_a_backtest_the_candidate_does_not_own_is_refused(self, world) -> None:
        stranger = _backtest(world.conn, "hash_unowned", _TRADES)
        before = _snapshot(world.conn)
        with pytest.raises(CostConversionEvidenceError, match="candidate"):
            _record(world, backtest_id=stranger)
        assert _snapshot(world.conn) == before

    def test_evidence_of_a_profile_not_bound_to_the_campaign_is_refused(self, world) -> None:
        _, other_profile = _campaign(world.conn, "camp_other", _jpy_profile(spread_points=3.0))
        other_sha = ExecutionProfileRepository(world.conn).runtime_projection(
            other_profile).campaign_profile_sha256
        before = _snapshot(world.conn)
        with pytest.raises(CostConversionEvidenceError, match="profile"):
            _record(world, document=_document(world, profile_sha256=other_sha))
        assert _snapshot(world.conn) == before


# --------------------------------------------------------------------------
# loading for evaluation
# --------------------------------------------------------------------------


class TestLoadBoundEvidence:
    def test_no_binding_loads_nothing(self, world) -> None:
        assert _load(world) is None

    def test_the_loaded_evidence_converts_the_evaluated_trades(self, world) -> None:
        stored = _record(world)
        evidence = _load(world)
        assert evidence.sha256 == stored.evidence_sha256
        profile = ExecutionProfileRepository(world.conn).runtime_projection(world.profile_id)
        facts = cost_facts_from_profile(profile.runtime_profile,
                                        profile_sha256=profile.campaign_profile_sha256,
                                        allow_currency_conversion=True)
        config = MonteCarloConfig(min_trades=2, cost_stress=_STRESS)
        series = extract_pnl_series(DealRepository(world.conn).list_for_backtest(world.backtest_id),
                                    config, cost_facts=facts, cost_conversion=evidence)
        # 0.001 x 100 000 x 1 lot = 100 JPY per point, at 1/125 and 1/100.
        assert series.cost_exposure.spread_cash_per_point == pytest.approx((0.8, 1.0))

    def test_another_authority_cannot_authenticate_the_batch(self, world) -> None:
        _record(world)
        with pytest.raises(CostConversionEvidenceError, match="signature"):
            _load(world, OTHER_AUTHORITY)

    def test_deals_that_no_longer_match_the_bound_closes_are_refused(self, world) -> None:
        _record(world)
        # Simulate out-of-band drift of the evaluated deals (the table is append-only).
        world.conn.execute("DROP TRIGGER deals_no_update")
        world.conn.execute("UPDATE deals SET time_utc='2020-03-04T09:00:00' "
                           "WHERE backtest_id=? AND direction='out' AND seq=3",
                           (world.backtest_id,))
        with pytest.raises(CostConversionEvidenceError, match="closes"):
            _load(world)

    def test_signed_rows_copied_into_another_database_do_not_authenticate(self, world) -> None:
        _record(world)
        conn = db.connect(":memory:")
        campaign, _ = _campaign(conn, "other-campaign", _jpy_profile())
        candidate = CandidateRepository(conn).create(
            campaign_id=campaign.id, candidate_id="other-public-candidate", params_json="{}",
            generation=1, parameter_count=1, complexity_score=1.0,
            created_at_utc="2020-01-01T00:00:00Z")
        backtest = _owned_backtest(conn, candidate.id, "sensitivity:0", "other-run-hash")
        assert (candidate.id, backtest) == (world.candidate_id, world.backtest_id)
        for table in ("cost_conversion_evidence", "cost_conversion_evidence_bindings"):
            cursor = world.conn.execute(f"SELECT * FROM {table}")  # noqa: S608
            columns = ",".join(column[0] for column in cursor.description)
            marks = ",".join("?" for _ in cursor.description)
            conn.execute(f"INSERT INTO {table} ({columns}) VALUES ({marks})",  # noqa: S608
                         cursor.fetchone())
        with pytest.raises(CostConversionEvidenceError, match="signature"):
            load_bound_evidence(conn, candidate_id=candidate.id, backtest_id=backtest,
                                authority=AUTHORITY)


# --------------------------------------------------------------------------
# storage guards (migration 096)
# --------------------------------------------------------------------------


class TestWriteOnceStorage:
    @pytest.mark.parametrize("statement", [
        "UPDATE cost_conversion_evidence SET provenance_json='{}'",
        "DELETE FROM cost_conversion_evidence",
        "UPDATE cost_conversion_evidence_bindings SET recorded_at_utc='2021-01-01T00:00:00Z'",
        "DELETE FROM cost_conversion_evidence_bindings",
    ])
    def test_rows_cannot_be_rewritten_or_deleted(self, world, statement) -> None:
        _record(world)
        before = _snapshot(world.conn)
        with pytest.raises(sqlite3.IntegrityError):
            world.conn.execute(statement)
        assert _snapshot(world.conn) == before

    def test_replace_cannot_overwrite_a_binding(self, world) -> None:
        _record(world)
        row = world.conn.execute(
            "SELECT candidate_id, backtest_id, evidence_id, closes_json, closes_sha256, "
            "authority_signature, recorded_at_utc FROM cost_conversion_evidence_bindings"
        ).fetchone()
        before = _snapshot(world.conn)
        with pytest.raises(sqlite3.IntegrityError):
            world.conn.execute(
                "INSERT OR REPLACE INTO cost_conversion_evidence_bindings (candidate_id, "
                "backtest_id, evidence_id, closes_json, closes_sha256, authority_signature, "
                "recorded_at_utc) VALUES (?,?,?,?,?,?,?)", row)
        assert _snapshot(world.conn) == before

    def test_a_raw_insert_still_needs_native_ownership(self, world) -> None:
        stored = _record(world)
        stranger = _backtest(world.conn, "hash_raw", _TRADES)
        closes = json.dumps(_CLOSES, separators=(",", ":"))
        with pytest.raises(sqlite3.IntegrityError, match="candidate"):
            world.conn.execute(
                "INSERT INTO cost_conversion_evidence_bindings (candidate_id, backtest_id, "
                "evidence_id, closes_json, closes_sha256, authority_signature, recorded_at_utc) "
                "VALUES (?,?,?,?,?,?,?)",
                (world.candidate_id, stranger, stored.evidence_id, closes,
                 hashlib.sha256(closes.encode()).hexdigest(), "0" * 64,
                 "2020-04-01T00:00:00Z"))

    def test_a_raw_evidence_row_must_hash_to_its_digest(self, world) -> None:
        document = json.dumps(_document(world), sort_keys=True, separators=(",", ":"))
        with pytest.raises(sqlite3.IntegrityError):
            world.conn.execute(
                "INSERT INTO cost_conversion_evidence (evidence_sha256, profile_id, "
                "profile_sha256, account_currency, profit_currency, profile_symbol, "
                "window_from_utc, window_to_utc, document_json, provenance_json, "
                "authority_signature, recorded_at_utc) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                ("b" * 64, world.profile_id, world.profile_sha256, "USD", "JPY", "USDJPY",
                 "2020-03-02T10:59:00Z", "2020-03-04T10:00:00Z", document,
                 json.dumps(PROVENANCE), "0" * 64, "2020-04-01T00:00:00Z"))


def test_upgrading_a_populated_95_database_changes_no_existing_row(tmp_path) -> None:
    from rtb.storage import schema

    path = tmp_path / "v95.db"
    conn = sqlite3.connect(path)
    schema.register_sqlite_functions(conn)
    schema.apply_migrations(conn, target_version=95)
    _campaign(conn, "camp_v95", _jpy_profile())
    conn.commit()
    tables = [name for (name,) in conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' "
        "AND name <> 'schema_migrations' ORDER BY name")]

    def rows():
        return {table: conn.execute(f"SELECT * FROM {table}").fetchall()  # noqa: S608
                for table in tables}

    before = rows()
    ledger = conn.execute("SELECT * FROM schema_migrations ORDER BY version").fetchall()
    schema.apply_migrations(conn)
    assert schema.current_version(conn) == schema.latest_version()
    assert rows() == before
    assert conn.execute("SELECT * FROM schema_migrations WHERE version <= 95 "
                        "ORDER BY version").fetchall() == ledger
    for table in ("cost_conversion_evidence", "cost_conversion_evidence_bindings"):
        assert conn.execute(f"SELECT count(*) FROM {table}").fetchone() == (0,)  # noqa: S608
    conn.close()
