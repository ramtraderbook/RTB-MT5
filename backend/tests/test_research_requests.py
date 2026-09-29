from __future__ import annotations

import hashlib
import json
import sqlite3

import pytest

from rtb.flow.models import (
    AcceptanceExample,
    Direction,
    EvaluationTiming,
    ExecutionSettings,
    MarketSpec,
    PositionSizing,
    PositionSizingMode,
    SignalSpec,
    StrategyDesign,
    StrategyRequest,
)
from rtb.requests import (
    ResearchExecutionMode,
    ResearchRequestConflictError,
    ResearchRequestRecord,
    ResearchRequestRepository,
    ResearchRequestStage,
    ResearchRequestValidationError,
    ResearchTargetRejectedError,
    advance_research_request,
    submit_research_request,
)
from rtb.storage import db
from rtb.storage.campaigns import Campaign, CampaignRepository


def _request() -> StrategyRequest:
    return StrategyRequest(
        symbol="EURUSD",
        timeframe="H1",
        directions=frozenset({Direction.LONG}),
        reference_capital=10_000,
        position_sizing=PositionSizing(
            mode=PositionSizingMode.FIXED_LOT,
            fixed_lot=0.1,
        ),
        execution=ExecutionSettings(
            evaluate_on=EvaluationTiming.CLOSED_BAR,
            max_positions=1,
        ),
        logic="Enter on a closed-bar trend signal and exit deterministically.",
    )


def _campaign(conn, *, campaign_id: str = "campaign-natural-request") -> Campaign:
    return CampaignRepository(conn).create(
        campaign_id=campaign_id,
        spec_json=json.dumps({"symbol": "EURUSD", "timeframe": "H1"}),
        limits={
            "max_candidates": 10,
            "max_generations": 5,
            "max_optimization_passes": 3,
            "max_campaign_runtime_seconds": 3600,
            "max_parameter_count": 20,
            "max_strategy_complexity_score": 100.0,
        },
        train_start_utc="2020-01-01",
        train_end_utc="2021-01-01",
        validation_start_utc="2021-01-01",
        validation_end_utc="2021-06-01",
        oos_start_utc="2021-06-01",
        oos_end_utc="2022-01-01",
        created_at_utc="2026-08-14T00:00:00Z",
    )


def _submission(*, ambiguities: tuple[str, ...] = ()) -> dict[str, object]:
    return {
        "request": _request(),
        "assumptions": ("Signals are evaluated on closed bars.",),
        "ambiguities": ambiguities,
        "provider_metadata": {"provider": "terminal", "model": "caller-owned"},
        "design": StrategyDesign(
            schema_version=1,
            strategy_id="natural-request-strategy",
            market=MarketSpec(symbol="EURUSD", timeframe="H1"),
            behavior="A deterministic closed-bar trend strategy.",
            # T4b: this fixture's own `_request()` declares
            # `directions=frozenset({Direction.LONG})` and the design's one
            # acceptance example is its closed-bar trend ENTRY, so the
            # direction is named LONG from this fixture's own declaration --
            # never as a universal default for every design.
            declared_directions=(Direction.LONG,),
            signals=SignalSpec(
                entry_description="Enter on the declared closed-bar trend signal.",
                exit_description="Exit when the declared trend signal reverses.",
            ),
            risk=PositionSizing(mode=PositionSizingMode.FIXED_LOT, fixed_lot=0.1),
            execution=ExecutionSettings(
                evaluate_on=EvaluationTiming.CLOSED_BAR,
                max_positions=1,
            ),
            required_capabilities=(),
            parameters=(),
            assumptions=("Signals use closed bars only.",),
            acceptance_examples=(
                AcceptanceExample(
                    example_id="trend-entry",
                    given="A closed bar confirms the trend.",
                    expect="The declared entry signal is evaluated.",
                ),
            ),
        ),
    }


def _undeclared_submission() -> dict[str, object]:
    """`_submission()` with the direction declaration removed.

    T4b: `declared_directions` is an OPTIONAL field whose `None` value means
    UNKNOWN, so a caller can hand this boundary a model-valid design that has
    stated no direction. The design is derived from `_submission()`'s own by
    `model_copy`, so the missing declaration is the ONLY difference under test.
    """
    submission = _submission()
    design = submission["design"]
    assert isinstance(design, StrategyDesign)
    submission["design"] = design.model_copy(update={"declared_directions": None})
    return submission


def _declared_design() -> StrategyDesign:
    design = _submission()["design"]
    assert isinstance(design, StrategyDesign)
    # Named from the request's own declaration and this fixture's own prose
    # ("Enter on a declared closed-bar trend signal"): the direction is LONG
    # because this fixture says so, never as a universal default.
    assert _request().directions == frozenset({Direction.LONG})
    assert design.declared_directions == (Direction.LONG,)
    return design


