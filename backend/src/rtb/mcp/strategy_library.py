"""MCP adapter for library publication (feature `reusable-strategy-library`,
work unit T2).

WHAT THIS ADAPTER IS. It holds the library's WRITE surface --
`register_strategy_version` (retain an existing native authorship as an
immutable version, or record a durable `registration_pending` item when the
human publication metadata is not confirmed yet) and
`materialize_strategy_version` (work unit T4b, part 1: write one published
version's retained source into a DRAFTED target design's own workspace) -- plus
the three READ-ONLY projections `list_strategy_versions`,
`get_strategy_version` and `preview_strategy_reuse` (work unit T3). All five are
bound to the research `AUTHOR_STRATEGY` capability, which is the authority that
already covers "the assistant may work with retained strategy material"; this
file adds no capability member and no new permission surface.

NO SOURCE, NO PATH, NO VERDICT, ON EITHER WRITE TOOL. `materialize_strategy_version`
writes BYTES, and it still accepts no bytes: the source is resolved server-side
from the content-addressed managed store and re-hashed against the digest the
version records, and the destination is derived from the target design's own
immutable `strategy_id`. The confined writer itself -- the contracts, the
service and the `rtb.flow.authoring` confinement it drives -- lives in
`rtb.strategy_library.materialization`, a WRITE-capable module the READ-ONLY
`rtb.strategy_library.preview` never imports; this adapter imports both, and it
re-exports neither. `preview_strategy_reuse`'s argument vocabulary is a
strict subset of the materialization's, so a caller that could materialize could
already preview; the difference is that the materialization RE-MEASURES that
preview at the moment of use and refuses anything not `executable` before a
single byte is written.

IT ALSO PROVISIONS THE TARGET'S OWN NATIVE IDENTITY (work unit T4b, part 2),
AND NEITHER TOOL ACCEPTS A MAGIC. Native strategy identity -- the `strategies`
row and the globally unique `magic_number` it owns -- is otherwise allocated at
driver start, and the authoring verification stages run before any drive, so a
completed materialization is the last point at which a reuse can obtain it in
time. The value is RESOLVED through the existing
`rtb.orchestrator.bootstrap.resolve_strategy_identity()` rule and REPORTED
(`target_magic_number`), never accepted: `magic_number`, `magic` and every other
spelling are refused by the same `_require_keys` rule as `source` and `path`.
The adapter cannot be the authority on a magic, and neither can an LLM caller.

NOT REGISTERED BY THIS MODULE. `rtb.mcp.server` registers this tool
under `Capability.AUTHOR_STRATEGY` from the live research session's
current library context, so an open session reaches it through
dispatch, a rebind (`bind_campaign`) re-points it at the NEW campaign
without a restart, and an `audit_readonly` server never constructs it
at all (that mode is not granted `AUTHOR_STRATEGY`). `register_native_authorship()`
resolves the chain from the campaign this server is bound to, so the
adapter cannot publish an authorship belonging to another campaign even
if a caller names one.

TRUSTED IDENTITIES AND NOTHING ELSE. The schema accepts three native identities
(design/campaign/candidate) and the user-confirmed publication metadata. It
accepts NO path, NO source text, NO source bytes, NO version id AND NO CHECK
RESULT OR DIGEST. That is not a convention this file follows -- it is enforced:
`_require_keys` refuses any unexpected argument by name, so a caller that sends
`source`, `path`, `content`, `authored_source`, `instrumented_source`,
`observations` or `subject_source_sha256` gets an error envelope instead of an
ignored key.

NO DIRECTION ARGUMENT EITHER (work unit T4a). The directions a version declares
are part of the immutable DESIGN the author confirmed, and publication reads them
from it -- so `declared_directions`, `direction` and every other spelling are
refused by the same `_require_keys` rule rather than accepted and ignored. A
tool that took a direction here could publish a declaration the design never
carried, which is exactly the widening this library must not offer.

WHY NO CHECK RESULT IS ACCEPTED, because this used to and it was a real defect.
The tool previously took an `observations` object in which a caller declared
`state: "passed"` for `smoke`/`semantic` together with the public
`source_sha256`/`ex5_sha256` the payload reports -- so an LLM could hand this
library a PASS for a check nobody ran, with the right-looking digests attached,
and the version became technically qualified. A verdict is evidence about a
NATIVE RUN, and only the authority that ran it may state one. So both are now
RESOLVED, not accepted:

- `semantic` -- the durable attestation the native mint boundary wrote when
  `freeze_and_mint()` ran the evaluation itself (migration 088);
- `smoke`   -- the subject-bound receipt `verify_smoke()` wrote (migration
  089) when the run ITSELF observed this chain. The smoke seam hashes the
  source, the binary and the fresh compile receipt on BOTH sides of the
  backtest, and the receipt records what its own injected seam returned, so a
  receipt that matches the version's CURRENT instrumented source, EX5 and
  compile receipt DOES qualify it -- while a receipt taken before a profile-bound
  mint instrumented the workspace source is `stale` and qualifies nothing. The
  candidate's own append-only lifecycle record is NOT that receipt and never
  becomes one: the row carries no source digest and no binary digest, and
  `SMOKE_TEST_PASSED` is reachable through the public state machine without any
  smoke run, so such a row is retained as HISTORICAL CONTEXT and reported
  `unavailable` -- a later pipeline state never completes the version.

A check with no qualifying native source is reported as an absence -- `missing`
where a matching run could still arrive, `unavailable` where the basis cannot be
observed for this chain at all -- and the version stays retained-but-ineligible.
A version CAN therefore become fully qualified, and only through evidence a
native authority already recorded: this adapter asks the service to publish that,
and no argument it accepts can state a verdict, a digest, a path or source bytes.

Missing metadata is NOT an error envelope: it is a `registration_pending`
outcome. `status` remains the field that separates a fault (`error`) from a
completed outcome, and it is `ok` only when a version actually exists -- an
unrecognized status is reported as `ok: false` by the shared derivation, which
is the fail-closed direction for a consumer that branches on `ok`.

Nothing here issues an MT5 trade-mutation call; the whole-tree structural source
scan (`backend/tests/test_permissions.py::TestNoTradeCapabilityExists`) covers
this file like every other file under `backend/src/rtb`.
"""

