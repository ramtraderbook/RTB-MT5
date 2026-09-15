"""Deterministic authenticated funnel fixtures for orchestrator tests only."""

from __future__ import annotations

import dataclasses
import hashlib
import json
import sqlite3
import tempfile
from pathlib import Path
from types import SimpleNamespace

from rtb.causality import CausalObservation, StrategyCausalityMetadata
from rtb.flow.models import (
    AcceptanceExample,
    EvaluationTiming,
    ExecutionSettings,
    MarketSpec,
    ParameterDefinition,
    ParameterType,
    PositionSizing,
    PositionSizingMode,
    SignalSpec,
    StrategyDesign,
)
from rtb.orchestrator.models import CandidateArtifacts, TesterDeps
from rtb.orchestrator.producers import (
    ProfessionalBoundaryExecution,
    build_final_oos_producer,
    build_revalidation_producer,
)
from rtb.orchestrator.staged_optimization import run_funnel_selection
from rtb.owned_process import (
    OwnedProcessMetadata,
    owned_artifact_composite_sha256,
    seal_post_run_artifacts,
    snapshot_spawn_origin,
)
from rtb.storage.campaigns import (
    CampaignExecutionProfileInput,
    Candidate,
    CandidateCausalAuthority,
    CandidateCausalAuthorityRepository,
    ExecutionProfileRepository,
)
from rtb.storage.evidence import StagedOptimizationRepository
from rtb.tester.exploratory import ExploratoryExecutionReceipt, ExploratoryReservation
from rtb.tester.profile import TesterExecutionProfile
from rtb.tester.receipt import (
    DatasetAttestation,
    EffectiveTesterConfiguration,
    PostRunEvidence,
    TesterExecutionReceipt,
)


def bind_profile(
    conn: sqlite3.Connection, *, campaign_id: int, profile: TesterExecutionProfile
) -> None:
    """Persist one deterministic decisive profile for a synthetic campaign."""
    existing = conn.execute(
        "SELECT 1 FROM campaign_execution_profiles WHERE campaign_id=?", (campaign_id,)
    ).fetchone()
    if existing is not None:
        return
    values = json.loads(profile.canonical_json())
    declared = {
        "model", "deposit", "tester_agent", "commission_per_lot", "slippage_points",
        "sessions", "timezone",
    }
    payload = {
        name: {
            "value": value,
            "source_kind": "declared" if name in declared else "observed",
            "source_identity": "operator" if name in declared else profile.terminal_id,
            "captured_at": "2026-01-01T00:00:00Z",
            "verification": "verified",
        }
        for name, value in values.items()
    }
    profile_json = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    stored = ExecutionProfileRepository(conn).put_once(
        profile=CampaignExecutionProfileInput(
            2,
            profile.model,
            profile_json,
            hashlib.sha256(profile_json.encode()).hexdigest(),
        ),
        recorded_at_utc="2026-01-01T00:00:00Z",
    )
    profile_id = stored.id
    conn.executemany(
        "INSERT INTO execution_profile_fields VALUES (?,?,?,?,?,?,?)",
        [
            (
                profile_id,
                name,
                json.dumps(field["value"], separators=(",", ":")),
                field["source_kind"],
                field["source_identity"],
                field["captured_at"],
                field["verification"],
            )
            for name, field in payload.items()
        ],
    )
    conn.execute(
        "INSERT INTO campaign_execution_profiles(campaign_id,profile_id,recorded_at_utc) "
        "VALUES (?,?, '2026-01-01T00:00:00Z')",
        (campaign_id, profile_id),
    )
    from rtb.storage.profile_authority import require_professionally_eligible

    require_professionally_eligible(
        schema_version=stored.schema_version,
        model=stored.model,
        profile_json=stored.profile_json,
        profile_sha256=stored.profile_sha256,
    )
    bound = ExecutionProfileRepository(conn).project_for_campaign(campaign_id)
    assert bound.decisive_status == "PROFILE_ELIGIBLE", bound