def _historical_committed_advance(
    monkeypatch: pytest.MonkeyPatch,
) -> tuple[
    sqlite3.Connection,
    Campaign,
    ResearchRequestRepository,
    ResearchRequestRecord,
    ResearchRequestRecord,
]:
    """Commit a `READY_FOR_AUTHORING` request as the PRE-gate boundary did.

    The 12 persisted requests this regression is about were admitted before
    `advance_research_request` ran the first-registration gate at all, so their
    immutable stored design legitimately carries `declared_directions=None`.
    The ONLY thing patched is the flow admission seam, and only while that
    historical state is created: `monkeypatch.context()` restores the real
    validator before the helper returns, so every replay under test exercises
    production code untouched. Nothing here touches `research.db`; the database
    is a private `:memory:` one.
    """
    conn = db.connect(":memory:")
    campaign = _campaign(conn)
    repository = ResearchRequestRepository(conn)
    historical_design = _declared_design().model_copy(
        update={"declared_directions": None}
    )
    with monkeypatch.context() as pre_gate:
        pre_gate.setattr(
            "rtb.requests.service.validate_strategy_design_for_registration",
            lambda design: None,
        )
        created = submit_research_request(
            repository,
            campaign_id=campaign.id,
            instruction="Closed-bar trend strategy",
            mode=ResearchExecutionMode.STAGED,
            **{**_submission(), "design": historical_design},
            idempotency_key="historical-submit",
            now_utc="2026-08-14T00:00:00Z",
        )
        advanced = advance_research_request(
            repository,
            request_id=created.request_id,
            idempotency_key="historical-advance",
            now_utc="2026-08-14T00:00:01Z",
        )
    return conn, campaign, repository, created, advanced