from __future__ import annotations

import json
import logging
import sqlite3
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import NamedTuple

from mcp import types
from pydantic import ValidationError

from rtb.identifiers import validate_identifier
from rtb.mcp.campaign_binding import BoundCampaign, CampaignBindingError, require_bound_design
from rtb.mcp.outcome import OK_CONTRACT_NOTE, with_ok
from rtb.mcp.sqlite_errors import is_expected_sqlite_error
from rtb.mt5client.connection import MT5Connection
from rtb.storage.errors import StorageError
from rtb.storage.strategy_library import LibrarySupportedInput
from rtb.strategy_library.materialization import (
    StrategyLibraryMaterializationRefusedError,
    StrategyLibraryMaterializationService,
    StrategyMaterializationRequest,
)
from rtb.strategy_library.models import (
    PublicationContractError,
    PublicationError,
    PublicationMetadata,
)
from rtb.strategy_library.preview import (
    StrategyLibraryPreviewContractError,
    StrategyLibraryPreviewNotFoundError,
    StrategyLibraryPreviewService,
    StrategyReuseRequest,
)
from rtb.strategy_library.service import StrategyLibraryPublicationService

__all__ = [
    "StrategyLibraryContext",
    "StrategyLibraryContextMissingError",
    "build_strategy_library_tool_definitions",
]

logger = logging.getLogger("rtb.mcp")

_StrategyLibraryToolHandler = Callable[[MT5Connection, dict[str, object]], list[types.TextContent]]


class _StrategyLibraryToolDefinition(NamedTuple):
    """Structurally identical to `rtb.mcp.server._ToolDefinition`.

    Duplicated here rather than imported, so this ADAPTER module never imports
    `rtb.mcp.server` (which imports this module) -- the same cycle
    avoidance `rtb.mcp.authoring` and `rtb.mcp.verification` already apply.
    """

    tool: types.Tool
    handler: _StrategyLibraryToolHandler


class StrategyLibraryContextMissingError(RuntimeError):
    """No library context is available for this server.

    A live research session carries one (`rtb.mcp.session`), and a composition
    may inject one explicitly. A session bundle assembled without one is a
    truthful state rather than an impossible one, and the tool refuses with
    THIS name instead of raising an `AttributeError` from inside a handler --
    a caller can tell "this server cannot record publications" apart from
    "this publication was refused".
    """


@dataclass(frozen=True, slots=True)
class StrategyLibraryContext:
    """The composition-root context for library publication.

    `conn` is the SAME database the native authoring tools use -- the campaign
    and design binding checks must run against it -- and `service` resolves
    provenance through it. `campaign` is the one campaign this server was
    launched against, so a version can never be published for an authorship
    that belongs to another campaign.
    """

    conn: sqlite3.Connection
    service: StrategyLibraryPublicationService
    now_fn: Callable[[], str]
    campaign: BoundCampaign


def _text_result(payload: object) -> list[types.TextContent]:
    """The ONE `TextContent` choke point, and therefore where `ok` is stamped.

    `with_ok()` derives `ok` from `status` (see `rtb.mcp.outcome`). A published
    version carries `status: "ok"`; a pending item carries
    `status: "registration_pending"`, which is deliberately NOT an affirmative
    status: nothing was registered, so a consumer branching on `ok` must not
    proceed as if a version now exists.
    """
    return [types.TextContent(type="text", text=json.dumps(with_ok(payload), default=str))]


def _error_result(exc: Exception) -> list[types.TextContent]:
    return _text_result({"status": "error", "error": type(exc).__name__, "message": str(exc)})


def _unreadable_filesystem_result(exc: OSError) -> list[types.TextContent]:
    """A filesystem failure, reported by KIND and never by message.

    `str(OSError)` IS the path: `[WinError 5] Access is denied: 'C:\\...\\blob'`
    is what Windows raises and what the previous revision returned to the
    caller verbatim. An MCP tool has no log the caller reads, so the diagnostic
    is written to the server log instead, and the envelope carries only the
    failure kind -- a caller learns that the read failed and cannot learn where
    this machine keeps its managed library.
    """
    logger.error(
        "strategy library filesystem access failed: %s: %s", type(exc).__name__, exc
    )
    return _text_result(
        {
            "status": "error",
            "error": type(exc).__name__,
            "message": (
                "the library's managed filesystem could not be read; the underlying "
                "diagnostic is logged server-side because it names a location"
            ),
        }
    )


def _missing_argument_result(exc: KeyError) -> list[types.TextContent]:
    return _text_result(
        {
            "status": "error",
            "error": "MissingArgumentError",
            "message": f"missing required argument: {exc.args[0]!r}",
        }
    )


def _unexpected_argument_result(name: str, *, accepts: str) -> list[types.TextContent]:
    return _text_result(
        {
            "status": "error",
            "error": "UnexpectedArgumentError",
            "message": (
                f"unexpected argument {name!r}: this tool accepts {accepts} -- never a "
                "filesystem path, source text or source bytes"
            ),
        }
    )


def _database_error_result(exc: sqlite3.DatabaseError) -> list[types.TextContent]:
    if is_expected_sqlite_error(exc):
        return _error_result(exc)
    return _text_result(
        {"status": "error", "error": "DatabaseError", "message": "database operation failed"}
    )


def _require_arguments(arguments: Mapping[str, object], names: Sequence[str]) -> None:
    """Raise `KeyError(name)` for the FIRST absent name, before anything runs."""
    for name in names:
        if name not in arguments:
            raise KeyError(name)


def _require_keys(
    arguments: Mapping[str, object], names: Sequence[str], *, field: str
) -> None:
    """Refuse any key outside `names`.

    The refusal is what keeps "no path, no source" a property of the adapter
    rather than a promise in a docstring: an ignored `source` argument would let
    a caller believe its bytes were published.
    """
    for name in arguments:
        if name not in names:
            raise _UnexpectedArgument(name if field == "arguments" else f"{field}.{name}")