def synthetic_design_json(*, strategy_id: str) -> str:
    """Return a minimal valid design whose persisted evaluation mode is authoritative."""
    return StrategyDesign(
        schema_version=1,
        strategy_id=strategy_id,
        market=MarketSpec(symbol="EURUSD", timeframe="M15"),
        behavior="Deterministic test-only funnel fixture.",
        signals=SignalSpec(
            entry_description="Synthetic entry.", exit_description="Synthetic exit."
        ),
        risk=PositionSizing(mode=PositionSizingMode.FIXED_LOT, fixed_lot=0.1),
        execution=ExecutionSettings(evaluate_on=EvaluationTiming.CLOSED_BAR, max_positions=1),
        required_capabilities=(),
        parameters=(ParameterDefinition(
            name="period", type=ParameterType.INT, default=14, minimum=1, maximum=100,
            step=1, optimizable=True,
        ),),
        assumptions=(),
        acceptance_examples=(AcceptanceExample(
            example_id="synthetic", given="synthetic", expect="long",
            conditions={"signal": 1.0}, expected_long_signal=True,
        ),),
    ).model_dump_json()


def seed_causal_authority(
    conn: sqlite3.Connection,
    *,
    campaign_id: int,
    candidate: Candidate,
    artifacts: CandidateArtifacts,
    profile: TesterExecutionProfile,
) -> None:
    """Seed the immutable authority that decisive synthetic receipts bind."""
    from rtb.storage.campaigns import ExecutionProfileRepository

    projection = ExecutionProfileRepository(conn).project_for_campaign(campaign_id)
    runtime = ExecutionProfileRepository(conn).runtime_projection(projection.profile_id)
    CandidateCausalAuthorityRepository(conn).put_once(
        CandidateCausalAuthority(
            campaign_id=campaign_id,
            candidate_id=candidate.id,
            candidate_key=candidate.candidate_id,
            design_sha256="c" * 64,
            code_sha256=artifacts.code_sha256,
            campaign_profile_sha256=projection.profile_sha256 or "",
            runtime_profile_sha256=runtime.runtime_profile_sha256,
            server_timezone="UTC",
            manifest=(("trend", "H4", 1),),
            recorded_at_utc="2026-01-01T00:00:00Z",
        )
    )