def test_committed_advance_replay_outlives_an_admission_gate_its_design_predates(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """T4b replay regression: replay re-reads the commit, it never re-admits.

    The gate guards admission of a NEW design; an exact replay of an already
    committed ADVANCE writes no design, no checkpoint and no action, so
    refusing it because the immutable stored design predates the gate breaks a
    legitimate idempotent retry on records the factory itself produced.
    """
    conn, _campaign_row, repository, created, advanced = _historical_committed_advance(
        monkeypatch
    )
    assert advanced.stage is ResearchRequestStage.READY_FOR_AUTHORING
    assert conn.execute("SELECT COUNT(*) FROM strategy_designs").fetchone()[0] == 0

    replayed = advance_research_request(
        repository,
        request_id=created.request_id,
        idempotency_key="historical-advance",
        now_utc="2026-08-14T00:00:02Z",
    )

    assert replayed.request_id == advanced.request_id
    assert replayed.stage is advanced.stage
    assert replayed.updated_at_utc == advanced.updated_at_utc
    assert repository.checkpoints(created.request_id) == (
        ResearchRequestStage.REQUEST_VALIDATED,
        ResearchRequestStage.READY_FOR_AUTHORING,
    )
    assert conn.execute(
        "SELECT COUNT(*) FROM research_request_actions WHERE action='ADVANCE'"
    ).fetchone()[0] == 1
    assert conn.execute("SELECT COUNT(*) FROM strategy_designs").fetchone()[0] == 0

    # The gate is skipped for the committed replay ONLY. A NEW advance on the
    # same historical record is still refused by it, and its key is unburned.
    with pytest.raises(ResearchRequestValidationError, match="declared_directions"):
        advance_research_request(
            repository,
            request_id=created.request_id,
            idempotency_key="historical-advance-second",
            now_utc="2026-08-14T00:00:03Z",
        )
    assert repository.find_action("historical-advance-second") is None
    assert repository.checkpoints(created.request_id) == (
        ResearchRequestStage.REQUEST_VALIDATED,
        ResearchRequestStage.READY_FOR_AUTHORING,
    )

    # A changed design under the EXISTING key gains no authority either.
    with pytest.raises(ResearchRequestValidationError, match="differs from the immutable"):
        advance_research_request(
            repository,
            request_id=created.request_id,
            design=_declared_design(),
            idempotency_key="historical-advance",
            now_utc="2026-08-14T00:00:04Z",
        )
    assert repository.checkpoints(created.request_id) == (
        ResearchRequestStage.REQUEST_VALIDATED,
        ResearchRequestStage.READY_FOR_AUTHORING,
    )


def test_a_foreign_key_never_replays_into_a_historical_request(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """TRIANGULATE: the early replay is an EXACT identity, not a key lookup.

    An ADVANCE key burned on another request must not be able to return that
    request's projection here, and the target must keep its own checkpoint.
    """
    conn, campaign, repository, _created, _advanced = _historical_committed_advance(
        monkeypatch
    )
    other = submit_research_request(
        repository,
        campaign_id=campaign.id,
        instruction="Closed-bar trend strategy",
        mode=ResearchExecutionMode.STAGED,
        **_submission(),
        idempotency_key="other-submit",
        now_utc="2026-08-14T00:00:05Z",
    )

    with pytest.raises(ResearchRequestConflictError, match="different intent"):
        advance_research_request(
            repository,
            request_id=other.request_id,
            design=_declared_design(),
            idempotency_key="historical-advance",
            now_utc="2026-08-14T00:00:06Z",
        )

    assert repository.checkpoints(other.request_id) == (
        ResearchRequestStage.REQUEST_VALIDATED,
    )
    assert repository.get(other.request_id).stage is ResearchRequestStage.REQUEST_VALIDATED
    assert conn.execute(
        "SELECT COUNT(*) FROM research_request_actions WHERE action='ADVANCE'"
    ).fetchone()[0] == 1


def _canonical_sha256(payload: object) -> str:
    """Digest one canonical intent payload the way this boundary does.

    Written out here instead of imported from `rtb.requests.service` on
    purpose: the digest rule IS the regression under test, so the historical
    digest must be computed independently of the code that will be changed to
    recognise it.
    """
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def _advance_intent_sha256(*, request_id: str, campaign_id: int, design: object) -> str:
    return _canonical_sha256(
        {
            "action": "ADVANCE",
            "request_id": request_id,
            "campaign_id": campaign_id,
            "design": design,
        }
    )


def _pre_field_committed_advance() -> tuple[
    sqlite3.Connection,
    Campaign,
    ResearchRequestRepository,
    ResearchRequestRecord,
    ResearchRequestRecord,
]:
    """Commit a `READY_FOR_AUTHORING` request as the PRE-FIELD boundary did.

    `_historical_committed_advance` (above) models a stored design whose
    `declared_directions` key is PRESENT and `null`. The 12 persisted requests
    this follow-up is about have the key ABSENT from `design_json` entirely,
    because the field did not exist when they were written. That difference is
    the whole regression: re-serialising such a row through today's
    `StrategyDesign` ADDS the key back as `null`, so a digest recomputed from
    the model can never match the digest the pre-field boundary wrote -- only a
    digest taken over the persisted RAW object can.

    Nothing is monkeypatched and no write-once guard is bypassed: the
    historical shape is written through the sanctioned
    `ResearchRequestRepository.insert_request`/`advance` API, which takes the
    persisted design text and the intent digest as parameters, against a
    private `:memory:` database. `research.db` is never touched.
    """
    conn = db.connect(":memory:")
    campaign = _campaign(conn)
    repository = ResearchRequestRepository(conn)
    instruction = "Closed-bar trend strategy"
    assumptions = ("Signals are evaluated on closed bars.",)
    provider_metadata = {"provider": "terminal", "model": "caller-owned"}
    raw_design = json.loads(_declared_design().model_dump_json())
    assert raw_design.pop("declared_directions") == ["long"]
    persisted_design_json = json.dumps(raw_design, sort_keys=True, separators=(",", ":"))
    created = repository.insert_request(
        campaign_id=campaign.id,
        instruction=instruction,
        instruction_sha256=hashlib.sha256(instruction.encode("utf-8")).hexdigest(),
        normalized_request_json=_request().model_dump_json(),
        design_json=persisted_design_json,
        assumptions_json=json.dumps(list(assumptions)),
        ambiguities_json="[]",
        provider_metadata_json=json.dumps(provider_metadata),
        mode=ResearchExecutionMode.STAGED,
        stage=ResearchRequestStage.REQUEST_VALIDATED,
        design_id=None,
        idempotency_key="pre-field-submit",
        intent_sha256=_canonical_sha256(
            {
                "campaign_id": campaign.id,
                "instruction": instruction,
                "mode": ResearchExecutionMode.STAGED.value,
                "request": json.loads(_request().model_dump_json()),
                "design": raw_design,
                "assumptions": list(assumptions),
                "ambiguities": [],
                "provider_metadata": provider_metadata,
            }
        ),
        now_utc="2026-08-14T00:00:00Z",
    )
    advanced = repository.advance(
        created,
        stage=ResearchRequestStage.READY_FOR_AUTHORING,
        design_id=None,
        idempotency_key="pre-field-advance",
        intent_sha256=_advance_intent_sha256(
            request_id=created.request_id,
            campaign_id=campaign.id,
            design=raw_design,
        ),
        artifact_json=persisted_design_json,
        now_utc="2026-08-14T00:00:01Z",
    )
    return conn, campaign, repository, created, advanced


def test_a_pre_field_advance_replays_from_its_persisted_raw_digest_alone() -> None:
    """F1 follow-up RED: the real rows are key-ABSENT, not null-present.

    The prior replay fix authenticates a digest taken over the design
    re-serialised through TODAY's `StrategyDesign`. A row written before
    `declared_directions` existed persists no such key, while re-serialising it
    now puts one back as `null`, so that digest can never match the commit and
    the retry is refused by the direction admission gate instead of replaying.
    The persisted RAW object reproduces the historical digest exactly.
    """
    conn, _campaign_row, repository, created, advanced = _pre_field_committed_advance()
    stored = repository.get(created.request_id)
    assert stored.design_json is not None
    # The mismatch is asserted, not assumed: no key in the row, a `null` key in
    # the model's own re-serialisation of that same row.
    raw_design = json.loads(stored.design_json)
    assert "declared_directions" not in raw_design
    remodelled = StrategyDesign.model_validate_json(stored.design_json)
    assert remodelled.declared_directions is None
    assert remodelled.model_dump(mode="json")["declared_directions"] is None
    assert remodelled.model_dump(mode="json") != raw_design

    committed = repository.find_action("pre-field-advance")
    assert committed is not None
    assert committed.intent_sha256 == _advance_intent_sha256(
        request_id=created.request_id, campaign_id=stored.campaign_id, design=raw_design
    )
    assert committed.intent_sha256 != _advance_intent_sha256(
        request_id=created.request_id,
        campaign_id=stored.campaign_id,
        design=remodelled.model_dump(mode="json"),
    )

    replayed = advance_research_request(
        repository,
        request_id=created.request_id,
        idempotency_key="pre-field-advance",
        now_utc="2026-08-14T00:00:02Z",
    )

    assert replayed.request_id == advanced.request_id
    assert replayed.stage is ResearchRequestStage.READY_FOR_AUTHORING
    assert replayed.updated_at_utc == advanced.updated_at_utc
    assert repository.checkpoints(created.request_id) == (
        ResearchRequestStage.REQUEST_VALIDATED,
        ResearchRequestStage.READY_FOR_AUTHORING,
    )
    assert conn.execute(
        "SELECT COUNT(*) FROM research_request_actions WHERE action='ADVANCE'"
    ).fetchone()[0] == 1

    # The same projection comes back when the caller re-supplies the immutable
    # stored design explicitly under the same key: the raw digest admits an
    # IDENTICAL model, never a rewrite of it.
    resupplied = advance_research_request(
        repository,
        request_id=created.request_id,
        design=remodelled,
        idempotency_key="pre-field-advance",
        now_utc="2026-08-14T00:00:03Z",
    )
    assert resupplied.updated_at_utc == advanced.updated_at_utc
    assert conn.execute(
        "SELECT COUNT(*) FROM research_request_actions WHERE action='ADVANCE'"
    ).fetchone()[0] == 1


def test_a_pre_field_advance_replay_admits_no_new_key_and_no_changed_design() -> None:
    """TRIANGULATE: the raw digest authenticates a REPLAY, never an admission.

    A brand-new key on the same historical record is still judged by the
    CURRENT admission gate, and a design that differs from the immutable stored
    one gains nothing from the burned key even though it is itself admissible.
    """
    conn, _campaign_row, repository, created, _advanced = _pre_field_committed_advance()

    with pytest.raises(ResearchRequestValidationError, match="declared_directions"):
        advance_research_request(
            repository,
            request_id=created.request_id,
            idempotency_key="pre-field-advance-second",
            now_utc="2026-08-14T00:00:02Z",
        )
    assert repository.find_action("pre-field-advance-second") is None

    with pytest.raises(ResearchRequestValidationError, match="differs from the immutable"):
        advance_research_request(
            repository,
            request_id=created.request_id,
            design=_declared_design(),
            idempotency_key="pre-field-advance",
            now_utc="2026-08-14T00:00:03Z",
        )

    assert repository.checkpoints(created.request_id) == (
        ResearchRequestStage.REQUEST_VALIDATED,
        ResearchRequestStage.READY_FOR_AUTHORING,
    )
    assert conn.execute(
        "SELECT COUNT(*) FROM research_request_actions WHERE action='ADVANCE'"
    ).fetchone()[0] == 1


def test_a_foreign_key_never_replays_a_pre_field_advance_into_another_request() -> None:
    """TRIANGULATE: the raw digest branch is bound to ONE request and campaign."""
    conn, campaign, repository, _created, _advanced = _pre_field_committed_advance()
    other = submit_research_request(
        repository,
        campaign_id=campaign.id,
        instruction="Closed-bar trend strategy",
        mode=ResearchExecutionMode.STAGED,
        **_submission(),
        idempotency_key="pre-field-other-submit",
        now_utc="2026-08-14T00:00:04Z",
    )

    with pytest.raises(ResearchRequestConflictError, match="different intent"):
        advance_research_request(
            repository,
            request_id=other.request_id,
            idempotency_key="pre-field-advance",
            now_utc="2026-08-14T00:00:05Z",
        )

    assert repository.checkpoints(other.request_id) == (
        ResearchRequestStage.REQUEST_VALIDATED,
    )
    assert repository.get(other.request_id).stage is ResearchRequestStage.REQUEST_VALIDATED
    assert conn.execute(
        "SELECT COUNT(*) FROM research_request_actions WHERE action='ADVANCE'"
    ).fetchone()[0] == 1


def _pre_field_create_submission() -> dict[str, object]:
    """The pre-field CALLER payload for the historical key-absent CREATE.

    `_pre_field_committed_advance` writes that historical row through the
    sanctioned repository API; this is the same call a caller makes today,
    carrying the ONE model that reparses equal to it: the direction declaration
    absent, which the current `StrategyDesign` reads back as `None`.
    """
    return {
        **_submission(),
        "design": _declared_design().model_copy(update={"declared_directions": None}),
    }


def _pre_field_create_kwargs(campaign_id: int) -> dict[str, object]:
    """The full `submit_research_request` arguments that created the row."""
    return {
        "campaign_id": campaign_id,
        "instruction": "Closed-bar trend strategy",
        "mode": ResearchExecutionMode.STAGED,
        **_pre_field_create_submission(),
        "idempotency_key": "pre-field-submit",
    }


def test_a_pre_field_create_replays_its_original_projection_after_an_advance() -> None:
    """RED: a CREATE retry re-reads the commit, it never re-admits the design.

    The prior ADVANCE replay fix authenticates a retry from the persisted RAW
    design columns. The SAME regression exists one action earlier: the
    pre-field boundary wrote a `design_json` with no `declared_directions` key,
    so a digest recomputed today over the re-serialised model can never match
    what that commit recorded, and `submit_research_request` refused the retry
    at the direction admission gate instead of replaying it. The projection
    returned is the CREATE action's own -- `REQUEST_VALIDATED` at that action's
    timestamp, even though the request has since advanced -- and nothing is
    written.
    """
    conn, campaign, repository, created, advanced = _pre_field_committed_advance()
    assert created.stage is ResearchRequestStage.REQUEST_VALIDATED
    assert advanced.stage is ResearchRequestStage.READY_FOR_AUTHORING
    stored = repository.get(created.request_id)
    assert stored.updated_at_utc != created.updated_at_utc

    replayed = submit_research_request(
        repository,
        **_pre_field_create_kwargs(campaign.id),
        now_utc="2026-08-14T00:00:02Z",
    )

    assert replayed.request_id == created.request_id
    assert replayed.stage is ResearchRequestStage.REQUEST_VALIDATED
    assert replayed.updated_at_utc == created.updated_at_utc
    assert replayed.design_id is None
    assert repository.get(created.request_id) == stored
    assert repository.checkpoints(created.request_id) == (
        ResearchRequestStage.REQUEST_VALIDATED,
        ResearchRequestStage.READY_FOR_AUTHORING,
    )
    assert conn.execute("SELECT COUNT(*) FROM research_requests").fetchone()[0] == 1
    assert conn.execute(
        "SELECT COUNT(*) FROM research_request_actions WHERE action='CREATE'"
    ).fetchone()[0] == 1
    assert conn.execute("SELECT COUNT(*) FROM strategy_designs").fetchone()[0] == 0


def test_a_pre_field_create_replay_is_never_authenticated_by_a_changed_submission() -> None:
    """TRIANGULATE: the raw digest authenticates ONE exact submission.

    The raw branch digests the STORED columns, so it must first prove the
    caller's own submission is the stored one: instruction, request, design,
    mode, assumptions, ambiguities and provider metadata. A changed field falls
    through to the ordinary path, where every existing ordering rule still
    applies -- the admission gate first, the key conflict after it -- and the
    burned key keeps the commit it already names.
    """
    conn, campaign, repository, created, _advanced = _pre_field_committed_advance()
    stored = repository.get(created.request_id)

    # A changed DESIGN: the declaration the pre-field row predates repasses the
    # current gate and still gains nothing from the burned key.
    with pytest.raises(ResearchRequestConflictError, match="different intent"):
        submit_research_request(
            repository,
            **{**_pre_field_create_kwargs(campaign.id), "design": _declared_design()},
            now_utc="2026-08-14T00:00:02Z",
        )

    # A changed REQUEST: `reference_capital` is in the CREATE intent and in no
    # campaign-binding check, so only the intent itself can refuse it.
    changed_request = _request().model_copy(update={"reference_capital": 50_000})
    with pytest.raises(ResearchRequestConflictError, match="different intent"):
        submit_research_request(
            repository,
            **{
                **_pre_field_create_kwargs(campaign.id),
                "request": changed_request,
                "design": _declared_design(),
            },
            now_utc="2026-08-14T00:00:03Z",
        )

    # A changed INSTRUCTION and changed PROVIDER METADATA keep the stored model
    # exactly, so the replay match fails on text alone and the SAME current gate
    # still speaks for the non-replay.
    with pytest.raises(ResearchRequestValidationError, match="declared_directions"):
        submit_research_request(
            repository,
            **{
                **_pre_field_create_kwargs(campaign.id),
                "instruction": "A different strategy",
            },
            now_utc="2026-08-14T00:00:04Z",
        )
    with pytest.raises(ResearchRequestValidationError, match="declared_directions"):
        submit_research_request(
            repository,
            **{
                **_pre_field_create_kwargs(campaign.id),
                "provider_metadata": {"provider": "another-terminal"},
            },
            now_utc="2026-08-14T00:00:05Z",
        )

    assert repository.get(created.request_id) == stored
    assert conn.execute("SELECT COUNT(*) FROM research_requests").fetchone()[0] == 1
    assert conn.execute("SELECT COUNT(*) FROM research_request_actions").fetchone()[0] == 2
    assert conn.execute("SELECT COUNT(*) FROM strategy_designs").fetchone()[0] == 0


def test_a_pre_field_create_replay_is_bound_to_its_own_campaign() -> None:
    """TRIANGULATE: the raw digest is bound to ONE campaign, not one key alone."""
    conn, campaign, repository, created, _advanced = _pre_field_committed_advance()
    other_campaign = _campaign(conn, campaign_id="campaign-natural-request-other")

    with pytest.raises(ResearchRequestValidationError, match="declared_directions"):
        submit_research_request(
            repository,
            **_pre_field_create_kwargs(other_campaign.id),
            now_utc="2026-08-14T00:00:02Z",
        )

    committed = repository.find_action("pre-field-submit")
    assert committed is not None
    assert committed.campaign_id == campaign.id
    assert repository.get(created.request_id).campaign_id == campaign.id
    assert conn.execute("SELECT COUNT(*) FROM research_requests").fetchone()[0] == 1
    assert conn.execute(
        "SELECT COUNT(*) FROM research_request_actions WHERE action='CREATE'"
    ).fetchone()[0] == 1


def test_a_new_key_never_replays_a_pre_field_create_and_stays_unburned() -> None:
    """TRIANGULATE: the raw branch authenticates a REPLAY, never an admission.

    A brand-new key is judged by the CURRENT admission gate, writes nothing, and
    -- because the refusal precedes every write -- carries the corrected retry
    under the very same key.
    """
    conn, campaign, repository, created, _advanced = _pre_field_committed_advance()

    with pytest.raises(ResearchRequestValidationError, match="declared_directions"):
        submit_research_request(
            repository,
            **{
                **_pre_field_create_kwargs(campaign.id),
                "idempotency_key": "pre-field-submit-second",
            },
            now_utc="2026-08-14T00:00:02Z",
        )

    assert repository.find_action("pre-field-submit-second") is None
    assert conn.execute("SELECT COUNT(*) FROM research_requests").fetchone()[0] == 1
    assert conn.execute("SELECT COUNT(*) FROM research_request_actions").fetchone()[0] == 2

    corrected = submit_research_request(
        repository,
        **{
            **_pre_field_create_kwargs(campaign.id),
            "design": _declared_design(),
            "idempotency_key": "pre-field-submit-second",
        },
        now_utc="2026-08-14T00:00:03Z",
    )

    assert corrected.stage is ResearchRequestStage.REQUEST_VALIDATED
    assert corrected.request_id != created.request_id
    assert repository.find_action("pre-field-submit-second") is not None
    assert conn.execute("SELECT COUNT(*) FROM research_requests").fetchone()[0] == 2


def test_a_clarification_create_replays_without_a_design() -> None:
    """The design-less CREATE is the case the admission gate must never see."""
    conn = db.connect(":memory:")
    campaign = _campaign(conn)
    repository = ResearchRequestRepository(conn)
    kwargs = dict(
        campaign_id=campaign.id,
        instruction="Trade a trend somehow",
        mode=ResearchExecutionMode.AUTOMATIC,
        **{**_submission(ambiguities=("exit rule is missing",)), "design": None},
        idempotency_key="clarification-create",
        now_utc="2026-08-14T00:00:00Z",
    )

    created = submit_research_request(repository, **kwargs)
    replayed = submit_research_request(repository, **kwargs)

    assert created.stage is ResearchRequestStage.CLARIFICATION_REQUIRED
    assert replayed.request_id == created.request_id
    assert replayed.stage is ResearchRequestStage.CLARIFICATION_REQUIRED
    assert replayed.updated_at_utc == created.updated_at_utc
    assert conn.execute("SELECT COUNT(*) FROM research_requests").fetchone()[0] == 1
    assert conn.execute("SELECT COUNT(*) FROM research_request_actions").fetchone()[0] == 1


def test_undeclared_direction_is_refused_without_partial_writes_and_retries_cleanly() -> None:
    """T4b: the direction admission gate is reachable from this boundary too.

    `DirectionDeclarationError` subclasses `DesignValidationError`/`FlowError`,
    NOT `ValueError`, so without an explicit mapping it escapes this service as
    an untyped flow error. It must instead be a typed
    `ResearchRequestValidationError` that MCP and mission can consume, raised
    before any row is written, and the SAME idempotency key must be reusable by
    the corrected retry.
    """
    conn = db.connect(":memory:")
    campaign = _campaign(conn)
    repository = ResearchRequestRepository(conn)
    kwargs = dict(
        campaign_id=campaign.id,
        instruction="Closed-bar trend strategy",
        mode=ResearchExecutionMode.STAGED,
        idempotency_key="undeclared-direction-submit",
        now_utc="2026-08-14T00:00:00Z",
    )

    with pytest.raises(ResearchRequestValidationError, match="declared_directions"):
        submit_research_request(repository, **{**kwargs, **_undeclared_submission()})

    assert conn.execute("SELECT COUNT(*) FROM research_requests").fetchone()[0] == 0
    assert conn.execute("SELECT COUNT(*) FROM research_request_actions").fetchone()[0] == 0
    assert repository.find_action("undeclared-direction-submit") is None

    corrected = submit_research_request(repository, **{**kwargs, **_submission()})

    assert corrected.stage is ResearchRequestStage.REQUEST_VALIDATED
    assert conn.execute("SELECT COUNT(*) FROM research_requests").fetchone()[0] == 1


def test_advance_refuses_an_undeclared_direction_design_without_a_checkpoint() -> None:
    """T4b: the same mapping at the advance gate, with no partial checkpoint.

    The refusal must precede the "differs from the immutable submitted design"
    check -- it is the more fundamental defect -- and must leave the request at
    its last committed stage so the corrected retry can commit normally under
    the very same idempotency key.
    """
    conn = db.connect(":memory:")
    campaign = _campaign(conn)
    repository = ResearchRequestRepository(conn)
    created = submit_research_request(
        repository,
        campaign_id=campaign.id,
        instruction="Closed-bar trend strategy",
        mode=ResearchExecutionMode.STAGED,
        **_submission(),
        idempotency_key="undeclared-direction-advance-submit",
        now_utc="2026-08-14T00:00:00Z",
    )
    undeclared_design = _declared_design().model_copy(update={"declared_directions": None})

    with pytest.raises(ResearchRequestValidationError, match="declared_directions"):
        advance_research_request(
            repository,
            request_id=created.request_id,
            design=undeclared_design,
            idempotency_key="undeclared-direction-advance",
            now_utc="2026-08-14T00:00:01Z",
        )

    assert repository.checkpoints(created.request_id) == (
        ResearchRequestStage.REQUEST_VALIDATED,
    )
    assert repository.find_action("undeclared-direction-advance") is None
    assert repository.get(created.request_id).stage is ResearchRequestStage.REQUEST_VALIDATED

    advanced = advance_research_request(
        repository,
        request_id=created.request_id,
        design=_declared_design(),
        idempotency_key="undeclared-direction-advance",
        now_utc="2026-08-14T00:00:02Z",
    )
    replayed = advance_research_request(
        repository,
        request_id=created.request_id,
        design=_declared_design(),
        idempotency_key="undeclared-direction-advance",
        now_utc="2026-08-14T00:00:03Z",
    )

    assert advanced.stage is ResearchRequestStage.READY_FOR_AUTHORING
    assert replayed.request_id == advanced.request_id
    assert repository.checkpoints(created.request_id) == (
        ResearchRequestStage.REQUEST_VALIDATED,
        ResearchRequestStage.READY_FOR_AUTHORING,
    )
    assert conn.execute(
        "SELECT COUNT(*) FROM research_request_actions WHERE action='ADVANCE'"
    ).fetchone()[0] == 1


def test_a_different_admission_refusal_is_mapped_by_the_same_flow_seam() -> None:
    """TRIANGULATE: the mapping is the `FlowError` seam, not a direction case.

    A second, unrelated admission rule (B5's contradictory structured
    expectation) must refuse identically -- typed, before any write -- or a
    direction-only patch would leave every OTHER flow refusal escaping this
    boundary as an untyped exception again.
    """
    conn = db.connect(":memory:")
    campaign = _campaign(conn)
    repository = ResearchRequestRepository(conn)
    example = _declared_design().acceptance_examples[0]
    contradictory = _declared_design().model_copy(
        update={
            "acceptance_examples": (
                example.model_copy(
                    update={"expected_long_signal": True, "expected_short_signal": True}
                ),
            )
        }
    )

    with pytest.raises(ResearchRequestValidationError, match="expected_long_signal"):
        submit_research_request(
            repository,
            campaign_id=campaign.id,
            instruction="Closed-bar trend strategy",
            mode=ResearchExecutionMode.STAGED,
            **{**_submission(), "design": contradictory},
            idempotency_key="contradictory-expectation",
            now_utc="2026-08-14T00:00:00Z",
        )

    assert conn.execute("SELECT COUNT(*) FROM research_requests").fetchone()[0] == 0
    assert conn.execute("SELECT COUNT(*) FROM research_request_actions").fetchone()[0] == 0


def test_material_ambiguity_pauses_without_authoring() -> None:
    conn = db.connect(":memory:")
    campaign = _campaign(conn)

    record = submit_research_request(
        ResearchRequestRepository(conn),
        campaign_id=campaign.id,
        instruction="Trade a trend somehow",
        mode=ResearchExecutionMode.AUTOMATIC,
        **{
            **_submission(ambiguities=("exit rule is missing",)),
            "design": None,
        },
        idempotency_key="request-ambiguity-1",
        now_utc="2026-08-14T00:00:00Z",
    )

    assert record.stage is ResearchRequestStage.CLARIFICATION_REQUIRED
    assert record.ambiguities == ("exit rule is missing",)
    assert record.design_id is None
    assert conn.execute("SELECT COUNT(*) FROM strategy_designs").fetchone()[0] == 0


def test_unambiguous_submission_without_design_is_refused_before_persistence() -> None:
    conn = db.connect(":memory:")
    campaign = _campaign(conn)

    with pytest.raises(ResearchRequestValidationError, match="design is required"):
        submit_research_request(
            ResearchRequestRepository(conn),
            campaign_id=campaign.id,
            instruction="Closed-bar trend strategy",
            mode=ResearchExecutionMode.AUTOMATIC,
            **{**_submission(), "design": None},
            idempotency_key="missing-design",
            now_utc="2026-08-14T00:00:00Z",
        )

    assert conn.execute("SELECT COUNT(*) FROM research_requests").fetchone()[0] == 0
    assert conn.execute("SELECT COUNT(*) FROM research_request_actions").fetchone()[0] == 0


def test_provider_metadata_does_not_change_canonical_request_behavior() -> None:
    conn = db.connect(":memory:")
    campaign = _campaign(conn)
    repository = ResearchRequestRepository(conn)
    first = submit_research_request(
        repository,
        campaign_id=campaign.id,
        instruction="Closed-bar trend strategy",
        mode=ResearchExecutionMode.STAGED,
        **_submission(),
        idempotency_key="provider-a",
        now_utc="2026-08-14T00:00:00Z",
    )
    second = submit_research_request(
        repository,
        campaign_id=campaign.id,
        instruction="Closed-bar trend strategy",
        mode=ResearchExecutionMode.STAGED,
        **{
            **_submission(),
            "provider_metadata": {"provider": "another-terminal"},
        },
        idempotency_key="provider-b",
        now_utc="2026-08-14T00:00:01Z",
    )

    assert first.normalized_request == second.normalized_request
    assert first.instruction_sha256 == second.instruction_sha256
    assert first.provider_metadata != second.provider_metadata


def test_duplicate_admission_is_idempotent_and_key_subject_conflict_is_refused() -> None:
    conn = db.connect(":memory:")
    campaign = _campaign(conn)
    repository = ResearchRequestRepository(conn)
    kwargs = dict(
        campaign_id=campaign.id,
        instruction="Closed-bar trend strategy",
        mode=ResearchExecutionMode.STAGED,
        **_submission(),
        idempotency_key="stable-key",
        now_utc="2026-08-14T00:00:00Z",
    )
    first = submit_research_request(repository, **kwargs)
    duplicate = submit_research_request(repository, **kwargs)

    assert duplicate.request_id == first.request_id
    assert conn.execute("SELECT COUNT(*) FROM research_requests").fetchone()[0] == 1
    with pytest.raises(ResearchRequestConflictError, match="different intent"):
        submit_research_request(
            repository,
            **{**kwargs, "instruction": "A different strategy"},
        )


def test_staged_resume_commits_only_next_checkpoint_and_never_reinterprets() -> None:
    conn = db.connect(":memory:")
    campaign = _campaign(conn)
    repository = ResearchRequestRepository(conn)
    created = submit_research_request(
        repository,
        campaign_id=campaign.id,
        instruction="Closed-bar trend strategy",
        mode=ResearchExecutionMode.STAGED,
        **_submission(),
        idempotency_key="create-staged",
        now_utc="2026-08-14T00:00:00Z",
    )

    advanced = advance_research_request(
        repository,
        request_id=created.request_id,
        idempotency_key="advance-staged",
        now_utc="2026-08-14T00:00:01Z",
    )
    duplicate = advance_research_request(
        repository,
        request_id=created.request_id,
        idempotency_key="advance-staged",
        now_utc="2026-08-14T00:00:02Z",
    )

    assert created.stage is ResearchRequestStage.REQUEST_VALIDATED
    assert advanced.stage is ResearchRequestStage.READY_FOR_AUTHORING
    assert duplicate.stage is ResearchRequestStage.READY_FOR_AUTHORING
    assert repository.checkpoints(created.request_id) == (
        ResearchRequestStage.REQUEST_VALIDATED,
        ResearchRequestStage.READY_FOR_AUTHORING,
    )
    with pytest.raises(ResearchRequestConflictError, match="cannot advance"):
        advance_research_request(
            repository,
            request_id=created.request_id,
            idempotency_key="invalid-next",
            now_utc="2026-08-14T00:00:03Z",
        )


def test_audit_readonly_target_is_refused_before_persistence() -> None:
    conn = db.connect(":memory:")
    campaign = _campaign(conn)
    with pytest.raises(ResearchTargetRejectedError, match="research"):
        submit_research_request(
            ResearchRequestRepository(conn),
            campaign_id=campaign.id,
            instruction="Closed-bar trend strategy",
            mode=ResearchExecutionMode.AUTOMATIC,
            **_submission(),
            idempotency_key="audit-target",
            now_utc="2026-08-14T00:00:00Z",
            target_mode="audit_readonly",
        )
    assert conn.execute("SELECT COUNT(*) FROM research_requests").fetchone()[0] == 0


def test_instruction_hash_uses_exact_original_bytes() -> None:
    conn = db.connect(":memory:")
    campaign = _campaign(conn)
    repository = ResearchRequestRepository(conn)
    first = submit_research_request(
        repository,
        campaign_id=campaign.id,
        instruction="Trend strategy",
        mode=ResearchExecutionMode.STAGED,
        **_submission(),
        idempotency_key="exact-a",
        now_utc="2026-08-14T00:00:00Z",
    )
    second = submit_research_request(
        repository,
        campaign_id=campaign.id,
        instruction="Trend strategy ",
        mode=ResearchExecutionMode.STAGED,
        **_submission(),
        idempotency_key="exact-b",
        now_utc="2026-08-14T00:00:00Z",
    )
    assert first.original_instruction == "Trend strategy"
    assert second.original_instruction == "Trend strategy "
    assert first.instruction_sha256 != second.instruction_sha256
    assert json.loads(first.normalized_request_json)["symbol"] == "EURUSD"