class _UnexpectedArgument(PublicationContractError):
    """Raised internally so the handler can name the offending key."""

    def __init__(self, name: str) -> None:
        super().__init__(name)
        self.name = name


def _optional_text(arguments: Mapping[str, object], name: str) -> str | None:
    value = arguments.get(name)
    if value is None:
        return None
    if not isinstance(value, str):
        raise PublicationContractError(f"{name} must be a string")
    return value


def _supported_inputs(value: object) -> tuple[LibrarySupportedInput, ...] | None:
    """Build the typed supported-input contract from the tool arguments.

    `None` means "not supplied", which is a MISSING user confirmation and leaves
    the item pending. An empty array is an explicit "this version exposes no
    input" and is complete -- the distinction the schema cannot express on its
    own, and the reason the two cases are kept apart here.
    """
    if value is None:
        return None
    if not isinstance(value, list):
        raise PublicationContractError("supported_inputs must be an array of input declarations")
    inputs: list[LibrarySupportedInput] = []
    for index, item in enumerate(value):
        if not isinstance(item, Mapping):
            raise PublicationContractError(f"supported_inputs[{index}] must be an object")
        _require_keys(
            item,
            ("name", "kind", "required", "minimum", "maximum"),
            field=f"supported_inputs[{index}]",
        )
        name = item.get("name")
        kind = item.get("kind")
        required = item.get("required", False)
        if not isinstance(name, str) or not name:
            raise PublicationContractError(f"supported_inputs[{index}].name must be a string")
        if not isinstance(kind, str) or not kind:
            raise PublicationContractError(f"supported_inputs[{index}].kind must be a string")
        if not isinstance(required, bool):
            raise PublicationContractError(
                f"supported_inputs[{index}].required must be a boolean"
            )
        inputs.append(
            LibrarySupportedInput(
                name=name,
                kind=kind,
                required=required,
                minimum=_optional_number(item.get("minimum"), field=f"supported_inputs[{index}]"),
                maximum=_optional_number(item.get("maximum"), field=f"supported_inputs[{index}]"),
            )
        )
    return tuple(inputs)


def _optional_number(value: object, *, field: str) -> int | float | None:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise PublicationContractError(f"{field} bounds must be numbers")
    return value


def _publication_metadata(arguments: Mapping[str, object]) -> PublicationMetadata:
    return PublicationMetadata(
        name=_optional_text(arguments, "name"),
        strategy_description=_optional_text(arguments, "strategy_description"),
        version_description=_optional_text(arguments, "version_description"),
        supported_inputs=_supported_inputs(arguments.get("supported_inputs")),
    )


def _map_database_error(handler: _StrategyLibraryToolHandler) -> _StrategyLibraryToolHandler:
    def wrapped(connection: MT5Connection, arguments: dict[str, object]) -> list[types.TextContent]:
        try:
            return handler(connection, arguments)
        except sqlite3.DatabaseError as exc:
            return _database_error_result(exc)

    return wrapped


_ARGUMENTS = (
    "design_id",
    "campaign_id",
    "candidate_id",
    "name",
    "strategy_description",
    "version_description",
    "supported_inputs",
)


def _make_register_handler(
    current_session: Callable[[], StrategyLibraryContext | None],
) -> _StrategyLibraryToolHandler:
    def _handler(
        connection: MT5Connection, arguments: dict[str, object]
    ) -> list[types.TextContent]:
        del connection  # this adapter never touches the MT5 connection
        ctx = current_session()
        if ctx is None:
            return _error_result(
                StrategyLibraryContextMissingError(
                    "this server was constructed without a strategy library context, so no "
                    "publication can be recorded; refusing instead of writing through an "
                    "absent context"
                )
            )
        try:
            # PRESENCE first, then the extra-key refusal, then the two binding
            # checks -- all of them BEFORE the service resolves or writes a
            # single thing, so a malformed or cross-campaign call never reaches
            # the artifact store or the database.
            _require_arguments(arguments, ("design_id", "campaign_id", "candidate_id"))
            _require_keys(arguments, _ARGUMENTS, field="arguments")
            validate_identifier(arguments["candidate_id"], kind="candidate_id")
            ctx.campaign.require_public_id(arguments["campaign_id"])
            require_bound_design(ctx.conn, ctx.campaign, arguments["design_id"])
            result = ctx.service.register_native_authorship(
                design_id=arguments["design_id"],
                campaign_id=arguments["campaign_id"],
                candidate_id=arguments["candidate_id"],
                now_utc=ctx.now_fn(),
                metadata=_publication_metadata(arguments),
            )
        except KeyError as exc:
            return _missing_argument_result(exc)
        except _UnexpectedArgument as exc:
            return _unexpected_argument_result(
                exc.name,
                accepts=(
                    "trusted native identities and user-confirmed publication metadata only; "
                    "the version's declared directions are read from the immutable design "
                    "and are NEVER accepted, overridden or supplied through this tool"
                ),
            )
        except CampaignBindingError as exc:
            return _error_result(exc)
        except (PublicationError, ValidationError) as exc:
            return _error_result(exc)
        except StorageError as exc:
            return _error_result(exc)
        except (OSError, UnicodeError, ValueError, TypeError, AttributeError) as exc:
            return _error_result(exc)
        payload = result.to_payload()
        # `outcome` keeps the library's own vocabulary verbatim while `status`
        # carries the MCP envelope's: only a version that now exists reads `ok`.
        payload["outcome"] = result.status
        payload["status"] = "ok" if result.published else "registration_pending"
        return _text_result(payload)

    return _handler