@dataclasses.dataclass
class SyntheticFunnel:
    """Synthetic boundaries with authentic receipt and attempt lineage."""

    profile: TesterExecutionProfile
    report: object
    calls: list[SimpleNamespace] = dataclasses.field(default_factory=list)

    def _receipt(self, reservation, recorded_at_utc: str) -> TesterExecutionReceipt:
        """Mirror the passing schema-v6 receipt fixture exactly."""
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            journal, report = root / "journal.log", root / "report.htm"
            journal.write_bytes(b"before")
            report.write_bytes(b"synthetic report")
            origin = snapshot_spawn_origin(
                owner_name="Global\\synthetic-funnel",
                metadata=OwnedProcessMetadata(
                    7, recorded_at_utc, "terminal64.exe", "terminal64.exe /portable"
                ),
                terminal_data_dir=root, lease_sha256="7" * 64,
                journal_path=journal, report_path=report,
            )
            journal.write_bytes(b"before\nsealed")
            owned = seal_post_run_artifacts(
                origin, owner_name="Global\\synthetic-funnel",
                journal_path=journal, report_path=report,
            )
        post = PostRunEvidence(
            reservation_sha256=reservation.canonical_sha256(),
            causal_authority_sha256=reservation.causal_authority_sha256,
            terminal_id=self.profile.terminal_id, terminal_build=self.profile.terminal_build,
            dataset_sha256=self.profile.dataset_sha256, model=4,
            actual_period=reservation.requested_period,
            effective_parameters_json=reservation.requested_parameters_json,
            actual_window_from_utc=reservation.requested_window_from_utc,
            actual_window_to_utc=reservation.requested_window_to_utc,
            report_sha256=owned.report_sha256, delivered_stream_count=1,
            delivered_stream_sha256="a" * 64, frame_sha256="c" * 64,
            spawn_origin_json=origin.canonical_json(),
            artifact_evidence_json=owned.canonical_json(),
            owned_composite_sha256=owned_artifact_composite_sha256(origin, owned),
        )
        return TesterExecutionReceipt.create(
            requested_profile=self.profile,
            effective=EffectiveTesterConfiguration.from_profile(self.profile, model=4),
            dataset=DatasetAttestation(
                self.profile.dataset_sha256, "a" * 64, "a" * 64, "a" * 64,
                window_from_utc=reservation.requested_window_from_utc,
                window_to_utc=reservation.requested_window_to_utc,
                pinned_window_sha256="a" * 64,
                pinned_count=1,
                pre_run_count=1,
                consumed_count=1,
                post_run_count=1,
            ),
            report_sha256=owned.report_sha256, recorded_at_utc=recorded_at_utc,
            reservation_identity=reservation, post_run_evidence=post,
        )

    def __call__(self, **kwargs: object) -> ProfessionalBoundaryExecution:
        reservation = kwargs["reservation"]
        stage = str(kwargs["stage"])
        self.calls.append(SimpleNamespace(stage=stage, model=4))
        receipt = self._receipt(reservation, str(kwargs["recorded_at_utc"]))
        metadata = StrategyCausalityMetadata(
            1,
            2,
            (
                CausalObservation(
                    "trend",
                    "H4",
                    "2020-01-02T16:00:00Z",
                    "2020-01-02T20:00:00Z",
                    "2020-01-02T20:00:00Z",
                    "2020-01-02T20:00:00Z",
                    2,
                ),
            ),
        )
        diagnostic = json.dumps(
            {
                "schema": "rtb.attested-diagnostic/v1",
                "attempt_id": str(kwargs["attempt_id"]),
                "reservation_sha256": reservation.canonical_sha256(),
                "receipt_sha256": receipt.canonical_sha256(),
                "metadata": json.loads(metadata.canonical_json()),
            },
            sort_keys=True,
            separators=(",", ":"),
        ).encode()
        return ProfessionalBoundaryExecution(
            receipt, self.report.metrics.total_net_profit, self.report.metrics.total_trades,
            diagnostic_log=diagnostic, report=self.report,
        )

    def optimization_fn(self, *, conn, candidate, parameters, config, now_fn, **_kwargs):
        """Run the real Model1-only funnel selection persistence path."""
        from rtb.optimization.config import PromotionPolicyV1
        from rtb.optimization.grid import generate_optimization_grid

        points = tuple(
            dict(point.params) for point in generate_optimization_grid(parameters, config)
        )
        ranges = {
            axis.name: (
                str(min(point[axis.name] for point in points)),
                str(max(point[axis.name] for point in points)),
            )
            for axis in config.axes
        }
        policy = PromotionPolicyV1(
            config.promotion_quantum,
            ranges,
            config.promotion_plateau_radius, config.promotion_plateau_epsilon,
            config.promotion_minimum_neighbours, config.promotion_shortlist_k,
            config.promotion_minimum_k, "net_profit_over_max_drawdown",
        )

        def execute(stage, point, dispatch):
            assert stage == "SCREENING_MODEL1_M1_OHLC"
            self.calls.append(SimpleNamespace(stage=stage, model=1, parameters=dict(point)))
            from rtb.storage.generation_attempts import GenerationAttemptRepository

            generation = GenerationAttemptRepository(conn).selected(candidate.candidate_id)
            reservation = ExploratoryReservation(
                candidate.candidate_id, dispatch.dispatch_id, dispatch.plan_sha256,
                generation.attempt_id,
                GenerationAttemptRepository(conn).code_sha256(generation.attempt_id),
                self.profile.canonical_sha256(),
                json.dumps(point, sort_keys=True, separators=(",", ":")), self.profile.symbol,
                "M1", "2020-01-01T00:00:00Z", "2021-05-31T00:00:00Z", "f" * 64,
            )
            receipt = ExploratoryExecutionReceipt(
                1, reservation, 1, "M1_OHLC", "a" * 64, "b" * 64, "c" * 64,
                "d" * 64, "e" * 64, "f" * 64, now_fn(),
            )
            return (
                {"objective": str(sum(float(value) for value in point.values())),
                 "selectable": True, "metrics": {"net_profit": self.report.metrics.total_net_profit,
                 "max_drawdown": self.report.metrics.max_drawdown,
                 "total_trades": self.report.metrics.total_trades}},
                json.loads(receipt.canonical_json()),
            )

        return run_funnel_selection(
            StagedOptimizationRepository(conn), candidate_id=candidate.id, points=points,
            policy=policy, execute=execute, now_fn=now_fn,
        )

    def deps(self, base: TesterDeps) -> TesterDeps:
        return dataclasses.replace(
            base,
            optimization_fn=self.optimization_fn,
            revalidation_producer_fn=build_revalidation_producer(self),
            final_oos_fn=build_final_oos_producer(self, oos_spend_confirmed=True),
        )
