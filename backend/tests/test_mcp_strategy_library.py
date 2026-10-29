"""Acceptance coverage for the library publication MCP adapter (feature
`reusable-strategy-library`, work unit T2).

What this file pins:

- the tool accepts trusted native identities and user-confirmed publication
  metadata -- and refuses every other key by name, so a filesystem path, source
  text, source bytes, a caller-chosen version id OR A CALLER-DECLARED CHECK
  RESULT can never be smuggled through an ignored argument;
- a published version reads `status: "ok"` / `ok: true` while a missing-metadata
  call reads `status: "registration_pending"` / `ok: false`, because nothing was
  registered;
- the campaign binding and the design's own stored campaign are enforced before
  the service resolves or writes anything;
- no caller-supplied verdict can qualify a version: the `observations` object a
  previous revision accepted is refused by name, and a version becomes qualified
  only from a DURABLE NATIVE source -- the mint's semantic attestation, and the
  subject-bound smoke receipt the RUN itself wrote. A lifecycle transition is
  NOT such a source: it carries no source or binary digest and the PUBLIC state
  machine reaches it with no report, so it is reported as historical context and
  never as a PASS;
- a service failure becomes the module's structured error envelope, and a
  missing required argument is reported as missing rather than masked by another
  refusal;
- the tool is REGISTERED on the research server toolset under the existing
  `AUTHOR_STRATEGY` grant, reachable through `RtbMcpServer.dispatch()`, absent
  for `audit_readonly`, and bound to the campaign the OPEN session currently
  holds after a rebind;
- every publication payload reports the exact subject digests the native
  observations belong to, so the evidence context is checkable rather than
  asserted.

Every fixture is a temporary database and a temporary workspace.
"""

from __future__ import annotations

import json
import sqlite3
from dataclasses import replace
from pathlib import Path

import pytest

from rtb.flow.deps import SmokeReport
from rtb.flow.generation import DEFAULT_KERNEL_ROOT
from rtb.flow.verification import VerificationDeps
from rtb.mcp.campaign_binding import BoundCampaign
from rtb.mcp.research_workflow import ResearchWorkflowContext
from rtb.mcp.server import RtbMcpServer, ToolNotFoundError
from rtb.mcp.session import (
    LiveResearchSessionRef,
    ResearchBindingValues,
    ResearchSessionInfrastructure,
    build_live_research_session,
)
from rtb.mcp.strategy_library import (
    StrategyLibraryContext,
    build_strategy_library_tool_definitions,
)
from rtb.mt5client.connection import MT5Connection
from rtb.mt5client.types import TerminalConnectionConfig
from rtb.registry.models import Mode, TerminalConfig
from rtb.storage import db
from rtb.storage.campaigns import Campaign, CampaignRepository, CandidateRepository
from rtb.storage.repositories import StrategyRepository
from rtb.strategy_library import PublicationMetadata
from rtb.strategy_library.materialization import SAME_LOGIC_SOURCE_LABEL
from rtb.strategy_library.preview import StrategyLibraryPreviewService
from tests.test_strategy_library_materialization import (
    _AUTHORED_SOURCE,
    _MATERIALIZED_RELPATH,
    _MATERIALIZED_SOURCE,
    _MATERIALIZED_SOURCE_SHA256,
    _NEW_MARKET,
    _OTHER_DESIGN_ID,
    _TARGET_DESIGN_ID,
    _TARGET_STRATEGY_ID,
    _after_preview,
    _alter_preview,
    _blob_path,
    _materialization_env,
    _materialize_arguments,
    _other_campaign_row,
    _register_target,
    _source_path,
    _write_authored_source,
)
from tests.test_strategy_library_preview import (
    _CAMPAIGN_ID as _PREVIEW_CAMPAIGN_ID,
)
from tests.test_strategy_library_preview import (
    _DESIGN_ID as _PREVIEW_DESIGN_ID,
)
from tests.test_strategy_library_preview import (
    _PROFILE_WINDOWS as _PREVIEW_PROFILE_WINDOWS,
)
from tests.test_strategy_library_preview import (
    _build_env,
)
from tests.test_strategy_library_preview import (
    _Env as _PreviewEnv,
)
from tests.test_strategy_library_publication import (
    _GOOD_SOURCE,
    _METADATA,
    _NOW,
    VerificationWorkspace,
    _campaign,
    _default_compile_fn,
    _default_diagnostic_fn,
    _deps,
    _design,
    _drive_native_smoke,
    _install_generation_authority,
    _native_mint,
    _published,
    _service,
    _usage_fn,
    freeze_and_mint,
)
from tests.test_strategy_library_publication import (
    _workspace_root as _publication_workspace_root,
)

_LATER = "2026-09-24T06:00:00Z"
_CLOCK = "2026-09-25T00:00:00Z"
_CANDIDATE = "20260923-lib-pub-001"
_OTHER_CANDIDATE = "20260923-lib-pub-002"
_RETAINED_EMA_SOURCE = "// RTB_DEPENDENCY EMA PERIOD_H1 g_ma_handle 0 1 20\n" + _GOOD_SOURCE
_MATERIALIZED_CANDIDATE = "20260925-lib-materialized-001"

_CANDIDATE_ARGUMENTS = {
    "design_id": "design-lib-pub-01",
    "campaign_id": "camp_lib_pub",
    "candidate_id": _CANDIDATE,
}


def _execute(
    conn: sqlite3.Connection,
    tmp_path: Path,
    arguments: dict[str, object],
    *,
    bound_campaign_id: str = "camp_lib_pub",
    tool: str = "register_strategy_version",
):
    """Drive the adapter exactly as the MCP dispatch loop would.

    `bound_campaign_id` is the launcher's `--campaign-id`, resolved to the same
    two immutable identity values `rtb.mcp.__main__` carries down. The tool is
    selected BY NAME from the definitions the factory built, so a new library
    tool can never silently change what this helper drives.
    """
    service = _service(conn, tmp_path)
    row = conn.execute(
        "SELECT id FROM campaigns WHERE campaign_id = ?", (bound_campaign_id,)
    ).fetchone()
    context = StrategyLibraryContext(
        conn=conn,
        service=service,
        now_fn=lambda: _CLOCK,
        campaign=BoundCampaign(row_id=row[0], public_id=bound_campaign_id),
    )
    definitions = {
        definition.tool.name: definition
        for definition in build_strategy_library_tool_definitions(context)
    }
    assert tool in definitions, sorted(definitions)
    (text,) = definitions[tool].handler(None, arguments)
    return json.loads(text.text)


def _subject(conn: sqlite3.Connection, tmp_path: Path) -> tuple[str, str]:
    """The exact instrumented-source and binary digests of this chain."""
    provenance = _service(conn, tmp_path).resolve_provenance(
        design_id="design-lib-pub-01",
        campaign_id="camp_lib_pub",
        candidate_id=_CANDIDATE,
    )
    return provenance.instrumented_source_sha256, provenance.ex5_sha256


def _terminal_config(mode: Mode, terminal_id: str) -> TerminalConfig:
    return TerminalConfig(
        id=terminal_id, path="C:/MT5/x/terminal64.exe", mode=mode, installed=False
    )


def _connected(fake_mt5) -> MT5Connection:
    connection = MT5Connection(
        api=fake_mt5, cfg=TerminalConnectionConfig(path=None, installed=True)
    )
    connection.connect()
    return connection


def _metadata_arguments() -> dict[str, object]:
    """The tool arguments `_METADATA` implies, in the tool's own spelling.

    Reproducing the pinned metadata EXACTLY is what a completion call must do:
    a different complete metadata is refused rather than applied, because the
    version it would redefine is immutable.
    """
    return {
        "name": _METADATA.name,
        "strategy_description": _METADATA.strategy_description,
        "version_description": _METADATA.version_description,
        "supported_inputs": [
            {
                "name": item.name,
                "kind": item.kind,
                "required": item.required,
                "minimum": item.minimum,
                "maximum": item.maximum,
            }
            for item in (_METADATA.supported_inputs or ())
        ],
    }


def _library_context(
    conn: sqlite3.Connection, tmp_path: Path, *, campaign_id: str = "camp_lib_pub"
) -> StrategyLibraryContext:
    """The library authority a launcher resolves for ONE bound campaign."""
    row = conn.execute(
        "SELECT id FROM campaigns WHERE campaign_id = ?", (campaign_id,)
    ).fetchone()
    assert row is not None
    return StrategyLibraryContext(
        conn=conn,
        service=_service(conn, tmp_path),
        now_fn=lambda: _CLOCK,
        campaign=BoundCampaign(row_id=row[0], public_id=campaign_id),
    )


def _authoring_context(conn: sqlite3.Connection, tmp_path: Path):
    from rtb.flow.authoring import AuthoringWorkspace
    from rtb.mcp.authoring import AuthoringContext

    return AuthoringContext(
        workspace=AuthoringWorkspace(
            conn=conn,
            workspace_root=tmp_path / "generation",
            kernel_root=DEFAULT_KERNEL_ROOT,
        ),
        now_fn=lambda: _CLOCK,
        campaign=BoundCampaign(row_id=1, public_id="camp_lib_pub"),
    )


def _verification_context(
    conn: sqlite3.Connection,
    tmp_path: Path,
    *,
    publication_sink=None,
    deps=None,
    usage_fn=None,
):
    from rtb.flow.verification import VerificationDeps, VerificationWorkspace
    from rtb.mcp.verification import VerificationContext

    return VerificationContext(
        workspace=VerificationWorkspace(
            conn=conn,
            workspace_root=tmp_path / "generation",
            kernel_root=DEFAULT_KERNEL_ROOT,
        ),
        deps=(
            VerificationDeps(
                compile_fn=lambda mq5_path: mq5_path.with_suffix(".ex5"),
                smoke_fn=lambda ex5_path, inputs: None,
                diagnostic_backtest_fn=lambda ex5_path, inputs: "",
            )
            if deps is None
            else deps
        ),
        now_fn=lambda: _CLOCK,
        usage_fn=(lambda campaign, design, inputs: None) if usage_fn is None else usage_fn,
        campaign=BoundCampaign(row_id=1, public_id="camp_lib_pub"),
    )


def _server(
    conn: sqlite3.Connection,
    tmp_path: Path,
    fake_mt5,
    *,
    mode: Mode = Mode.RESEARCH,
    library_context: bool = True,
):
    """A real `RtbMcpServer` whose library authority is injected or withheld."""
    cfg = _terminal_config(mode, "research_library_01")
    authoring = _authoring_context(conn, tmp_path)
    verification = _verification_context(conn, tmp_path)
    if library_context:
        return RtbMcpServer(
            cfg,
            _connected(fake_mt5),
            authoring_context=authoring,
            verification_context=verification,
            strategy_library_context=_library_context(conn, tmp_path),
        )
    # A LIVE bundle that carries no library context: the tool still exists (the
    # composition root owns the library) and refuses with its own error name.
    _infrastructure, bundle = _session_bundle(
        conn, tmp_path, CampaignRepository(conn).get("camp_lib_pub")
    )
    live = LiveResearchSessionRef(replace(bundle, strategy_library_context=None))
    return RtbMcpServer(
        cfg,
        _connected(fake_mt5),
        authoring_context=authoring,
        verification_context=verification,
        live_session=live,
    )