_REGISTER_VERSION_TOOL = types.Tool(
    name="register_strategy_version",
    description=(
        "Register an existing, natively minted authorship as an immutable library version, "
        "resolving the exact original authored source from trusted generation/design authority "
        "-- never from caller-supplied paths or source. Publication metadata (name, "
        "descriptions, supported-input contract) is supplied by the user; when it is missing, "
        "nothing is guessed and the call records a durable `registration_pending` item "
        "(status \"registration_pending\", ok:false) that a later call completes. NO CHECK "
        "RESULT IS ACCEPTED from a caller: the semantic verdict is replayed from the durable "
        "attestation the native mint wrote, and smoke is resolved from the subject-bound "
        "native receipt the run ITSELF wrote -- one that qualifies the version only when it "
        "observed EXACTLY the source, the binary and the compile receipt this version pins. A "
        "profile-bound mint instruments the workspace source, so a receipt taken before the "
        "mint reads `stale`, and a smoke run over the instrumented artifact followed by this "
        "tool's retry is what completes the version. No argument here accepts a verdict, a "
        "digest, a path or source bytes, so a caller cannot supply a PASS or a hash; calling "
        "this tool again after a native run REFRESHES the resolved native observations "
        "rather than restating them. The "
        "exact source/binary a native observation belongs to are reported as "
        "`subject_source_sha256`/`subject_ex5_sha256` on every publication payload. "
        "The version's DECLARED directions are read from the immutable design it was "
        "published from -- this tool accepts no direction argument at all, so no caller can "
        "declare, widen or override one here, and a declaration without a matching native "
        "VERIFIED semantic example still qualifies nothing. "
        "NON-TRADE: reads native design/generation "
        "authority and writes library rows only."
        + OK_CONTRACT_NOTE
    ),
    inputSchema={
        "type": "object",
        "properties": {
            "design_id": {"type": "string"},
            "campaign_id": {
                "type": "string",
                "description": (
                    "The campaign's PUBLIC text id. MUST name the campaign this server was "
                    "launched with (--campaign-id)."
                ),
            },
            "candidate_id": {"type": "string"},
            "name": {
                "type": "string",
                "description": (
                    "User-confirmed human name of the library strategy. Omit it (rather than "
                    "inventing one) to leave the registration pending."
                ),
            },
            "strategy_description": {"type": "string"},
            "version_description": {"type": "string"},
            "supported_inputs": {
                "type": "array",
                "description": (
                    "The typed inputs this version exposes. An empty array is an explicit "
                    "'exposes no input'; omitting the key leaves the registration pending. "
                    "Each declaration is checked against the frozen design: the kind must be "
                    "the type the design or the audited kernel defines, and any bound must lie "
                    "inside the design's own range."
                ),
                "items": {
                    "type": "object",
                    "properties": {
                        "name": {"type": "string"},
                        "kind": {
                            "type": "string",
                            "enum": ["boolean", "float", "integer", "string"],
                        },
                        "required": {"type": "boolean"},
                        "minimum": {"type": "number"},
                        "maximum": {"type": "number"},
                    },
                    "required": ["name", "kind"],
                },
            },
        },
        "required": ["design_id", "campaign_id", "candidate_id"],
    },
)


# --- Read-only library projections (work unit T3) -------------------------
#
# THREE read tools over the published library. They are registered under the
# SAME `AUTHOR_STRATEGY` grant as the writer (see
# `build_strategy_library_tool_definitions`), so an `audit_readonly` server
# cannot represent them at all.
#
# The confined MATERIALIZATION (work unit T4b, part 1) is defined further down
# this same section. It is NOT a projection -- it writes one file -- and it lives
# below these helpers only because it builds its request with the SAME typed
# builders the preview uses: a second argument parser would be a second
# contract, and the one a caller trusted would be whichever they happened to
# open.
#
# A MISSING ARGUMENT IS ANSWERED, NOT RAISED, and the asymmetry with
# `register_strategy_version` is deliberate rather than an inconsistency: a
# WRITE tool that names nothing has nothing to write and refuses with an error
# envelope, while a PROJECTION that names nothing has an honest answer -- "no
# such version", or a preview whose every criterion is `unknown`. A caller that
# asked to look something up gets a lookup result. A value that is PRESENT and
# malformed is still an error envelope, because that is a caller fault rather
# than an unanswered question.

_CONTEXT_MISSING = StrategyLibraryContextMissingError(
    "this server was constructed without a strategy library context, so no library "
    "projection is available; refusing instead of reading through an absent context"
)

_LIST_ARGUMENTS: tuple[str, ...] = ("library_strategy_id", "name")
_GET_ARGUMENTS: tuple[str, ...] = ("version_id", "library_strategy_id")
_PREVIEW_ARGUMENTS: tuple[str, ...] = (
    "version_id",
    "library_strategy_id",
    "expected_manifest_sha256",
    "symbol",
    "timeframe",
    "direction",
    "profile_id",
    "requested_capital",
    "requested_inputs",
    "evaluation_windows",
)

_READ_ACCEPTS = (
    "library/version identifiers, an expected manifest digest, and the proposed "
    "evaluation's symbol, timeframe, direction, profile, capital, inputs and window set"
)


def _not_found_result(message: str) -> list[types.TextContent]:
    """A lookup that found nothing: a truthful answer, not a fault."""
    return _text_result({"status": "not_found", "message": message})


def _preview_service(ctx: StrategyLibraryContext) -> StrategyLibraryPreviewService:
    """The read-only preview service, built from the session's OWN roots.

    Both roots are application state the composition root already selected for
    publication, so every criterion a request can reach measures exactly the
    artifacts and kernel the version was published and built against. No
    argument of any tool can name either one.
    """
    return StrategyLibraryPreviewService(
        ctx.conn,
        artifact_root=ctx.service.artifact_root,
        kernel_root=ctx.service.kernel_root,
        # The session service's own durable authority (T4b2a): a version this RUN
        # database never authored previews from its verified durable source.
        durable_authority=ctx.service.durable_authority,
    )


def _optional_mapping(arguments: Mapping[str, object], name: str) -> dict[str, object] | None:
    value = arguments.get(name)
    if value is None:
        return None
    if not isinstance(value, Mapping):
        raise StrategyLibraryPreviewContractError(
            f"{name} must be an object mapping input name to value"
        )
    return dict(value)


def _make_list_handler(
    current_session: Callable[[], StrategyLibraryContext | None],
) -> _StrategyLibraryToolHandler:
    def _handler(
        connection: MT5Connection, arguments: dict[str, object]
    ) -> list[types.TextContent]:
        del connection  # read-only: this adapter never touches the MT5 connection
        ctx = current_session()
        if ctx is None:
            return _error_result(_CONTEXT_MISSING)
        try:
            _require_keys(arguments, _LIST_ARGUMENTS, field="arguments")
            views = _preview_service(ctx).list_library()
        except _UnexpectedArgument as exc:
            return _unexpected_argument_result(exc.name, accepts=_READ_ACCEPTS)
        except StorageError as exc:
            return _error_result(exc)
        except OSError as exc:
            return _unreadable_filesystem_result(exc)
        except (UnicodeError, ValueError, TypeError, AttributeError) as exc:
            return _error_result(exc)
        selected = arguments.get("library_strategy_id")
        name = arguments.get("name")
        if "name" in arguments and not isinstance(name, str):  # an explicit null too
            return _error_result(
                StrategyLibraryPreviewContractError("name must be a string when supplied"))
        documents = [view.to_document() for view in views]
        if selected is not None:
            documents = [
                document
                for document in documents
                if document["library_strategy_id"] == selected
            ]
        if name is not None:
            # Lookup only: every exact match is a candidate, none is chosen.
            documents = [document for document in documents if document["name"] == name]
        return _text_result(
            {
                "status": "ok",
                "strategies": documents,
                "strategy_count": len(documents),
                "version_count": sum(
                    len(document["versions"]) for document in documents
                ),
            }
        )

    return _handler


def _make_get_handler(
    current_session: Callable[[], StrategyLibraryContext | None],
) -> _StrategyLibraryToolHandler:
    def _handler(
        connection: MT5Connection, arguments: dict[str, object]
    ) -> list[types.TextContent]:
        del connection
        ctx = current_session()
        if ctx is None:
            return _error_result(_CONTEXT_MISSING)
        try:
            _require_keys(arguments, _GET_ARGUMENTS, field="arguments")
            version_id = arguments.get("version_id")
            if version_id is None or not isinstance(version_id, str) or not version_id.strip():
                return _not_found_result(
                    "no library version was named, so there is no version to describe; pass "
                    "the exact version_id"
                )
            library_strategy_id = arguments.get("library_strategy_id")
            if library_strategy_id is not None and not isinstance(library_strategy_id, str):
                raise StrategyLibraryPreviewContractError(
                    "library_strategy_id must be a string when supplied"
                )
            detail = _preview_service(ctx).get_version(
                version_id, library_strategy_id=library_strategy_id
            )
        except StrategyLibraryPreviewNotFoundError as exc:
            return _not_found_result(str(exc))
        except _UnexpectedArgument as exc:
            return _unexpected_argument_result(exc.name, accepts=_READ_ACCEPTS)
        except StorageError as exc:
            return _error_result(exc)
        except OSError as exc:
            return _unreadable_filesystem_result(exc)
        except (UnicodeError, ValueError, TypeError, AttributeError) as exc:
            return _error_result(exc)
        return _text_result({"status": "ok", "version": detail.to_document()})

    return _handler


def _make_preview_handler(
    current_session: Callable[[], StrategyLibraryContext | None],
) -> _StrategyLibraryToolHandler:
    def _handler(
        connection: MT5Connection, arguments: dict[str, object]
    ) -> list[types.TextContent]:
        del connection
        ctx = current_session()
        if ctx is None:
            return _error_result(_CONTEXT_MISSING)
        try:
            _require_keys(arguments, _PREVIEW_ARGUMENTS, field="arguments")
            request = StrategyReuseRequest(
                version_id=_optional_text(arguments, "version_id"),
                library_strategy_id=_optional_text(arguments, "library_strategy_id"),
                expected_manifest_sha256=_optional_text(
                    arguments, "expected_manifest_sha256"
                ),
                symbol=_optional_text(arguments, "symbol"),
                timeframe=_optional_text(arguments, "timeframe"),
                direction=_optional_text(arguments, "direction"),
                profile_id=_optional_integer(arguments, "profile_id"),
                requested_capital=_optional_number(
                    arguments.get("requested_capital"), field="requested_capital"
                ),
                requested_inputs=_optional_mapping(arguments, "requested_inputs"),
                evaluation_windows=_optional_windows(arguments, "evaluation_windows"),
            )
            preview = _preview_service(ctx).preview_reuse(request)
        except StrategyLibraryPreviewNotFoundError as exc:
            return _not_found_result(str(exc))
        except _UnexpectedArgument as exc:
            return _unexpected_argument_result(exc.name, accepts=_READ_ACCEPTS)
        except StorageError as exc:
            return _error_result(exc)
        except OSError as exc:
            return _unreadable_filesystem_result(exc)
        except (UnicodeError, ValueError, TypeError, AttributeError) as exc:
            return _error_result(exc)
        payload = preview.to_document()
        # `status` carries the MCP envelope's vocabulary (the tool ran), while
        # `outcome` carries the preview's OWN three-valued verdict verbatim --
        # one key cannot serve both without a consumer misreading a
        # `compatible`/`incompatible`/`unknown` verdict as a tool failure.
        payload["status"] = "ok"
        payload["outcome"] = preview.status
        payload["preview"] = preview.to_document()
        return _text_result(payload)

    return _handler


# --- Confined materialization (work unit T4b, part 1) --------------------
#
# THE SECOND WRITE TOOL, and the only one in this adapter that writes BYTES.
# Everything it accepts is an IDENTIFIER or a DECLARED EVALUATION: the source is
# resolved server-side from the content-addressed managed store and re-hashed,
# the destination filename is derived from the target design's own immutable
# `strategy_id`, and the write goes through the native authoring confinement.
# The tool's own docstring carries the rest; what matters for a reader HERE is
# the shape of the contract -- a caller can state WHAT to reuse and WHICH design
# receives it, and can never state the source, a location, or a digest that is
# trusted instead of checked.

_MATERIALIZE_ARGUMENTS: tuple[str, ...] = (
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
)