def _dispatch(server, arguments: dict[str, object], *, tool: str = "register_strategy_version"):
    """Dispatch one tool through the server and decode its single text payload."""
    (text,) = server.dispatch(tool, arguments)
    return json.loads(text.text)


def _spec_campaign(conn: sqlite3.Connection, *, campaign_id: str) -> Campaign:
    """A campaign that declares symbol/timeframe, as `bind_campaign` requires."""
    return CampaignRepository(conn).create(
        campaign_id=campaign_id,
        spec_json=json.dumps({"symbol": "EURUSD", "timeframe": "M15"}),
        limits={
            "max_candidates": 1000,
            "max_generations": 1000,
            "max_optimization_passes": 1000,
            "max_campaign_runtime_seconds": 1_000_000,
            "max_parameter_count": 1000,
            "max_strategy_complexity_score": 1000.0,
        },
        train_start_utc="2020-01-01T00:00:00Z",
        train_end_utc="2021-01-01T00:00:00Z",
        validation_start_utc="2021-01-01T00:00:00Z",
        validation_end_utc="2021-06-01T00:00:00Z",
        oos_start_utc="2021-06-01T00:00:00Z",
        oos_end_utc="2022-01-01T00:00:00Z",
        created_at_utc="2020-01-01T00:00:00Z",
    )


def _session_bundle(conn: sqlite3.Connection, tmp_path: Path, campaign: Campaign):
    """One real session bundle: application-owned roots, injected quiet seams."""
    infrastructure = ResearchSessionInfrastructure(
        conn=conn,
        approved=object(),  # type: ignore[arg-type]
        binding_path=tmp_path / "active-research.json",
        workspace_root=tmp_path / "generation",
        kernel_root=DEFAULT_KERNEL_ROOT,
        report_base_url="",
        reports_enabled=False,
        now_fn=lambda: _CLOCK,
        library_artifact_root=tmp_path / "library-artifacts",
        compile_factory=lambda *_a, **_k: (lambda *_a2, **_k2: None),
        smoke_factory=lambda *_a, **_k: (lambda *_a2, **_k2: None),
        diagnostic_factory=lambda *_a, **_k: (lambda *_a2, **_k2: None),
    )
    bundle = build_live_research_session(
        infrastructure,
        campaign,
        min_trades=5,
        staging_root="C:/staging",
        startup_values=ResearchBindingValues(
            campaign_id=campaign.campaign_id,
            symbol="EURUSD",
            period="M15",
            from_date="2020-01-01",
            to_date="2021-01-01",
            min_trades=5,
            staging_root="C:/staging",
        ),
    )
    return infrastructure, bundle


def _bound_server(conn: sqlite3.Connection, tmp_path: Path, fake_mt5, *, campaign: Campaign):
    """A real open session bound to `campaign`, plus its live-session ref."""
    infrastructure, bundle = _session_bundle(conn, tmp_path, campaign)
    live = LiveResearchSessionRef(bundle)
    workflow = ResearchWorkflowContext(
        conn=conn,
        now_fn=lambda: _CLOCK,
        live_session=live,
        session_infrastructure=infrastructure,
        binding_path=infrastructure.binding_path,
    )
    server = RtbMcpServer(
        _terminal_config(Mode.RESEARCH, "research_library_03"),
        _connected(fake_mt5),
        authoring_context=bundle.authoring_context,
        verification_context=bundle.verification_context,
        strategy_library_context=bundle.strategy_library_context,
        research_workflow_context=workflow,
        live_session=live,
    )
    return server, live


@pytest.fixture
def conn() -> sqlite3.Connection:
    return db.connect(":memory:")