_MATERIALIZE_ACCEPTS = (
    "one exact version with its expected manifest digest, the target design and the bound "
    "campaign, and the declared evaluation (symbol, timeframe, direction, profile, capital, "
    "effective inputs, required window set) -- never source text, source bytes, a trust-me "
    "digest, a compiled artifact, a filesystem path or a strategy MAGIC, which is resolved "
    "from the target's own native identity and reported rather than supplied"
)


def _materialization_service(
    ctx: StrategyLibraryContext,
) -> StrategyLibraryMaterializationService:
    """The confined materialization writer, built from the session's OWN roots.

    All three roots are application state the composition root already selected
    for publication, so the bytes that are verified are the bytes publication
    stored and the destination is the workspace the native authoring tools use.
    No argument of any tool can name one of them.
    """
    return StrategyLibraryMaterializationService(
        ctx.conn,
        artifact_root=ctx.service.artifact_root,
        workspace_root=ctx.service.workspace_root,
        kernel_root=ctx.service.kernel_root,
        # The session service's own durable authority (T4b2b): a version this RUN
        # database never authored materializes from its verified durable source.
        durable_authority=ctx.service.durable_authority,
    )


def _make_materialize_handler(
    current_session: Callable[[], StrategyLibraryContext | None],
) -> _StrategyLibraryToolHandler:
    def _handler(
        connection: MT5Connection, arguments: dict[str, object]
    ) -> list[types.TextContent]:
        del connection  # this adapter never touches the MT5 connection
        ctx = current_session()
        if ctx is None:
            return _error_result(_CONTEXT_MISSING)
        try:
            # PRESENCE first, then the extra-key refusal, then the two binding
            # checks -- all of them BEFORE the service resolves a version or
            # writes a byte, so a malformed or cross-campaign call never reaches
            # the artifact store.
            _require_arguments(arguments, _MATERIALIZE_ARGUMENTS)
            _require_keys(arguments, _MATERIALIZE_ARGUMENTS, field="arguments")
            ctx.campaign.require_public_id(arguments["campaign_id"])
            require_bound_design(ctx.conn, ctx.campaign, arguments["design_id"])
            request = StrategyMaterializationRequest(
                reuse=StrategyReuseRequest(
                    version_id=_optional_text(arguments, "version_id"),
                    expected_manifest_sha256=_optional_text(
                        arguments, "expected_manifest_sha256"
                    ),
                    symbol=_optional_text(arguments, "symbol"),
                    timeframe=_optional_text(arguments, "timeframe"),
                    direction=_optional_text(arguments, "direction"),
                    profile_id=_optional_integer(arguments, "profile_id"),
                    requested_capital=_optional_number(
                        arguments.get("requested_capital"), field="requested_capital"
                    ),
                    requested_inputs=_optional_mapping(arguments, "requested_inputs"),
                    evaluation_windows=_optional_windows(arguments, "evaluation_windows"),
                ),
                design_id=_optional_text(arguments, "design_id"),
                campaign_id=_optional_text(arguments, "campaign_id"),
            )
            result = _materialization_service(ctx).materialize(
                request, campaign_row_id=ctx.campaign.row_id, now_utc=ctx.now_fn()
            )
        except KeyError as exc:
            return _missing_argument_result(exc)
        except _UnexpectedArgument as exc:
            return _unexpected_argument_result(exc.name, accepts=_MATERIALIZE_ACCEPTS)
        except CampaignBindingError as exc:
            return _error_result(exc)
        except (
            StrategyLibraryMaterializationRefusedError,
            StrategyLibraryPreviewContractError,
        ) as exc:
            return _error_result(exc)
        except StorageError as exc:
            return _error_result(exc)
        except OSError as exc:
            return _unreadable_filesystem_result(exc)
        except (UnicodeError, ValueError, TypeError, AttributeError) as exc:
            return _error_result(exc)
        payload = result.to_document()
        # `status` carries the MCP envelope's vocabulary (the tool ran and a
        # version now sits in the target workspace); `outcome` names WHAT
        # happened, so a consumer never has to read a bare `ok` as a claim about
        # compatibility or qualification.
        payload["status"] = "ok"
        payload["outcome"] = "materialized"
        return _text_result(payload)

    return _handler


def _optional_integer(arguments: Mapping[str, object], name: str) -> int | None:
    value = arguments.get(name)
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int):
        raise StrategyLibraryPreviewContractError(f"{name} must be an integer")
    return value


def _optional_windows(arguments: Mapping[str, object], name: str) -> object | None:
    """The proposed evaluation's required window set, as a JSON-shaped list.

    Shape only: whether the entries are really `[start, end]` pairs of UTC
    timestamps is the TYPED request's contract, and duplicating that rule here
    would be a second implementation that could disagree with the one a service
    caller hits. A non-list value is refused here because a bare string would
    otherwise reach the type as a sequence of characters.
    """
    value = arguments.get(name)
    if value is None:
        return None
    if isinstance(value, (str, bytes)) or not isinstance(value, Sequence):
        raise StrategyLibraryPreviewContractError(
            f"{name} must be an array of [start_utc, end_utc] pairs"
        )
    return value


_LIST_VERSIONS_TOOL = types.Tool(
    name="list_strategy_versions",
    description=(
        "List the reusable strategy library: every library strategy with its immutable "
        "versions, each version's published contract, and every authorship still waiting for "
        "user-confirmed publication metadata. READ-ONLY: no version, campaign, request or job "
        "is created, and no terminal is touched. `checks` reports each native check's CURRENT "
        "state and `qualified` is true only when all of them reported passed -- an incomplete "
        "version is retained and listable while it stays non-eligible for reuse. No filesystem "
        "path is returned or accepted."
        + OK_CONTRACT_NOTE
    ),
    inputSchema={
        "type": "object",
        "properties": {
            "library_strategy_id": {
                "type": "string",
                "description": "Optional exact library strategy id to narrow the listing.",
            },
            "name": {
                "type": "string",
                "description": (
                    "Optional EXACT, case-sensitive display name. Every strategy with that "
                    "name is returned as a candidate; nothing is selected, and running one "
                    "still requires its exact version_id and manifest digest."
                ),
            },
        },
    },
)

_GET_VERSION_TOOL = types.Tool(
    name="get_strategy_version",
    description=(
        "Describe ONE immutable library version: its published supported-input contract, its "
        "pinned kernel dependency digests and version, every native check observation with its "
        "own context and subject digests, and the evaluations already linked to it. READ-ONLY. "
        "A version whose source, smoke or semantic evidence is missing is reported exactly that "
        "way -- nothing is inferred from a later pipeline state, and a successful mint is not "
        "technical qualification. An unknown version id is reported as status \"not_found\", "
        "not as an error."
        + OK_CONTRACT_NOTE
    ),
    inputSchema={
        "type": "object",
        "properties": {
            "version_id": {"type": "string"},
            "library_strategy_id": {
                "type": "string",
                "description": "Optional consistency check: the version must belong to it.",
            },
        },
        "required": ["version_id"],
    },
)

_PREVIEW_REUSE_TOOL = types.Tool(
    name="preview_strategy_reuse",
    description=(
        "PREVIEW a proposed reuse of one published version, READ-ONLY: no campaign, "
        "research request, workspace, job, terminal, OOS look or artifact is created, and no "
        "source is materialized. Every criterion reports compatible, incompatible or unknown, "
        "`outcome` carries that three-valued verdict while `status` stays the tool envelope, "
        "and `executable` is true only when every criterion is compatible AND the version is "
        "technically qualified -- an `unknown` criterion is never executable, and a missing "
        "native check blocks execution even on a compatible contract. The criteria consult the "
        "selected manifest digest, the retained source's integrity, the pinned kernel "
        "dependencies, the published supported-input contract, the version's own recorded "
        "timeframe, its DECLARED direction authority (the immutable design's declaration, "
        "cross-checked against the declaration the version's own evidence context recorded, "
        "and the native example verdicts the persisted semantic attestation holds for THAT "
        "design: a requested declared direction is compatible only when an example asserting "
        "it was actually VERIFIED, and an undeclared or unverified direction stays `unknown`), "
        "and the selected stored execution profile's "
        "capital, account currency and symbol volume contract -- that last one including "
        "the requested lot, which must sit ON the broker's volume grid: a lot off the step "
        "is refused rather than rounded, since a round up would change the approved size. "
        "The proposed evaluation's market (symbol and timeframe) and its required "
        "evaluation-window set are INPUTS, not filters: without them the profile criterion "
        "is `unknown` and nothing is executable. Supply no version and the "
        "answer is an all-unknown preview rather than an error. Paths are never accepted: the "
        "artifact and kernel roots are application state."
        + OK_CONTRACT_NOTE
    ),
    inputSchema={
        "type": "object",
        "properties": {
            "version_id": {"type": "string"},
            "library_strategy_id": {"type": "string"},
            "expected_manifest_sha256": {
                "type": "string",
                "description": (
                    "The immutable manifest digest the human confirmed. Omitting it leaves the "
                    "selection criterion `unknown` rather than assuming it matches."
                ),
            },
            "symbol": {"type": "string"},
            "timeframe": {"type": "string"},
            "direction": {"type": "string", "enum": ["LONG", "SHORT"]},
            "profile_id": {
                "type": "integer",
                "description": "A stored professional execution profile's row id.",
            },
            "requested_capital": {"type": "number"},
            "requested_inputs": {
                "type": "object",
                "description": (
                    "Inputs the proposed evaluation would configure, by published name; each "
                    "is checked against the version's contract kind and bounds."
                ),
            },
            "evaluation_windows": {
                "type": "array",
                "description": (
                    "The required evaluation windows of the proposed reuse, as "
                    "[start_utc, end_utc] pairs. The WHOLE set must be declared: the "
                    "selected profile is admitted only when its decisive dataset covers "
                    "exactly this set, so a subset is incompatible and an omitted set "
                    "leaves the scope unverified (never executable)."
                ),
                "items": {
                    "type": "array",
                    "items": {"type": "string"},
                    "minItems": 2,
                    "maxItems": 2,
                },
            },
        },
    },
)