class TestAdapterInputContract:
    def test_the_schema_declares_only_trusted_identities_and_metadata(self) -> None:
        definitions = build_strategy_library_tool_definitions(
            StrategyLibraryContext(
                conn=sqlite3.connect(":memory:"),
                service=None,
                now_fn=lambda: _CLOCK,
                campaign=BoundCampaign(row_id=1, public_id="camp"),
            )
        )
        tool = definitions[0].tool
        assert tool.name == "register_strategy_version"
        assert set(tool.inputSchema["properties"]) == {
            "design_id",
            "campaign_id",
            "candidate_id",
            "name",
            "strategy_description",
            "version_description",
            "supported_inputs",
        }
        assert set(tool.inputSchema["required"]) == {"design_id", "campaign_id", "candidate_id"}
        # No source, no path, no bytes, no observations -- and the description
        # says so rather than leaving it to the reader's assumptions.
        assert "never from caller-supplied paths or source" in tool.description
        assert "NO CHECK RESULT IS ACCEPTED" in tool.description

    @pytest.mark.parametrize(
        "smuggled",
        (
            "source",
            "path",
            "content",
            "authored_source",
            "instrumented_source",
            "mq5_path",
            "version_id",
            "workspace_root",
            # The exact shape the previous revision accepted, plus the digests
            # it required alongside a verdict.
            "observations",
            "subject_source_sha256",
            "subject_ex5_sha256",
        ),
    )
    def test_a_path_or_source_argument_is_refused_by_name(
        self, conn: sqlite3.Connection, tmp_path: Path, smuggled: str
    ) -> None:
        _service_instance, published = _published(conn, tmp_path, candidate_id=_CANDIDATE)
        payload = _execute(
            conn,
            tmp_path,
            {
                "design_id": "design-lib-pub-01",
                "campaign_id": "camp_lib_pub",
                "candidate_id": _CANDIDATE,
                **{smuggled: "anything"},
            },
        )

        assert payload["status"] == "error"
        assert payload["error"] == "UnexpectedArgumentError"
        assert smuggled in payload["message"]
        assert payload["ok"] is False
        # Nothing was published a second time, and the retained source is still
        # the native authored one.
        assert conn.execute("SELECT count(*) FROM strategy_library_versions").fetchone() == (1,)
        assert _service(conn, tmp_path).library.recover_version_source(published.version_id) == (
            _service(conn, tmp_path)
            .resolve_provenance(
                design_id="design-lib-pub-01",
                campaign_id="camp_lib_pub",
                candidate_id=_CANDIDATE,
            )
            .authored_source_bytes
        )

    def test_a_missing_required_argument_outranks_a_smuggled_one(
        self, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        _published(conn, tmp_path, candidate_id=_CANDIDATE)
        payload = _execute(conn, tmp_path, {"source": "anything"})

        assert payload["error"] == "MissingArgumentError"
        assert "design_id" in payload["message"]
        assert payload["ok"] is False


class TestAdapterOutcomes:
    def test_a_published_version_reads_ok_with_its_honest_qualification(
        self, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        """A completion call over the tool surface cannot declare a verdict.

        The tool call itself carries metadata and identities, and the payload
        reports the resulting qualification honestly. Only a LIFECYCLE smoke run
        happened before it -- no native receipt, which is what the producer wired
        into `run_smoke` writes -- so it STILL qualifies nothing: the lifecycle row
        carries no source or binary digest, and smoke reads `unavailable` while
        the version stays retained and non-eligible.
        """
        _service_instance, published = _published(conn, tmp_path, candidate_id=_CANDIDATE)
        _drive_native_smoke(conn, tmp_path, candidate_id=_CANDIDATE)

        payload = _execute(
            conn,
            tmp_path,
            {
                "design_id": "design-lib-pub-01",
                "campaign_id": "camp_lib_pub",
                "candidate_id": _CANDIDATE,
                "name": _METADATA.name,
                "strategy_description": _METADATA.strategy_description,
                "version_description": _METADATA.version_description,
                "supported_inputs": [
                    {
                        "name": "FastPeriod",
                        "kind": "integer",
                        "required": True,
                        "minimum": 2,
                        "maximum": 50,
                    }
                ],
            },
        )

        assert payload["status"] == "ok"
        assert payload["ok"] is True
        assert payload["outcome"] == "published"
        assert payload["version_id"] == published.version_id
        assert payload["created"] is False
        assert payload["technical_qualification"]["qualified"] is False
        assert payload["technical_qualification"]["checks"]["smoke"]["state"] == (
            "unavailable"
        )
        assert payload["technical_qualification"]["checks"]["semantic"]["state"] == "passed"

    def test_missing_metadata_reads_registration_pending_and_never_guesses(
        self, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        _service_instance, published = _published(
            conn, tmp_path, candidate_id=_CANDIDATE, metadata=None
        )

        payload = _execute(
            conn,
            tmp_path,
            {
                "design_id": "design-lib-pub-01",
                "campaign_id": "camp_lib_pub",
                "candidate_id": _CANDIDATE,
            },
        )

        assert payload["status"] == "registration_pending"
        assert payload["ok"] is False
        assert payload["outcome"] == "registration_pending"
        assert payload["pending_id"] == published.pending_id
        assert payload["version_id"] is None
        assert payload["missing_metadata"] == [
            "name",
            "strategy_description",
            "version_description",
            "supported_inputs",
        ]
        assert conn.execute("SELECT count(*) FROM strategy_library_versions").fetchone() == (0,)
        assert conn.execute(
            "SELECT count(*) FROM strategy_library_registration_pending"
        ).fetchone() == (1,)

    def test_a_caller_declared_verdict_is_refused_by_name(
        self, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        """The exact forgery the previous revision permitted, now unrepresentable.

        An `observations` object used to be the completion path: a caller
        declared `smoke: passed` with the public subject digests and the version
        became qualified. The key is now refused like any other unexpected
        argument, and the version stays exactly as the native evidence left it.
        """
        _service_instance, published = _published(conn, tmp_path, candidate_id=_CANDIDATE)

        payload = _execute(
            conn,
            tmp_path,
            {
                "design_id": "design-lib-pub-01",
                "campaign_id": "camp_lib_pub",
                "candidate_id": _CANDIDATE,
                "observations": {
                    "smoke": {
                        "state": "passed",
                        "observed_at_utc": _CLOCK,
                        "source_sha256": _subject(conn, tmp_path)[0],
                        "ex5_sha256": _subject(conn, tmp_path)[1],
                    }
                },
            },
        )

        assert payload["status"] == "error"
        assert payload["error"] == "UnexpectedArgumentError"
        assert "observations" in payload["message"]
        assert payload["ok"] is False
        # Nothing was written by the refused call: the smoke check is still
        # whatever the native sources said, which is `missing` with no
        # transition on this candidate.
        qualification = _service(conn, tmp_path).qualification_for_version(
            published.version_id
        )
        assert qualification.state_of("smoke") == "missing"
        assert qualification.qualified is False
        assert conn.execute(
            "SELECT count(*) FROM strategy_library_technical_evidence"
        ).fetchone() == (len(qualification.checks),)

    def test_the_native_attestation_is_replayed_rather_than_restated(
        self, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        """A pending item keeps the mint's verdict, and the tool reports it.

        Nothing in the request carries a verdict -- only metadata -- and the
        semantic check is qualified because the DURABLE attestation the native
        mint wrote is replayed. This is the finding-2 path end to end: no
        re-mint, no caller claim, and the observation is not lost.
        """
        _service_instance, pending = _published(
            conn, tmp_path, candidate_id=_CANDIDATE, metadata=None
        )
        assert pending.attested_evidence == ("semantic",)

        payload = _execute(
            conn,
            tmp_path,
            {
                "design_id": "design-lib-pub-01",
                "campaign_id": "camp_lib_pub",
                "candidate_id": _CANDIDATE,
                "name": _METADATA.name,
                "strategy_description": _METADATA.strategy_description,
                "version_description": _METADATA.version_description,
                "supported_inputs": [
                    {
                        "name": "FastPeriod",
                        "kind": "integer",
                        "required": True,
                        "minimum": 2,
                        "maximum": 50,
                    }
                ],
            },
        )

        assert payload["status"] == "ok"
        assert payload["attested_evidence"] == ["semantic"]
        assert payload["technical_qualification"]["checks"]["semantic"]["state"] == "passed"
        assert payload["technical_qualification"]["checks"]["semantic"]["observed_at_utc"] == _NOW
        assert payload["technical_qualification"]["checks"]["smoke"]["state"] == "missing"
        assert payload["technical_qualification"]["qualified"] is False

    def test_a_completion_call_needs_no_metadata_and_never_repends(
        self, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        """An already-published authorship LINKS; it never becomes pending.

        The human metadata was confirmed at first publication, so requiring it
        again would only add a way to get it wrong.
        """
        _service_instance, published = _published(conn, tmp_path, candidate_id=_CANDIDATE)
        payload = _execute(
            conn,
            tmp_path,
            {
                "design_id": "design-lib-pub-01",
                "campaign_id": "camp_lib_pub",
                "candidate_id": _CANDIDATE,
            },
        )

        assert payload["status"] == "ok"
        assert payload["created"] is False
        assert payload["version_id"] == published.version_id
        assert payload["missing_metadata"] == []
        assert conn.execute(
            "SELECT count(*) FROM strategy_library_registration_pending"
        ).fetchone() == (0,)

    def test_a_contract_the_frozen_design_contradicts_is_refused_through_the_adapter(
        self, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        """The supported-input contract is checked HERE, not only in the service."""
        _published(conn, tmp_path, candidate_id=_CANDIDATE, metadata=None)
        payload = _execute(
            conn,
            tmp_path,
            {
                "design_id": "design-lib-pub-01",
                "campaign_id": "camp_lib_pub",
                "candidate_id": _CANDIDATE,
                "name": "x",
                "strategy_description": "y",
                "version_description": "z",
                "supported_inputs": [{"name": "FastPeriod", "kind": "float"}],
            },
        )

        assert payload["status"] == "error"
        assert payload["error"] == "PublicationContractError"
        assert "declared kind 'float'" in payload["message"]
        assert conn.execute("SELECT count(*) FROM strategy_library_versions").fetchone() == (0,)


class TestAdapterBinding:
    def test_the_campaign_argument_must_be_the_bound_campaign(
        self, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        _published(conn, tmp_path, candidate_id=_CANDIDATE)
        _campaign(conn, campaign_id="camp_lib_pub_other")

        payload = _execute(
            conn,
            tmp_path,
            {
                "design_id": "design-lib-pub-01",
                "campaign_id": "camp_lib_pub_other",
                "candidate_id": _CANDIDATE,
            },
        )

        assert payload["status"] == "error"
        assert payload["error"] == "CampaignBindingError"

    def test_a_design_registered_under_another_campaign_is_refused(
        self, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        other = _campaign(conn, campaign_id="camp_lib_pub_other")
        design = _design(strategy_id="lib-pub-other")
        _native_mint(
            conn,
            tmp_path,
            design=design,
            design_id="design-lib-pub-other",
            candidate_id=_OTHER_CANDIDATE,
            campaign=other,
        )
        _campaign(conn, campaign_id="camp_lib_pub")

        payload = _execute(
            conn,
            tmp_path,
            {
                "design_id": "design-lib-pub-other",
                "campaign_id": "camp_lib_pub",
                "candidate_id": _OTHER_CANDIDATE,
            },
        )

        assert payload["status"] == "error"
        assert payload["error"] == "CampaignBindingError"

    def test_a_service_failure_becomes_the_structured_error_envelope(
        self, conn: sqlite3.Connection, tmp_path: Path
    ) -> None:
        _campaign(conn, campaign_id="camp_lib_pub")
        payload = _execute(
            conn,
            tmp_path,
            {
                "design_id": "design-absent-01",
                "campaign_id": "camp_lib_pub",
                "candidate_id": "20260923-lib-absent-001",
            },
        )

        assert payload["status"] == "error"
        assert payload["error"] == "ProvenanceUnavailableError"
        assert payload["ok"] is False
        assert "not registered" in payload["message"]


class TestAdapterRegistrationOnTheServer:
    """The tool is reachable through the REAL server, or visibly absent.

    Registration is what makes publication possible at all: the post-mint sink
    can only record a pending item when the human metadata is unconfirmed, so
    the explicit adapter is the ONLY path from that item to an immutable version.
    """

    def test_the_registration_tool_is_reachable_through_real_server_dispatch(
        self, conn: sqlite3.Connection, tmp_path: Path, fake_mt5
    ) -> None:
        _service_instance, published = _published(conn, tmp_path, candidate_id=_CANDIDATE)
        _drive_native_smoke(conn, tmp_path, candidate_id=_CANDIDATE)
        server = _server(conn, tmp_path, fake_mt5)

        payload = _dispatch(
            server,
            {
                "design_id": "design-lib-pub-01",
                "campaign_id": "camp_lib_pub",
                "candidate_id": _CANDIDATE,
                **_metadata_arguments(),
            },
        )

        assert payload["status"] == "ok"
        assert payload["version_id"] == published.version_id
        assert payload["technical_qualification"]["qualified"] is False
        assert payload["technical_qualification"]["checks"]["smoke"]["state"] == (
            "unavailable"
        )
        assert "register_strategy_version" in server.tool_names

    def test_the_tool_is_absent_from_an_audit_readonly_server(
        self, conn: sqlite3.Connection, tmp_path: Path, fake_mt5
    ) -> None:
        """`audit_readonly` is not granted `AUTHOR_STRATEGY`, so the library
        write surface cannot be represented for it at all."""
        _campaign(conn, campaign_id="camp_lib_pub")
        server = _server(conn, tmp_path, fake_mt5, mode=Mode.AUDIT_READONLY)

        assert server.tool_names == {"read_account", "read_history", "read_market"}
        with pytest.raises(ToolNotFoundError):
            server.dispatch("register_strategy_version", {})

    def test_a_server_built_without_a_library_context_does_not_register_it(
        self, conn: sqlite3.Connection, tmp_path: Path, fake_mt5
    ) -> None:
        _campaign(conn, campaign_id="camp_lib_pub")
        cfg = _terminal_config(Mode.RESEARCH, "research_library_02")
        server = RtbMcpServer(
            cfg,
            _connected(fake_mt5),
            authoring_context=_authoring_context(conn, tmp_path),
            verification_context=_verification_context(conn, tmp_path),
        )

        assert "register_strategy_version" not in server.tool_names

    def test_a_live_session_without_a_library_context_refuses_instead_of_raising(
        self, conn: sqlite3.Connection, tmp_path: Path, fake_mt5
    ) -> None:
        """A bundle assembled without publication authority is a truthful
        state: the tool exists and refuses with its own error name."""
        _published(conn, tmp_path, candidate_id=_CANDIDATE)
        payload = _dispatch(
            _server(conn, tmp_path, fake_mt5, library_context=False),
            {
                "design_id": "design-lib-pub-01",
                "campaign_id": "camp_lib_pub",
                "candidate_id": _CANDIDATE,
            },
        )

        assert payload["status"] == "error"
        assert payload["error"] == "StrategyLibraryContextMissingError"
        assert payload["ok"] is False

    def test_the_binding_follows_the_campaign_the_session_now_holds(
        self, conn: sqlite3.Connection, tmp_path: Path, fake_mt5
    ) -> None:
        """Rebind once, in an OPEN session, and publication follows it.

        `bind_campaign` publishes a whole new session bundle; the registration
        tool reads that bundle per DISPATCH, so the campaign it records against
        is the current one -- never the one the process started with.
        """
        first = _spec_campaign(conn, campaign_id="camp_lib_rebind_a")
        second = _spec_campaign(conn, campaign_id="camp_lib_rebind_b")
        _native_mint(
            conn,
            tmp_path,
            design=_design(strategy_id="lib-rebind-a"),
            design_id="design-lib-rebind-a",
            candidate_id="20260923-lib-rebind-a-001",
            campaign=first,
        )
        _native_mint(
            conn,
            tmp_path,
            design=_design(strategy_id="lib-rebind-b"),
            design_id="design-lib-rebind-b",
            candidate_id="20260923-lib-rebind-b-001",
            campaign=second,
        )
        server, live = _bound_server(conn, tmp_path, fake_mt5, campaign=first)

        published_first = _dispatch(
            server,
            {
                "design_id": "design-lib-rebind-a",
                "campaign_id": first.campaign_id,
                "candidate_id": "20260923-lib-rebind-a-001",
                **_metadata_arguments(),
            },
        )
        assert published_first["status"] == "ok"

        switched = _dispatch(server, {"campaign_id": second.campaign_id}, tool="bind_campaign")
        assert switched["campaign_id"] == second.campaign_id
        assert live.current().strategy_library_context.campaign.public_id == second.campaign_id

        refused = _dispatch(
            server,
            {
                "design_id": "design-lib-rebind-a",
                "campaign_id": first.campaign_id,
                "candidate_id": "20260923-lib-rebind-a-001",
                **_metadata_arguments(),
            },
        )
        assert refused["status"] == "error"
        assert refused["error"] == "CampaignBindingError"

        published_second = _dispatch(
            server,
            {
                "design_id": "design-lib-rebind-b",
                "campaign_id": second.campaign_id,
                "candidate_id": "20260923-lib-rebind-b-001",
                **_metadata_arguments(),
            },
        )
        assert published_second["status"] == "ok"
        assert published_second["version_id"] != published_first["version_id"]

    def test_the_adapter_introduces_no_new_capability_member(self) -> None:
        """Publication rides the EXISTING `AUTHOR_STRATEGY` authority.

        Asserted as an absence rather than a copied set: a hand-written
        enumeration of `Capability` members is a claim that goes stale the
        moment another change adds one, so this checks the two things that
        actually matter -- the capability this adapter is bound to still exists
        under its original value, and this module neither reads nor extends the
        enum.
        """
        from rtb.permissions.capabilities import Capability

        module = (
            Path(__file__).resolve().parents[1]
            / "src"
            / "rtb"
            / "mcp"
            / "strategy_library.py"
        ).read_text(encoding="utf-8")
        assert Capability.AUTHOR_STRATEGY.value == "author_strategy"
        assert "from rtb.permissions" not in module
        assert "Capability." not in module.replace("`Capability.AUTHOR_STRATEGY`", "")


def test_the_server_registers_the_library_tool_under_the_existing_capability() -> None:
    """The wiring is CAPABILITY-bound, not a second registration path.

    `Capability.AUTHOR_STRATEGY` is the authority; the server reaches this
    adapter from within that branch of its own closed registration table, which
    is the only reason `audit_readonly` cannot obtain it.
    """
    source = (
        Path(__file__).resolve().parents[1] / "src" / "rtb" / "mcp" / "server.py"
    ).read_text(encoding="utf-8")
    assert "build_strategy_library_tool_definitions" in source
    assert "current_strategy_library_context" in source
    assert "strategy_library_context" in source


def test_every_publication_payload_names_the_evidence_subject(
    conn: sqlite3.Connection, tmp_path: Path
) -> None:
    """A completion call must be able to name the exact artifacts it observed.

    The subject digests are the difference between a reachable completion path
    and one that would have to guess -- and a guessed subject is recorded
    `stale`, never as a matching verdict. The authored and instrumented digests
    are DIFFERENT facts, which is why the generation authority is installed
    here: without it the workspace file IS the original.
    """
    design = _design(strategy_id="lib-pub-01")
    campaign = _campaign(conn)
    _native_mint(
        conn,
        tmp_path,
        design=design,
        design_id="design-lib-pub-01",
        candidate_id="cand-lib-pub-01",
        campaign=campaign,
    )
    _install_generation_authority(
        conn,
        tmp_path,
        design=design,
        design_id="design-lib-pub-01",
        candidate_id="cand-lib-pub-01",
    )
    service = _service(conn, tmp_path)
    provenance = service.resolve_provenance(
        design_id="design-lib-pub-01",
        campaign_id="camp_lib_pub",
        candidate_id="cand-lib-pub-01",
    )
    result = service.register_native_authorship(
        design_id="design-lib-pub-01",
        campaign_id="camp_lib_pub",
        candidate_id="cand-lib-pub-01",
        now_utc=_CLOCK,
        metadata=_METADATA,
    )
    payload = result.to_payload()

    assert payload["subject_source_sha256"] == provenance.instrumented_source_sha256
    assert payload["subject_ex5_sha256"] == provenance.ex5_sha256
    # The reusable ORIGINAL is a different fact and stays separate.
    assert payload["authored_source_sha256"] == provenance.authored_source_sha256
    assert payload["subject_source_sha256"] != payload["authored_source_sha256"]


def test_the_adapter_never_accepts_a_caller_supplied_original() -> None:
    """The retained original always comes from trust-authored material."""
    module = (
        Path(__file__).resolve().parents[1]
        / "src"
        / "rtb"
        / "mcp"
        / "strategy_library.py"
    ).read_text(encoding="utf-8")
    assert "source_bytes" not in module
    assert "write_project_file" not in module
    assert PublicationMetadata.__name__ in module


def test_the_adapter_cannot_express_a_check_result_at_all() -> None:
    """The module must have no vocabulary for a caller-declared verdict.

    Asserted as an ABSENCE of the types, not of the word: the docstring explains
    why `observations` was removed, and prose is where that belongs. What must be
    gone is the machinery -- the observation contract, its detail type and the
    check-kind enumeration it validated against.
    """
    module = (
        Path(__file__).resolve().parents[1]
        / "src"
        / "rtb"
        / "mcp"
        / "strategy_library.py"
    ).read_text(encoding="utf-8")
    assert "TechnicalEvidenceObservation" not in module
    assert "CheckDetail" not in module
    assert "LIBRARY_CHECK_KINDS" not in module



# --- read-only library projections (work unit T3) -------------------------
#
# These tests drive the THREE read tools through the real adapter and a REAL
# published state, built by the preview suite's own fixtures (campaign,
# registered design, `StrategyLibrary.publish_version()` and the append-only
# evidence repository). Nothing here is mocked, and nothing here writes.


class TestTheLibraryToolsAreRegisteredUnderTheResearchCapability:
    def test_the_library_surface_is_exactly_two_writers_and_three_readers(self) -> None:
        """Five tools, named exhaustively -- a new one must be added HERE too.

        `register_strategy_version` and `materialize_strategy_version` write;
        the other three only project, and the materialization is the only one of
        the five that changes anything on disk.
        """
        definitions = build_strategy_library_tool_definitions(
            StrategyLibraryContext(
                conn=sqlite3.connect(":memory:"),
                service=_service(sqlite3.connect(":memory:"), Path(".")),
                now_fn=lambda: _CLOCK,
                campaign=BoundCampaign(row_id=1, public_id="camp"),
            )
        )

        assert {definition.tool.name for definition in definitions} == {
            "register_strategy_version",
            "materialize_strategy_version",
            "list_strategy_versions",
            "get_strategy_version",
            "preview_strategy_reuse",
        }

    def test_the_read_tools_add_no_vocabulary_for_paths_sources_or_verdicts(self) -> None:
        """The adapter must not gain a way to express a caller-declared fact."""
        module = (
            Path(__file__).resolve().parents[1]
            / "src"
            / "rtb"
            / "mcp"
            / "strategy_library.py"
        ).read_text(encoding="utf-8")
        for forbidden in (
            "source_bytes",
            "TechnicalEvidenceObservation",
            "CheckDetail",
            "LIBRARY_CHECK_KINDS",
            "write_project_file",
        ):
            assert forbidden not in module, forbidden
        assert "Capability." not in module.replace("`Capability.AUTHOR_STRATEGY`", "")


class TestTheReadToolsOverARealPublishedLibrary:
    @pytest.fixture
    def library_env(self, tmp_path: Path) -> _PreviewEnv:
        return _build_env(tmp_path, checks={"compile": "passed", "static": "passed"})

    def test_listing_reports_the_version_and_its_incomplete_checks(
        self, library_env: _PreviewEnv, tmp_path: Path
    ) -> None:
        payload = _execute(
            library_env.conn,
            tmp_path,
            {},
            bound_campaign_id=_PREVIEW_CAMPAIGN_ID,
            tool="list_strategy_versions",
        )

        assert payload["status"] == "ok"
        assert payload["ok"] is True
        assert payload["strategy_count"] == 1
        (strategy,) = payload["strategies"]
        (version,) = strategy["versions"]
        assert version["version_id"] == library_env.version_id
        assert version["qualified"] is False
        assert version["checks"]["smoke"] == "missing"

    def test_listing_can_be_narrowed_to_one_strategy(
        self, library_env: _PreviewEnv, tmp_path: Path
    ) -> None:
        narrowed = _execute(
            library_env.conn,
            tmp_path,
            {"library_strategy_id": f"strategy-{_PREVIEW_DESIGN_ID}"},
            bound_campaign_id=_PREVIEW_CAMPAIGN_ID,
            tool="list_strategy_versions",
        )
        empty = _execute(
            library_env.conn,
            tmp_path,
            {"library_strategy_id": "strategy-other"},
            bound_campaign_id=_PREVIEW_CAMPAIGN_ID,
            tool="list_strategy_versions",
        )

        assert narrowed["strategy_count"] == 1
        assert empty["strategy_count"] == 0
        assert empty["strategies"] == []

    def test_get_describes_one_version_with_its_evidence(
        self, library_env: _PreviewEnv, tmp_path: Path
    ) -> None:
        payload = _execute(
            library_env.conn,
            tmp_path,
            {"version_id": library_env.version_id},
            bound_campaign_id=_PREVIEW_CAMPAIGN_ID,
            tool="get_strategy_version",
        )

        assert payload["status"] == "ok"
        assert payload["ok"] is True
        version = payload["version"]["version"]
        assert version["version_id"] == library_env.version_id
        assert version["subject_timeframe"] == "H1"
        assert payload["version"]["evidence"]
        assert {item["state"] for item in payload["version"]["evidence"]} >= {
            "passed",
            "missing",
        }

    def test_an_unknown_version_is_not_found_rather_than_an_error(
        self, library_env: _PreviewEnv, tmp_path: Path
    ) -> None:
        payload = _execute(
            library_env.conn,
            tmp_path,
            {"version_id": "v-does-not-exist"},
            bound_campaign_id=_PREVIEW_CAMPAIGN_ID,
            tool="get_strategy_version",
        )

        assert payload["status"] == "not_found"
        assert payload["ok"] is False
        assert "not registered" in payload["message"]

    def test_a_missing_version_id_is_answered_rather_than_raised(
        self, library_env: _PreviewEnv, tmp_path: Path
    ) -> None:
        payload = _execute(
            library_env.conn,
            tmp_path,
            {},
            bound_campaign_id=_PREVIEW_CAMPAIGN_ID,
            tool="get_strategy_version",
        )

        assert payload["status"] == "not_found"
        assert "version_id" in payload["message"]

    def test_the_preview_reports_the_verdict_and_the_qualification(
        self, library_env: _PreviewEnv, tmp_path: Path
    ) -> None:
        detail = _execute(
            library_env.conn,
            tmp_path,
            {"version_id": library_env.version_id},
            bound_campaign_id=_PREVIEW_CAMPAIGN_ID,
            tool="get_strategy_version",
        )
        manifest = detail["version"]["version"]["manifest_sha256"]

        payload = _execute(
            library_env.conn,
            tmp_path,
            {
                "version_id": library_env.version_id,
                "expected_manifest_sha256": manifest,
                "symbol": "EURUSD",
                "timeframe": "H1",
                "profile_id": library_env.profile_id,
                "requested_inputs": {"FastPeriod": 10},
                "evaluation_windows": [list(window) for window in _PREVIEW_PROFILE_WINDOWS],
            },
            bound_campaign_id=_PREVIEW_CAMPAIGN_ID,
            tool="preview_strategy_reuse",
        )

        # The tool RAN and reported a verdict: `ok` is true while the verdict
        # itself lives in `outcome`, never in the envelope's `status`.
        assert payload["status"] == "ok"
        assert payload["ok"] is True
        assert payload["outcome"] == "compatible"
        assert payload["executable"] is False
        assert payload["qualified"] is False
        assert (
            payload["preview"]["technical_qualification"]["checks"]["smoke"]["state"]
            == "missing"
        )

    def test_a_preview_without_a_selection_is_all_unknown_and_not_an_error(
        self, library_env: _PreviewEnv, tmp_path: Path
    ) -> None:
        payload = _execute(
            library_env.conn,
            tmp_path,
            {},
            bound_campaign_id=_PREVIEW_CAMPAIGN_ID,
            tool="preview_strategy_reuse",
        )

        assert payload["status"] == "ok"
        assert payload["outcome"] == "unknown"
        assert payload["executable"] is False
        assert payload["version_id"] is None

    def test_an_incompatible_selection_is_reported_verbatim(
        self, library_env: _PreviewEnv, tmp_path: Path
    ) -> None:
        payload = _execute(
            library_env.conn,
            tmp_path,
            {
                "version_id": library_env.version_id,
                "expected_manifest_sha256": "d" * 64,
            },
            bound_campaign_id=_PREVIEW_CAMPAIGN_ID,
            tool="preview_strategy_reuse",
        )

        assert payload["status"] == "ok"
        assert payload["ok"] is True
        assert payload["outcome"] == "incompatible"
        assert payload["executable"] is False
        assert payload["preview"]["blocked_reason"].startswith("selection: incompatible")

    def test_a_declared_direction_cannot_be_established(
        self, library_env: _PreviewEnv, tmp_path: Path
    ) -> None:
        payload = _execute(
            library_env.conn,
            tmp_path,
            {
                "version_id": library_env.version_id,
                "direction": "LONG",
                "requested_inputs": {"FastPeriod": 10},
            },
            bound_campaign_id=_PREVIEW_CAMPAIGN_ID,
            tool="preview_strategy_reuse",
        )

        assert payload["outcome"] == "unknown"
        criterion = next(
            item for item in payload["preview"]["criteria"] if item["name"] == "direction"
        )
        assert criterion["status"] == "unknown"

    def test_the_roots_come_from_the_session_service_not_from_the_request(
        self, library_env: _PreviewEnv, tmp_path: Path
    ) -> None:
        payload = _execute(
            library_env.conn,
            tmp_path,
            {"version_id": library_env.version_id},
            bound_campaign_id=_PREVIEW_CAMPAIGN_ID,
            tool="preview_strategy_reuse",
        )

        statuses = {
            item["name"]: item["status"] for item in payload["preview"]["criteria"]
        }
        # Both criteria are only `compatible` when the SESSION's own artifact
        # root and kernel root were used -- a request cannot name either.
        assert statuses["source_integrity"] == "compatible"
        assert statuses["kernel_dependencies"] == "compatible"

    @pytest.mark.parametrize(
        "extra",
        [
            {"path": "C:/MT5/Experts/x.mq5"},
            {"source": "void OnTick() {}"},
            {"content": "void OnTick() {}"},
            {"observations": {"smoke": {"state": "passed"}}},
        ],
    )
    def test_a_caller_cannot_smuggle_a_path_a_source_or_a_verdict(
        self, library_env: _PreviewEnv, tmp_path: Path, extra: dict[str, object]
    ) -> None:
        cases = (
            ("list_strategy_versions", {}),
            ("get_strategy_version", {"version_id": library_env.version_id}),
            ("preview_strategy_reuse", {"version_id": library_env.version_id}),
        )
        for tool, base in cases:
            payload = _execute(
                library_env.conn,
                tmp_path,
                {**base, **extra},
                bound_campaign_id=_PREVIEW_CAMPAIGN_ID,
                tool=tool,
            )

            assert payload["status"] == "error", (tool, payload)
            assert payload["error"] == "UnexpectedArgumentError"
            assert next(iter(extra)) in payload["message"]

    @pytest.mark.parametrize(
        "version_id",
        ["../etc/passwd", "a/b", "a\\b", "v 1", "v\u00e9"],
    )
    def test_a_traversal_shaped_identifier_is_refused_before_any_lookup(
        self, library_env: _PreviewEnv, tmp_path: Path, version_id: str
    ) -> None:
        for tool in ("get_strategy_version", "preview_strategy_reuse"):
            payload = _execute(
                library_env.conn,
                tmp_path,
                {"version_id": version_id},
                bound_campaign_id=_PREVIEW_CAMPAIGN_ID,
                tool=tool,
            )

            assert payload["status"] == "error", (tool, payload)
            assert (
                "path separator" in payload["message"] or "ASCII" in payload["message"]
            )

    def test_the_read_tools_write_nothing(
        self, library_env: _PreviewEnv, tmp_path: Path
    ) -> None:
        tables = (
            "strategy_library_strategies",
            "strategy_library_versions",
            "strategy_library_evaluation_links",
            "strategy_library_registration_pending",
            "strategy_library_technical_evidence",
            "strategy_library_native_semantic_attestations",
            "campaigns",
            "candidates",
            "strategy_designs",
            "operator_jobs",
            "research_requests",
        )
        before = {
            table: library_env.conn.execute(f"SELECT count(*) FROM {table}").fetchone()[0]
            for table in tables
        }
        files_before = sorted(str(path) for path in library_env.artifact_root.rglob("*"))

        _execute(
            library_env.conn,
            tmp_path,
            {},
            bound_campaign_id=_PREVIEW_CAMPAIGN_ID,
            tool="list_strategy_versions",
        )
        _execute(
            library_env.conn,
            tmp_path,
            {"version_id": library_env.version_id},
            bound_campaign_id=_PREVIEW_CAMPAIGN_ID,
            tool="get_strategy_version",
        )
        for arguments in (
            {},
            {"version_id": library_env.version_id},
            {"version_id": library_env.version_id, "expected_manifest_sha256": "d" * 64},
            {"version_id": library_env.version_id, "direction": "SHORT", "symbol": "AUDCAD"},
        ):
            _execute(
                library_env.conn,
                tmp_path,
                arguments,
                bound_campaign_id=_PREVIEW_CAMPAIGN_ID,
                tool="preview_strategy_reuse",
            )

        after = {
            table: library_env.conn.execute(f"SELECT count(*) FROM {table}").fetchone()[0]
            for table in tables
        }
        assert after == before
        assert sorted(str(path) for path in library_env.artifact_root.rglob("*")) == (
            files_before
        )


class _ForbiddenConnection:
    """A connection double that fails on ANY use, proving MT5 is never touched."""

    def __getattr__(self, name: str) -> object:
        raise AssertionError(f"the read-only library tool touched MT5: {name}")


def test_the_read_tools_never_touch_the_mt5_connection(tmp_path: Path) -> None:
    env = _build_env(tmp_path, checks={"compile": "passed", "static": "passed"})
    row = env.conn.execute(
        "SELECT id FROM campaigns WHERE campaign_id = ?", (_PREVIEW_CAMPAIGN_ID,)
    ).fetchone()
    context = StrategyLibraryContext(
        conn=env.conn,
        service=_service(env.conn, tmp_path),
        now_fn=lambda: _CLOCK,
        campaign=BoundCampaign(row_id=row[0], public_id=_PREVIEW_CAMPAIGN_ID),
    )
    definitions = {
        definition.tool.name: definition
        for definition in build_strategy_library_tool_definitions(context)
    }

    for tool, arguments in (
        ("list_strategy_versions", {}),
        ("get_strategy_version", {"version_id": env.version_id}),
        ("preview_strategy_reuse", {"version_id": env.version_id}),
    ):
        (text,) = definitions[tool].handler(_ForbiddenConnection(), arguments)  # type: ignore[arg-type]
        assert json.loads(text.text)["status"] in {"ok", "not_found"}


class TestThePreviewNeedsADeclaredEvaluation:
    """Market and evaluation-window set are INPUTS to the admission authority.

    `get_selectable()` skips whichever scope arguments are unset, so a preview
    that omitted them would report `compatible` from a comparison that never ran
    -- and could then read `outcome: compatible` with `executable` gated only by
    the technical qualification. An evaluation nobody described is not one this
    tool may authorize.
    """

    @pytest.fixture
    def library_env(self, tmp_path: Path) -> _PreviewEnv:
        return _build_env(tmp_path, checks={"compile": "passed", "static": "passed"})

    @pytest.mark.parametrize(
        "omitted",
        ["evaluation_windows", "symbol", "timeframe"],
    )
    def test_an_undeclared_scope_is_unknown_and_never_executable(
        self, library_env: _PreviewEnv, tmp_path: Path, omitted: str
    ) -> None:
        arguments: dict[str, object] = {
            "version_id": library_env.version_id,
            "symbol": "EURUSD",
            "timeframe": "H1",
            "profile_id": library_env.profile_id,
            "requested_inputs": {"FastPeriod": 10},
            "evaluation_windows": [list(window) for window in _PREVIEW_PROFILE_WINDOWS],
        }
        arguments[omitted] = None

        payload = _execute(
            library_env.conn,
            tmp_path,
            arguments,
            bound_campaign_id=_PREVIEW_CAMPAIGN_ID,
            tool="preview_strategy_reuse",
        )

        assert payload["status"] == "ok", payload
        statuses = {
            item["name"]: item["status"] for item in payload["preview"]["criteria"]
        }
        assert payload["outcome"] == "unknown", (omitted, statuses)
        assert payload["executable"] is False
        criterion = next(
            item for item in payload["preview"]["criteria"] if item["name"] == "profile"
        )
        assert criterion["status"] == "unknown"
        assert "was not declared" in criterion["reason"]

    def test_a_window_set_the_profile_does_not_cover_is_incompatible(
        self, library_env: _PreviewEnv, tmp_path: Path
    ) -> None:
        payload = _execute(
            library_env.conn,
            tmp_path,
            {
                "version_id": library_env.version_id,
                "symbol": "EURUSD",
                "timeframe": "H1",
                "profile_id": library_env.profile_id,
                "requested_inputs": {"FastPeriod": 10},
                "evaluation_windows": [
                    list(window) for window in _PREVIEW_PROFILE_WINDOWS[:2]
                ],
            },
            bound_campaign_id=_PREVIEW_CAMPAIGN_ID,
            tool="preview_strategy_reuse",
        )

        assert payload["outcome"] == "incompatible"
        criterion = next(
            item for item in payload["preview"]["criteria"] if item["name"] == "profile"
        )
        assert criterion["status"] == "incompatible"
        assert "windows differ" in criterion["reason"]

    @pytest.mark.parametrize(
        "windows",
        [
            "2020-01-01T00:00:00Z",
            [],
            [["2020-01-01T00:00:00Z"]],
            [["2020-01-01T00:00:00Z", "2019-01-01T00:00:00Z"]],
            [["not-a-timestamp", "2020-01-01T00:00:00Z"]],
        ],
    )
    def test_an_off_shape_window_document_is_an_error_envelope(
        self, library_env: _PreviewEnv, tmp_path: Path, windows: object
    ) -> None:
        payload = _execute(
            library_env.conn,
            tmp_path,
            {"version_id": library_env.version_id, "evaluation_windows": windows},
            bound_campaign_id=_PREVIEW_CAMPAIGN_ID,
            tool="preview_strategy_reuse",
        )

        assert payload["status"] == "error", payload
        assert payload["ok"] is False

    def test_the_tool_schema_offers_the_window_set_and_no_stray_window_pair(self) -> None:
        definitions = {
            definition.tool.name: definition
            for definition in build_strategy_library_tool_definitions(
                StrategyLibraryContext(
                    conn=sqlite3.connect(":memory:"),
                    service=_service(sqlite3.connect(":memory:"), Path(".")),
                    now_fn=lambda: _CLOCK,
                    campaign=BoundCampaign(row_id=1, public_id="camp"),
                )
            )
        }
        properties = definitions["preview_strategy_reuse"].tool.inputSchema["properties"]

        assert "evaluation_windows" in properties
        # A single start/end pair could not describe the required window SET the
        # admission authority consumes, so the pair is gone rather than kept as a
        # second, weaker way to say the same thing.
        assert "window_start_utc" not in properties
        assert "window_end_utc" not in properties


class TestAReadToolNeverReturnsAFilesystemLocation:
    """`str(OSError)` IS the path, and an MCP caller is not the operator.

    The read handlers caught `OSError` and returned its message verbatim, so a
    permissions or missing-directory failure handed the caller this machine's
    managed library location. The envelope now carries the failure KIND and the
    raw diagnostic goes to the server log.
    """

    _PATH = r"C:\MT5\Research-01\MQL5\Experts\retained-source.mq5"

    @pytest.fixture
    def library_env(self, tmp_path: Path) -> _PreviewEnv:
        return _build_env(tmp_path, checks={"compile": "passed", "static": "passed"})

    def _failing(self, *args: object, **kwargs: object) -> object:
        raise OSError(5, "Input/output error", self._PATH)

    @pytest.mark.parametrize(
        ("tool", "method", "declares_version"),
        [
            ("list_strategy_versions", "list_library", False),
            ("get_strategy_version", "get_version", True),
            ("preview_strategy_reuse", "preview_reuse", True),
        ],
    )
    def test_a_filesystem_failure_is_reported_without_its_location(
        self,
        library_env: _PreviewEnv,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
        tool: str,
        method: str,
        declares_version: bool,
    ) -> None:
        monkeypatch.setattr(StrategyLibraryPreviewService, method, self._failing)
        arguments = {"version_id": library_env.version_id} if declares_version else {}

        payload = _execute(
            library_env.conn,
            tmp_path,
            arguments,
            bound_campaign_id=_PREVIEW_CAMPAIGN_ID,
            tool=tool,
        )

        assert payload["status"] == "error", payload
        assert payload["error"] == "OSError"
        assert payload["ok"] is False
        rendered = json.dumps(payload)
        assert self._PATH not in rendered
        assert "C:" not in rendered
        assert "MQL5" not in rendered


def _library_row_counts(conn: sqlite3.Connection) -> tuple[tuple[int, ...], ...]:
    """The library tables a refused register call must leave exactly as found.

    A direct row count rather than a declaration-shaped assertion: what a
    REFUSED call proves about itself is that it wrote nothing, and that is a
    fact about rows. The one table a smuggled key could plausibly have moved is
    the append-only technical evidence, so it is counted here too rather than
    inferred from a fixture's shape.
    """
    return tuple(
        conn.execute(f"SELECT count(*) FROM {table}").fetchone()
        for table in (
            "strategy_library_strategies",
            "strategy_library_versions",
            "strategy_library_registration_pending",
            "strategy_library_technical_evidence",
            "strategy_library_evaluation_links",
        )
    )


class TestNoDirectionArgumentReachesTheRegisterTool:
    """Feature `reusable-strategy-library`, work unit T4a.

    The version's declared directions are read from the IMMUTABLE DESIGN the
    author confirmed, so the registration adapter must have no way to state,
    widen or override one. This is not a convention the docstring asserts: every
    spelling a caller might try is refused by the same unexpected-argument rule
    that already refuses a path, a source, a digest or a verdict, and the refusal
    writes nothing.
    """

    @pytest.mark.parametrize(
        "smuggled",
        ("declared_directions", "direction", "directions", "supported_directions"),
    )
    def test_a_caller_supplied_direction_is_refused_by_name(
        self, conn: sqlite3.Connection, tmp_path: Path, smuggled: str
    ) -> None:
        _service_instance, published = _published(conn, tmp_path, candidate_id=_CANDIDATE)
        before = _library_row_counts(conn)

        payload = _execute(
            conn,
            tmp_path,
            {
                "design_id": "design-lib-pub-01",
                "campaign_id": "camp_lib_pub",
                "candidate_id": _CANDIDATE,
                smuggled: ["LONG"],
            },
        )

        assert payload["status"] == "error"
        assert payload["error"] == "UnexpectedArgumentError"
        assert smuggled in payload["message"]
        assert payload["ok"] is False
        # The refused call wrote nothing: one version exists and every library
        # row count is untouched.
        assert conn.execute("SELECT count(*) FROM strategy_library_versions").fetchone() == (1,)
        assert _library_row_counts(conn) == before
        # And the recorded declaration is still the one the IMMUTABLE design
        # states -- the caller's key never reached it.
        service = _service(conn, tmp_path)
        rows = service.list_technical_evidence(published.version_id)
        assert rows
        assert all(
            json.loads(row.context_json)["declared_directions"] == ["LONG"] for row in rows
        )

    def test_the_tool_description_says_where_the_declaration_comes_from(self) -> None:
        definitions = build_strategy_library_tool_definitions(
            StrategyLibraryContext(
                conn=sqlite3.connect(":memory:"),
                service=None,
                now_fn=lambda: _CLOCK,
                campaign=BoundCampaign(row_id=1, public_id="camp"),
            )
        )
        (register,) = [
            item.tool for item in definitions if item.tool.name == "register_strategy_version"
        ]

        assert "DECLARED directions are read from the immutable design" in register.description
        assert "no direction argument at all" in register.description


class TestTheDeclaredDirectionOverTheMcpSurface:
    """Work unit T4a at the MCP boundary: the preview reports the declaration it
    read from the immutable design and the native verdicts persisted for THAT
    design, and the envelope separates the tool's `status` from the preview's own
    three-valued `outcome`."""

    def _declared_env(self, tmp_path: Path) -> _PreviewEnv:
        return _build_env(
            tmp_path,
            checks={
                "compile": "passed",
                "static": "passed",
                "smoke": "passed",
                "semantic": "passed",
            },
            declared_directions=("LONG",),
            semantic_verdicts=(("ex-structured", "VERIFIED"),),
        )

    def test_a_verified_declared_direction_comes_back_compatible_and_executable(
        self, tmp_path: Path
    ) -> None:
        env = self._declared_env(tmp_path)
        detail = _execute(
            env.conn,
            tmp_path,
            {"version_id": env.version_id},
            bound_campaign_id=_PREVIEW_CAMPAIGN_ID,
            tool="get_strategy_version",
        )

        payload = _execute(
            env.conn,
            tmp_path,
            {
                "version_id": env.version_id,
                "expected_manifest_sha256": detail["version"]["version"]["manifest_sha256"],
                "direction": "LONG",
                "symbol": "EURUSD",
                "timeframe": "H1",
                "profile_id": env.profile_id,
                "requested_inputs": {"FastPeriod": 10},
                "evaluation_windows": [
                    list(window) for window in _PREVIEW_PROFILE_WINDOWS
                ],
            },
            bound_campaign_id=_PREVIEW_CAMPAIGN_ID,
            tool="preview_strategy_reuse",
        )

        assert payload["status"] == "ok"
        assert payload["ok"] is True
        assert payload["outcome"] == "compatible"
        assert payload["executable"] is True
        criterion = next(
            item for item in payload["preview"]["criteria"] if item["name"] == "direction"
        )
        assert criterion["status"] == "compatible"
        assert criterion["evidence"]["authority"]["declared_directions"] == ["LONG"]

    def test_the_other_declared_direction_is_incompatible_through_the_tool(
        self, tmp_path: Path
    ) -> None:
        env = self._declared_env(tmp_path)

        payload = _execute(
            env.conn,
            tmp_path,
            {
                "version_id": env.version_id,
                "direction": "SHORT",
                "requested_inputs": {"FastPeriod": 10},
            },
            bound_campaign_id=_PREVIEW_CAMPAIGN_ID,
            tool="preview_strategy_reuse",
        )

        assert payload["status"] == "ok"
        assert payload["outcome"] == "incompatible"
        assert payload["executable"] is False
        criterion = next(
            item for item in payload["preview"]["criteria"] if item["name"] == "direction"
        )
        assert criterion["status"] == "incompatible"

    def test_an_undeclared_direction_stays_unknown_and_never_executable(
        self, tmp_path: Path
    ) -> None:
        """No declaration was ever recorded for this design, so the tool reports
        `unknown` -- `outcome` carries that verdict, and `ok` stays true because
        the TOOL ran.

        The undeclared chain is asked for BY NAME: the shared fixture design now
        states its own long-only intent (T4b), and admission since T4a refuses a
        design that declares nothing, so an absent declaration is a fact only a
        test requesting it can observe. Its row is drafted through the
        sanctioned repository write rather than registered.
        """
        env = _build_env(
            tmp_path,
            checks={
                "compile": "passed",
                "static": "passed",
                "smoke": "passed",
                "semantic": "passed",
            },
            declared_directions=None,
        )

        payload = _execute(
            env.conn,
            tmp_path,
            {
                "version_id": env.version_id,
                "direction": "LONG",
                "requested_inputs": {"FastPeriod": 10},
            },
            bound_campaign_id=_PREVIEW_CAMPAIGN_ID,
            tool="preview_strategy_reuse",
        )

        assert payload["status"] == "ok"
        assert payload["ok"] is True
        assert payload["outcome"] == "unknown"
        assert payload["executable"] is False
        criterion = next(
            item for item in payload["preview"]["criteria"] if item["name"] == "direction"
        )
        assert criterion["status"] == "unknown"
        assert criterion["evidence"]["authority"]["declared_directions"] is None


def test_tampered_retained_source_is_refused_before_materialization_or_mint(
    tmp_path: Path, fake_mt5
) -> None:
    env = _materialization_env(tmp_path, source=_GOOD_SOURCE)
    blob = _blob_path(env, _GOOD_SOURCE)
    blob.write_bytes(b"tampered retained source")
    server = RtbMcpServer(
        _terminal_config(Mode.RESEARCH, "research_library_materialize_tamper"),
        _connected(fake_mt5),
        authoring_context=_authoring_context(env.conn, tmp_path),
        verification_context=_verification_context(env.conn, tmp_path),
        strategy_library_context=_library_context(
            env.conn, tmp_path, campaign_id=_PREVIEW_CAMPAIGN_ID
        ),
    )

    payload = _dispatch(
        server, _materialize_arguments(env), tool="materialize_strategy_version"
    )

    assert payload["status"] == "error", payload
    assert not _source_path(env).exists()
    assert env.conn.execute("SELECT count(*) FROM candidates").fetchone() == (0,)
    assert env.conn.execute(
        "SELECT count(*) FROM strategy_library_evaluation_links WHERE candidate_id IS NOT NULL"
    ).fetchone() == (0,)


# --- the confined materialization (work unit T4b, part 1) ---------------


class TestTheMaterializeToolOverRealDispatch:
    """The confined materialization at the MCP boundary.

    The service-level matrix lives in
    `tests/test_strategy_library_materialization.py`; what THIS class proves is
    that the same guarantees survive the real dispatch path -- a real
    `RtbMcpServer`, a temporary database, a fake terminal and the production
    confinement -- with the tool's OWN argument spelling. This is the boundary
    where a missing binding check, an unchecked argument or a projected path
    would become reachable by an LLM client.
    """

    def _server_for(self, env: _PreviewEnv, tmp_path: Path, fake_mt5):
        return RtbMcpServer(
            _terminal_config(Mode.RESEARCH, "research_library_materialize_01"),
            _connected(fake_mt5),
            authoring_context=_authoring_context(env.conn, tmp_path),
            verification_context=_verification_context(env.conn, tmp_path),
            strategy_library_context=_library_context(
                env.conn, tmp_path, campaign_id=_PREVIEW_CAMPAIGN_ID
            ),
        )

    def test_the_retained_source_is_written_and_only_digests_are_reported(
        self, tmp_path: Path, fake_mt5
    ) -> None:
        env = _materialization_env(tmp_path)
        server = self._server_for(env, tmp_path, fake_mt5)

        payload = _dispatch(
            server, _materialize_arguments(env), tool="materialize_strategy_version"
        )

        assert payload["status"] == "ok", payload
        assert payload["ok"] is True
        assert payload["outcome"] == "materialized"
        assert _source_path(env).read_bytes() == _MATERIALIZED_SOURCE
        assert payload["relpath"] == _MATERIALIZED_RELPATH
        assert payload["bytes_written"] == len(_MATERIALIZED_SOURCE)
        assert payload["source_sha256"] == _MATERIALIZED_SOURCE_SHA256
        assert payload["design_id"] == _TARGET_DESIGN_ID
        assert payload["version_id"] == env.version_id
        rendered = json.dumps(payload)
        assert _MATERIALIZED_SOURCE.decode("utf-8") not in rendered
        assert str(tmp_path) not in rendered
        assert "C:" not in rendered

    def test_materialized_source_compiles_and_mints_through_native_dispatch(
        self, tmp_path: Path, fake_mt5
    ) -> None:
        env = _materialization_env(tmp_path, source=_RETAINED_EMA_SOURCE)
        verification_inputs: dict[str, dict[str, object]] = {}

        def smoke_fn(ex5_path: Path, inputs: dict[str, object]) -> SmokeReport:
            verification_inputs["smoke"] = dict(inputs)
            return SmokeReport(passed=True, trades=5)

        def diagnostic_backtest_fn(ex5_path: Path, inputs: dict[str, object]) -> str:
            verification_inputs["semantic"] = dict(inputs)
            return _default_diagnostic_fn(ex5_path, inputs)

        verification = _verification_context(
            env.conn,
            tmp_path,
            deps=VerificationDeps(
                compile_fn=_default_compile_fn,
                smoke_fn=smoke_fn,
                diagnostic_backtest_fn=diagnostic_backtest_fn,
            ),
        )
        server = RtbMcpServer(
            _terminal_config(Mode.RESEARCH, "research_library_materialize_mint"),
            _connected(fake_mt5),
            authoring_context=_authoring_context(env.conn, tmp_path),
            verification_context=verification,
            strategy_library_context=_library_context(
                env.conn, tmp_path, campaign_id=_PREVIEW_CAMPAIGN_ID
            ),
        )

        materialized = _dispatch(
            server, _materialize_arguments(env), tool="materialize_strategy_version"
        )

        assert materialized["status"] == "ok", materialized
        assert materialized["outcome"] == "materialized"
        assert materialized["design_id"] == _TARGET_DESIGN_ID
        assert _source_path(env).read_bytes() == _RETAINED_EMA_SOURCE.encode("utf-8")
        assert _blob_path(env, _RETAINED_EMA_SOURCE).read_bytes() == (
            _RETAINED_EMA_SOURCE.encode("utf-8")
        )
        assert _TARGET_DESIGN_ID != _PREVIEW_DESIGN_ID

        static = _dispatch(
            server, {"design_id": _TARGET_DESIGN_ID}, tool="run_static_checks"
        )
        assert static["passed"] is True, static
        compiled = _dispatch(
            server, {"design_id": _TARGET_DESIGN_ID}, tool="compile_project"
        )
        assert compiled["status"] == "ok", compiled
        receipt = (
            _publication_workspace_root(tmp_path)
            / _TARGET_DESIGN_ID
            / ".rtb-verification"
            / "compile-receipt.json"
        )
        assert receipt.is_file()
        smoke = _dispatch(server, {"design_id": _TARGET_DESIGN_ID}, tool="run_smoke")
        assert smoke["passed"] is True, smoke
        semantic = _dispatch(
            server, {"design_id": _TARGET_DESIGN_ID}, tool="run_semantic"
        )
        assert semantic["outcome"] == "VERIFIED", semantic
        minted = freeze_and_mint(
            VerificationWorkspace(
                conn=env.conn,
                workspace_root=_publication_workspace_root(tmp_path),
                kernel_root=DEFAULT_KERNEL_ROOT,
            ),
            _deps(),
            design_id=_TARGET_DESIGN_ID,
            campaign_id=_PREVIEW_CAMPAIGN_ID,
            candidate_id=_MATERIALIZED_CANDIDATE,
            generation=1,
            complexity_score=1.0,
            now_utc=_CLOCK,
            usage_fn=_usage_fn,
            publication_sink=_service(env.conn, tmp_path).mint_publication_sink(
                metadata=_METADATA
            ),
        )

        assert minted["status"] == "minted", minted
        candidate = CandidateRepository(env.conn).get(_MATERIALIZED_CANDIDATE)
        assert candidate is not None
        assert candidate.lineage_strategy_id == _TARGET_STRATEGY_ID
        link = env.conn.execute(
            "SELECT design_id, candidate_id, version_id FROM strategy_library_evaluation_links "
            "WHERE candidate_id = ?",
            (candidate.id,),
        ).fetchone()
        assert link is not None
        assert link[0] == _TARGET_DESIGN_ID
        assert link[1] == candidate.id
        assert link[2] == env.version_id
        effective_inputs = json.loads(
            env.conn.execute(
                "SELECT effective_inputs_json FROM strategy_library_evaluation_links "
                "WHERE candidate_id = ?",
                (candidate.id,),
            ).fetchone()[0]
        )
        # Diagnostic mode is a native semantic-run control, not a requested
        # strategy input. Every requested/target-owned value (including magic)
        # must otherwise match the retained link at both authoring boundaries.
        requested_inputs = {
            name: value
            for name, value in effective_inputs.items()
            if name != "InpDiagnosticMode"
        }
        assert set(verification_inputs) == {"smoke", "semantic"}
        for inputs in verification_inputs.values():
            assert {
                name: value
                for name, value in inputs.items()
                if name != "InpDiagnosticMode"
            } == requested_inputs

        # Bound this acceptance chain at the native driver's first Model1
        # tester seam. The full professional drive additionally requires the
        # campaign's complete tester-profile/tick and Model4 evidence fixture;
        # this invokes the real COMPILED -> smoke step without MT5 or OOS.
        from rtb.campaign.pipeline import record_compile_result
        from rtb.orchestrator.driver import _step_compiled
        from rtb.orchestrator.models import CandidateArtifacts, TesterDeps
        from tests.test_orchestrator_driver import (
            _SAFE_USAGE,
            _configs,
            _make_profitable_report,
        )

        candidate = record_compile_result(
            env.conn,
            campaign=env.campaign,
            candidate=candidate,
            usage=_SAFE_USAGE,
            now_utc=_CLOCK,
            ex5_path=_source_path(env).with_suffix(".ex5"),
            reason="test:retained-source-compile",
        )
        dispatched: list[dict[str, object]] = []
        report = _make_profitable_report()

        def run_model1(_approved, _ex5_path, **kwargs) -> Path:
            dispatched.append(dict(kwargs["inputs"]))
            return Path("fake-model1-report.htm")

        _step_compiled(
            env.conn,
            approved=object(),
            campaign=env.campaign,
            candidate=candidate,
            params=effective_inputs,
            artifacts=CandidateArtifacts(
                ex5_path=_source_path(env).with_suffix(".ex5"),
                mq5_path=_source_path(env),
                symbol="EURUSD",
                period="H1",
                code_sha256=_service(env.conn, tmp_path)
                .resolve_provenance(
                    design_id=_TARGET_DESIGN_ID,
                    campaign_id=_PREVIEW_CAMPAIGN_ID,
                    candidate_id=_MATERIALIZED_CANDIDATE,
                )
                .instrumented_source_sha256,
                design_id=_TARGET_DESIGN_ID,
            ),
            configs=_configs(),
            usage=_SAFE_USAGE,
            now_fn=lambda: _CLOCK,
            deps=TesterDeps(
                run_backtest_fn=run_model1,
                parse_report_fn=lambda _path: report,
            ),
        )
        assert dispatched == [effective_inputs]
        assert dispatched[0]["InpMagicNumber"] == effective_inputs["InpMagicNumber"]

    def test_an_existing_different_source_is_refused_through_dispatch(
        self, tmp_path: Path, fake_mt5
    ) -> None:
        """A colliding authored file is refused, and never replaced."""
        env = _materialization_env(tmp_path)
        server = self._server_for(env, tmp_path, fake_mt5)
        _write_authored_source(env)

        payload = _dispatch(
            server, _materialize_arguments(env), tool="materialize_strategy_version"
        )

        assert payload["status"] == "error", payload
        assert payload["ok"] is False
        assert "never overwrites a different source" in payload["message"]
        assert _source_path(env).read_bytes() == _AUTHORED_SOURCE.encode("utf-8")

    def test_a_new_market_target_is_accepted_and_labelled(
        self, tmp_path: Path, fake_mt5
    ) -> None:
        """The one thing a reuse may change reaches the boundary as data.

        The label is the payload's explicit statement that this is the same
        LOGIC: the version's own observation covered its own market, and no
        cross-market profitability claim travels with the bytes.
        """
        env = _materialization_env(tmp_path, symbol=_NEW_MARKET, target_symbol=_NEW_MARKET)
        server = self._server_for(env, tmp_path, fake_mt5)

        payload = _dispatch(
            server,
            _materialize_arguments(env, symbol=_NEW_MARKET),
            tool="materialize_strategy_version",
        )

        assert payload["status"] == "ok", payload
        assert payload["outcome"] == "materialized"
        assert payload["source_label"] == SAME_LOGIC_SOURCE_LABEL
        assert "not a cross-market profitability" in payload["source_label"]
        assert _source_path(env).read_bytes() == _MATERIALIZED_SOURCE

    def test_a_direction_with_no_native_authority_is_refused(
        self, tmp_path: Path, fake_mt5
    ) -> None:
        """`unknown` on the VERSION's own direction blocks the write."""
        env = _materialization_env(tmp_path, declared_directions=None)
        server = self._server_for(env, tmp_path, fake_mt5)

        payload = _dispatch(
            server, _materialize_arguments(env), tool="materialize_strategy_version"
        )

        assert payload["status"] == "error", payload
        assert payload["ok"] is False
        assert "direction" in payload["message"]
        assert not _source_path(env).exists()

    def test_a_target_design_that_declares_no_direction_is_refused(
        self, tmp_path: Path, fake_mt5
    ) -> None:
        env = _materialization_env(tmp_path, target_directions=None)
        server = self._server_for(env, tmp_path, fake_mt5)

        payload = _dispatch(
            server, _materialize_arguments(env), tool="materialize_strategy_version"
        )

        assert payload["status"] == "error", payload
        assert "declares no direction" in payload["message"]
        assert not _source_path(env).exists()

    def test_a_target_that_adds_a_direction_is_refused(
        self, tmp_path: Path, fake_mt5
    ) -> None:
        """One requested direction agreeing is not yet the whole rule.

        `_materialize_arguments()` asks for LONG and the target declares it, so
        the preview's direction criterion and the target-authority check both
        pass; what this refusal covers is the SECOND direction the version's own
        immutable design never declared and its native evidence never observed.
        """
        env = _materialization_env(tmp_path, target_directions=("LONG", "SHORT"))
        server = self._server_for(env, tmp_path, fake_mt5)

        payload = _dispatch(
            server, _materialize_arguments(env), tool="materialize_strategy_version"
        )

        assert payload["status"] == "error", payload
        assert payload["ok"] is False
        assert "must declare EXACTLY the direction set" in payload["message"]
        assert "[LONG, SHORT] vs source [LONG]" in payload["message"]
        assert not _source_path(env).exists()

    def test_a_target_design_of_another_campaign_is_refused(
        self, tmp_path: Path, fake_mt5
    ) -> None:
        """The campaign binding is enforced inside dispatch, before the service."""
        env = _materialization_env(tmp_path)
        other_row = _other_campaign_row(env)
        _register_target(env, design_id=_OTHER_DESIGN_ID, campaign_row_id=other_row)
        server = self._server_for(env, tmp_path, fake_mt5)

        payload = _dispatch(
            server,
            _materialize_arguments(env, design_id=_OTHER_DESIGN_ID),
            tool="materialize_strategy_version",
        )

        assert payload["status"] == "error", payload
        assert payload["ok"] is False
        assert not _source_path(env, design_id=_OTHER_DESIGN_ID).exists()

    def test_a_campaign_argument_that_is_not_the_bound_one_is_refused(
        self, tmp_path: Path, fake_mt5
    ) -> None:
        env = _materialization_env(tmp_path)
        server = self._server_for(env, tmp_path, fake_mt5)

        payload = _dispatch(
            server,
            _materialize_arguments(env, campaign_id="20260924-some-other-campaign-001"),
            tool="materialize_strategy_version",
        )

        assert payload["status"] == "error", payload
        assert not _source_path(env).exists()

    def test_a_manifest_digest_that_changes_after_the_preview_is_refused(
        self, tmp_path: Path, fake_mt5, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        env = _materialization_env(tmp_path)
        server = self._server_for(env, tmp_path, fake_mt5)
        _alter_preview(monkeypatch, manifest_sha256="f" * 64)

        payload = _dispatch(
            server, _materialize_arguments(env), tool="materialize_strategy_version"
        )

        assert payload["status"] == "error", payload
        assert "manifest digest changed" in payload["message"]
        assert not _source_path(env).exists()

    def test_a_tampered_source_blob_is_refused(
        self, tmp_path: Path, fake_mt5, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        env = _materialization_env(tmp_path)
        server = self._server_for(env, tmp_path, fake_mt5)
        _after_preview(monkeypatch, lambda: _blob_path(env).write_bytes(b"tampered"))

        payload = _dispatch(
            server, _materialize_arguments(env), tool="materialize_strategy_version"
        )

        assert payload["status"] == "error", payload
        assert str(tmp_path) not in json.dumps(payload)
        assert not _source_path(env).exists()

    @pytest.mark.parametrize(
        "smuggled",
        (
            "source",
            "content",
            "source_bytes",
            "path",
            "relpath",
            "expected_source_sha256",
            "ex5_path",
            "verified",
        ),
    )
    def test_a_path_source_or_verdict_argument_is_refused_by_name(
        self, tmp_path: Path, smuggled: str
    ) -> None:
        env = _materialization_env(tmp_path)
        arguments = _materialize_arguments(env)
        arguments[smuggled] = "anything"

        payload = _execute(
            env.conn,
            tmp_path,
            arguments,
            bound_campaign_id=_PREVIEW_CAMPAIGN_ID,
            tool="materialize_strategy_version",
        )

        assert payload["status"] == "error", payload
        assert payload["error"] == "UnexpectedArgumentError"
        assert smuggled in payload["message"]
        assert not _source_path(env).exists()

    def test_a_missing_required_argument_is_reported_as_missing(
        self, tmp_path: Path
    ) -> None:
        env = _materialization_env(tmp_path)
        arguments = _materialize_arguments(env)
        del arguments["direction"]

        payload = _execute(
            env.conn,
            tmp_path,
            arguments,
            bound_campaign_id=_PREVIEW_CAMPAIGN_ID,
            tool="materialize_strategy_version",
        )

        assert payload["status"] == "error", payload
        assert payload["error"] == "MissingArgumentError"
        assert "direction" in payload["message"]
        assert not _source_path(env).exists()

    def test_an_explicitly_null_declaration_is_refused_as_incomplete(
        self, tmp_path: Path
    ) -> None:
        """A present-but-null field is a GAP, never an implied default."""
        env = _materialization_env(tmp_path)
        arguments = _materialize_arguments(env)
        arguments["expected_manifest_sha256"] = None

        payload = _execute(
            env.conn,
            tmp_path,
            arguments,
            bound_campaign_id=_PREVIEW_CAMPAIGN_ID,
            tool="materialize_strategy_version",
        )

        assert payload["status"] == "error", payload
        assert "expected_manifest_sha256" in payload["message"]
        assert not _source_path(env).exists()

    def test_the_tool_schema_is_a_closed_set_of_declarations(self, tmp_path: Path) -> None:
        env = _materialization_env(tmp_path)
        definitions = {
            definition.tool.name: definition.tool
            for definition in build_strategy_library_tool_definitions(
                _library_context(env.conn, tmp_path, campaign_id=_PREVIEW_CAMPAIGN_ID)
            )
        }
        tool = definitions["materialize_strategy_version"]

        assert set(tool.inputSchema["properties"]) == {
            "version_id",
            "expected_manifest_sha256",
            "design_id",
            "campaign_id",
            "symbol",
            "timeframe",
            "direction",
            "profile_id",
            "requested_capital",
            "requested_inputs",
            "evaluation_windows",
        }
        assert set(tool.inputSchema["required"]) == set(tool.inputSchema["properties"])
        assert "no compiled `.ex5` and no compile receipt are copied" in tool.description
        assert "IT NEVER ACCEPTS SOURCE, A LOCATION OR A VERDICT" in tool.description

    def test_the_tool_never_touches_the_mt5_connection(self, tmp_path: Path) -> None:
        env = _materialization_env(tmp_path)
        context = _library_context(env.conn, tmp_path, campaign_id=_PREVIEW_CAMPAIGN_ID)
        definitions = {
            definition.tool.name: definition
            for definition in build_strategy_library_tool_definitions(context)
        }

        (text,) = definitions["materialize_strategy_version"].handler(  # type: ignore[arg-type]
            _ForbiddenConnection(), _materialize_arguments(env)
        )
        payload = json.loads(text.text)

        assert payload["status"] == "ok", payload
        assert _source_path(env).exists()


def test_the_materialize_payload_reports_the_targets_native_identity(
    tmp_path: Path, fake_mt5
) -> None:
    """Work unit T4b, part 2 at the MCP boundary.

    A completed materialization PROVISIONS the target design's own native
    strategy identity -- the `(strategy_id, version)` row and the globally
    unique magic every later dispatch of that candidate must run under -- and
    the payload names it. The value is resolved server-side and REPORTED:
    there is no argument on this tool that can supply, prefer or override a
    magic, which is what the second half of this test pins.
    """
    env = _materialization_env(tmp_path)
    server = RtbMcpServer(
        _terminal_config(Mode.RESEARCH, "research_library_materialize_02"),
        _connected(fake_mt5),
        authoring_context=_authoring_context(env.conn, tmp_path),
        verification_context=_verification_context(env.conn, tmp_path),
        strategy_library_context=_library_context(
            env.conn, tmp_path, campaign_id=_PREVIEW_CAMPAIGN_ID
        ),
    )

    payload = _dispatch(
        server, _materialize_arguments(env), tool="materialize_strategy_version"
    )

    assert payload["status"] == "ok", payload
    row = StrategyRepository(env.conn).get(
        payload["target_strategy_id"], payload["target_strategy_version"]
    )
    assert payload["target_magic_number"] == row.magic_number > 0
    assert payload["target_strategy_version"] == 1
    assert payload["evaluation_link_id"] == f"reuse-{_TARGET_DESIGN_ID}"


def test_the_materialize_tool_refuses_a_caller_supplied_magic(
    tmp_path: Path, fake_mt5
) -> None:
    """The magic is native identity: no argument can carry one."""
    env = _materialization_env(tmp_path)
    server = RtbMcpServer(
        _terminal_config(Mode.RESEARCH, "research_library_materialize_03"),
        _connected(fake_mt5),
        authoring_context=_authoring_context(env.conn, tmp_path),
        verification_context=_verification_context(env.conn, tmp_path),
        strategy_library_context=_library_context(
            env.conn, tmp_path, campaign_id=_PREVIEW_CAMPAIGN_ID
        ),
    )

    payload = _dispatch(
        server,
        {**_materialize_arguments(env), "magic_number": 4242},
        tool="materialize_strategy_version",
    )

    assert payload["status"] == "error", payload
    assert payload["error"] == "UnexpectedArgumentError"
    assert "magic_number" in payload["message"]
    assert not _source_path(env).exists()


def test_the_session_service_retains_durably_on_the_session_library_root(
    tmp_path: Path,
) -> None:
    """T4b1b: the ONE composed service carries the durable version authority.

    It is rooted on the session's application-owned library artifact root (the
    production program root in a real session; a synthetic one here), and it
    signs with the configured evidence-authority policy, never a test-only key.
    """
    from rtb.strategy_library.authority import DurableVersionAuthority

    conn = db.connect(tmp_path / "session.db")
    campaign = _spec_campaign(conn, campaign_id="20261028-eurusd-m15-durable-001")
    _infrastructure, bundle = _session_bundle(conn, tmp_path, campaign)

    durable = bundle.strategy_library_context.service.durable_authority
    assert isinstance(durable, DurableVersionAuthority)
    # T4a exposes no public accessors for these, and authority.py is outside this
    # unit; the private fields are read only to pin the composition.
    assert durable._root == (tmp_path / "library-artifacts")
    assert durable._authority is None  # the configured evidence-authority policy signs


# --------------------------------------------------------------------------
# T4b2a: the MCP preview resolves a durable-only version from the session authority
# --------------------------------------------------------------------------


def _durable_origin(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """A retained, then closed, origin on the session's own synthetic library root."""
    import rtb.storage.evidence as evidence_module
    from rtb.strategy_library.authority import DurableVersionAuthority
    from tests import test_strategy_library_publication as pub

    monkeypatch.setattr(evidence_module, "_local_authority_path",
                        lambda: tmp_path / "isolated-local-authority" / "authority.json")
    origin = db.connect(tmp_path / "origin.db")
    _service_, result, _smoke = pub._published_with_native_smoke(origin, tmp_path)
    DurableVersionAuthority(tmp_path / "library-artifacts").retain(
        origin, version_id=result.version_id, workspace_root=pub._workspace_root(tmp_path),
        kernel_root=DEFAULT_KERNEL_ROOT)
    origin.close()
    return result


def _target_session_preview(tmp_path: Path, result, *, durable: bool):
    from rtb.storage.strategy_library import StrategyLibraryArtifactStore
    from rtb.strategy_library import StrategyLibraryPublicationService
    from rtb.strategy_library.authority import DurableVersionAuthority
    from tests import test_strategy_library_preview as pv

    target = db.connect(tmp_path / "target.db")
    campaign = _spec_campaign(target, campaign_id="20261028-eurusd-m15-target-001")
    profile_id, _ = pv._store_profile(target)
    service = StrategyLibraryPublicationService(
        conn=target, artifacts=StrategyLibraryArtifactStore(tmp_path / "library-artifacts"),
        workspace_root=tmp_path / "generation", kernel_root=DEFAULT_KERNEL_ROOT,
        durable_authority=(
            DurableVersionAuthority(tmp_path / "library-artifacts") if durable else None))
    context = StrategyLibraryContext(
        conn=target, service=service, now_fn=lambda: _CLOCK,
        campaign=BoundCampaign(row_id=campaign.id, public_id=campaign.campaign_id))
    definitions = {
        definition.tool.name: definition
        for definition in build_strategy_library_tool_definitions(context)
    }
    (text,) = definitions["preview_strategy_reuse"].handler(None, {
        "version_id": result.version_id,
        "expected_manifest_sha256": result.manifest_sha256,
        "symbol": "EURUSD", "timeframe": "M15", "profile_id": profile_id,
    })
    return json.loads(text.text)


def test_the_mcp_preview_resolves_a_durable_only_version(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    result = _durable_origin(tmp_path, monkeypatch)

    payload = _target_session_preview(tmp_path, result, durable=True)

    preview = payload["preview"]
    assert preview["version_id"] == result.version_id
    assert preview["qualified"] is True
    statuses = {item["name"]: item["status"] for item in preview["criteria"]}
    assert statuses["selection"] == statuses["source_integrity"] == "compatible"


def test_without_a_durable_authority_the_mcp_preview_is_not_found_as_before(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    result = _durable_origin(tmp_path, monkeypatch)

    payload = _target_session_preview(tmp_path, result, durable=False)

    assert payload["ok"] is False and "preview" not in payload