_MATERIALIZE_VERSION_TOOL = types.Tool(
    name="materialize_strategy_version",
    description=(
        "MATERIALIZE one published library version's retained source into the target "
        "design's own workspace, so the EXISTING native pipeline can run over a strategy a "
        "human already reviewed instead of authoring it again. THIS WRITES A FILE: it is the "
        "only library tool that changes anything on disk, and it writes ONE `.mq5` into the "
        "target design's `Experts/` directory under the SAME confinement the native authoring "
        "tool uses. "
        "IT NEVER ACCEPTS SOURCE, A LOCATION OR A VERDICT. The bytes are resolved server-side "
        "from the content-addressed managed artifact store and re-hashed against the digest "
        "the version records; the destination FILENAME is derived from the target design's "
        "own immutable strategy id; no argument can name a path, a source, a digest to trust, "
        "a compiled artifact or a verdict. The version row and the blob are re-read BETWEEN "
        "the preview and the write, so a manifest or a blob that changed in that window fails "
        "closed rather than being materialized. "
        "THE COMPATIBILITY VERDICT IS RE-MEASURED AT THE MOMENT OF USE against a COMPLETE "
        "declaration -- version, expected manifest digest, market, timeframe, direction, "
        "profile, capital, effective inputs and the WHOLE required evaluation-window set -- "
        "and the call refuses before writing anything when any criterion is `unknown` or "
        "`incompatible`, or when any native check is not `passed`. A partial or omitted "
        "declaration does not preview as `unknown` here: it is REFUSED by name. "
        "THE TARGET MUST AGREE: the design must belong to the campaign this server is bound "
        "to, must still be DRAFTED, and must declare the requested symbol/timeframe and "
        "the EXACT direction set of the version's original design (not an expansion). "
        "THE TARGET MUST IMPLEMENT THE VERSION'S OWN IMMUTABLE INTENT: behaviour, signals, "
        "execution settings, risk mode, required capabilities and parameter signature are "
        "compared against the design the version was published from, and a differing target "
        "is refused -- the source is fixed, so only the declared MARKET SYMBOL may change on "
        "reuse. THE COMPLETE EFFECTIVE INPUT SET is compared, not only what the caller "
        "requested: the design's parameter defaults and its kernel-owned inputs must all be "
        "exposed by the version's published supported-input contract; a partial catalog "
        "contract is not executable, and every entry of the complete contract must be "
        "contract must be resolvable from the target design, and each value must fit the "
        "contract's declared kind and bounds -- an omission on either side is refused rather "
        "than ignored. "
        "AN EXISTING SOURCE IS NEVER OVERWRITTEN: a destination already holding DIFFERENT "
        "bytes is refused, and a retry whose destination already holds the EXACT retained "
        "bytes is a verified no-op that reports the same result without rewriting. "
        "The result carries an explicit `source_label` stating that this is a SAME-LOGIC "
        "reuse: the version's own observation covers only its market and timeframe, never "
        "cross-market profitability, approval or general support. "
        "IT ALSO PROVISIONS THE TARGET'S OWN NATIVE STRATEGY IDENTITY, and reports it as "
        "`target_strategy_id`/`target_strategy_version`/`target_magic_number` plus the "
        "`evaluation_link_id` that records the reuse: the target design's `strategies` row "
        "and its globally unique magic are resolved through the EXISTING identity-allocation "
        "rule and every later dispatch of that candidate must run under them, instead of the "
        "retained source's own compiled default. THIS TOOL ACCEPTS NO MAGIC ARGUMENT -- a "
        "caller cannot supply, prefer or override one -- and the magic is deliberately NOT "
        "part of the version's published supported-input contract, which is immutable and "
        "belongs to the source rather than to the target."
        "WHAT IT DOES NOT DO: no compiled `.ex5` and no compile receipt are copied -- the "
        "target compiles its OWN binary from these bytes -- no campaign/request/job is "
        "created, no terminal is touched, no tester is dispatched and no out-of-sample look "
        "is spent. The evaluation link it records carries NO native result: "
        "`native_result_reference` stays empty because this target has not been evaluated "
        "yet. The reply carries identifiers, the bare filename, the target's own native "
        "identity, the byte count and the digests of the bytes written, and never the source "
        "or a filesystem path."
        + OK_CONTRACT_NOTE
    ),
    inputSchema={
        "type": "object",
        "properties": {
            "version_id": {
                "type": "string",
                "description": "The exact immutable library version to materialize.",
            },
            "expected_manifest_sha256": {
                "type": "string",
                "description": (
                    "The immutable manifest digest a human confirmed. REQUIRED here, unlike "
                    "the preview: an unpinned selection is `unknown`, and nothing unknown may "
                    "be written."
                ),
            },
            "design_id": {
                "type": "string",
                "description": (
                    "The target DRAFTED design that receives the source. It must belong to "
                    "the campaign this server is bound to, and its own declaration must match "
                    "the evaluation below."
                ),
            },
            "campaign_id": {
                "type": "string",
                "description": (
                    "The campaign's PUBLIC text id. MUST name the campaign this server was "
                    "launched with (--campaign-id)."
                ),
            },
            "symbol": {"type": "string", "description": "The evaluation's symbol."},
            "timeframe": {"type": "string", "description": "The evaluation's timeframe."},
            "direction": {"type": "string", "enum": ["LONG", "SHORT"]},
            "profile_id": {
                "type": "integer",
                "description": "A stored professional execution profile's row id.",
            },
            "requested_capital": {"type": "number"},
            "requested_inputs": {
                "type": "object",
                "description": (
                    "The EFFECTIVE inputs the reused evaluation configures, by published "
                    "name. Each is checked against the version's published contract AND "
                    "against the target design's own declared parameters."
                ),
            },
            "evaluation_windows": {
                "type": "array",
                "description": (
                    "The WHOLE required evaluation-window set of the proposed reuse, as "
                    "[start_utc, end_utc] pairs. A subset is incompatible and nothing may be "
                    "materialized under an unverified scope."
                ),
                "items": {
                    "type": "array",
                    "items": {"type": "string"},
                    "minItems": 2,
                    "maxItems": 2,
                },
            },
        },
        "required": [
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
        ],
    },
)


def build_strategy_library_tool_definitions(
    ctx: StrategyLibraryContext | Callable[[], StrategyLibraryContext | None],
) -> tuple[_StrategyLibraryToolDefinition, ...]:
    """Build the library tool definitions for one MCP server.

    Registered by `rtb.mcp.server` under `Capability.AUTHOR_STRATEGY` -- see
    that module's `strategy_library_context` seam. The resolver is called per
    dispatch, so an open session that switches campaign through its own
    `bind_campaign` tool immediately publishes against the NEW campaign.

    FIVE tools: two WRITERS (`register_strategy_version` and the confined
    `materialize_strategy_version`) and three READ-ONLY projections. All five ride
    the same capability: listing, reading, previewing and CONFINES MATERIALIZING
    retained strategy material is part of the same "the assistant may work with
    retained strategy material" authority, so this adapter adds no capability
    member and no permission surface. An `audit_readonly` server is not granted
    `AUTHOR_STRATEGY`, so it never constructs any of them -- which is the required
    direction: System B's read-only audit mode does not acquire a research catalog
    by inference.
    """
    current_session = ctx if callable(ctx) else lambda: ctx
    return (
        _StrategyLibraryToolDefinition(
            tool=_REGISTER_VERSION_TOOL,
            handler=_map_database_error(_make_register_handler(current_session)),
        ),
        _StrategyLibraryToolDefinition(
            tool=_MATERIALIZE_VERSION_TOOL,
            handler=_map_database_error(_make_materialize_handler(current_session)),
        ),
        _StrategyLibraryToolDefinition(
            tool=_LIST_VERSIONS_TOOL,
            handler=_map_database_error(_make_list_handler(current_session)),
        ),
        _StrategyLibraryToolDefinition(
            tool=_GET_VERSION_TOOL,
            handler=_map_database_error(_make_get_handler(current_session)),
        ),
        _StrategyLibraryToolDefinition(
            tool=_PREVIEW_REUSE_TOOL,
            handler=_map_database_error(_make_preview_handler(current_session)),
        ),
    )
