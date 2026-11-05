"""Append-only historical FX conversion evidence (T2 / FX2, migration 096).

The exact-close valuation (`rtb.robustness.conversion`) needs, for each
evaluated Monte Carlo input, the quote in effect at every trade close. Those
closes exist only after the backtest has run, so evidence is stored as one
immutable, digest-identified BATCH per evaluated input -- never a campaign-wide
quote set frozen in advance and never a raw tick window:

- `record_evidence` receives the batch together with the evaluated input (the
  candidate and the backtest whose deals Monte Carlo resamples). It validates the
  batch with the FX1 rules, binds it to the campaign's captured profile, derives
  the evaluated closes itself from the native deals and the profile's broker
  clock, and requires the batch to be COMPACT: every close is answered and every
  stored quote is the one selected for at least one close. Only then does it
  write the evidence row and the binding, together. Native ownership
  (`candidate_backtests`) and the campaign/profile relation
  (`campaign_execution_profiles`) are checked here and again by SQL triggers.
  Recording the same batch again returns the original rows; other provenance for
  the same digest, or other evidence for an already bound input, is refused.
- `conversion_capture_target` is the read-only view a capture needs (T2 /
  FX4b): the same ownership and profile checks, the closes from the same
  `_closes` derivation, the profile's observed route and its terminal identity.
  It writes nothing and never contacts a terminal.
- When the profile carries an observed FX4a route, the batch must resolve to
  exactly that route; a profile without the optional field keeps the FX2 rule.
- `load_bound_evidence` repeats every check (digest, both signatures, ownership,
  profile relation, closes recomputed from the deals and compared first,
  compactness) and returns the `ConversionEvidence` for
  `extract_pnl_series(cost_conversion=...)`, or `None` when nothing is bound, so
  callers keep the FX1 refusal.

Two signatures (the program evidence authority) cover durable identities, never
local row numbers. The evidence attestation signs the evidence digest, the
profile sha256 and the provenance. The input binding signs the profile sha256,
the public campaign and candidate ids, the backtest run hash, the closes digest
and the evidence digest. So a binding copied into another database does not
authenticate a DIFFERENT input there. The digest proves integrity and the
signatures that this program recorded the rows; neither proves genuine broker
data, which only the later capture may sign. Same-currency profiles never write
or read these tables.

Transactions: the two inserts form one unit inside a savepoint. On the sanctioned
autocommit connection (`db.connect`, `isolation_level=None`) with no outer
transaction, that savepoint is outermost and its release COMMITS the unit on
success, as every other repository write commits on that connection. Inside an
explicit outer `db.transaction(conn)` or `BEGIN`, the release keeps the outer
transaction open and the caller's rollback undoes both rows. A failure rolls the
unit back either way, leaving no partial row.
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime

from rtb.analytics.pairing import pair_deals
from rtb.broker_clock import broker_local_to_utc
from rtb.robustness.conversion import (
    ConversionEvidence,
    ConversionEvidenceError,
    RouteInstrument,
    conversion_evidence_sha256,
    parse_conversion_evidence,
    parse_route_capability,
    resolve_conversion_route,
    utc_text,
)
from rtb.robustness.costs import CostCoverageError, CostFacts, cost_facts_from_profile
from rtb.storage.campaigns import ExecutionProfileRepository
from rtb.storage.evidence import EvidenceAuthority
from rtb.storage.repositories import DealRepository

__all__ = [
    "ConversionCaptureTarget",
    "CostConversionEvidenceError",
    "StoredConversionEvidence",
    "conversion_capture_target",
    "load_bound_evidence",
    "recorded_provenance",
    "record_evidence",
]

_EVIDENCE_KIND = "rtb.cost_conversion_evidence/v1"
_BINDING_KIND = "rtb.cost_conversion_binding/v1"


class CostConversionEvidenceError(CostCoverageError):
    """Stored conversion evidence is missing, inconsistent or unauthenticated.

    A coverage refusal (a `CostCoverageError`), never a strategy verdict."""


@dataclass(frozen=True, slots=True)
class StoredConversionEvidence:
    """One recorded batch and the evaluated input it is bound to."""

    evidence_id: int
    binding_id: int
    evidence_sha256: str
    candidate_id: int
    backtest_id: int
    closes: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class _EvaluatedInput:
    """The durable identity of one evaluated Monte Carlo input."""

    campaign_public_id: str
    candidate_public_id: str
    backtest_run_hash: str
    profile_id: int
    profile_sha256: str
    facts: CostFacts
    clock: object
    route: tuple[RouteInstrument, ...] | None
    profile: object


@dataclass(frozen=True, slots=True)
class ConversionCaptureTarget:
    """What an exact-close capture needs for one evaluated input (read-only).

    `closes` are the canonical UTC closes `record_evidence` will require;
    `route` is the profile's observed FX4a route (`None` for a profile without
    it); `expected_identity` is the bound profile's account currency, broker
    company, data server and terminal build, for the capture to compare with
    what it freshly observes."""

    campaign_public_id: str
    candidate_public_id: str
    profile_sha256: str
    account_currency: str
    profit_currency: str
    profile_symbol: str
    route: tuple[RouteInstrument, ...] | None
    closes: tuple[str, ...]
    expected_identity: dict[str, object]
    server_clock: str
    """The bound profile's `BrokerClock.reference()`: MT5 tick history's wall time."""


def _compact(value: object) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False,
                      allow_nan=False)


def _evidence_payload(evidence_sha256: str, profile_sha256: str, provenance_json: str) -> bytes:
    return _compact({"kind": _EVIDENCE_KIND, "evidence_sha256": evidence_sha256,
                     "profile_sha256": profile_sha256,
                     "provenance": json.loads(provenance_json)}).encode()


def _binding_payload(identity: _EvaluatedInput, evidence_sha256: str, closes_sha256: str) -> bytes:
    return _compact({"kind": _BINDING_KIND, "campaign_id": identity.campaign_public_id,
                     "candidate_id": identity.candidate_public_id,
                     "backtest_run_hash": identity.backtest_run_hash,
                     "profile_sha256": identity.profile_sha256,
                     "evidence_sha256": evidence_sha256,
                     "closes_sha256": closes_sha256}).encode()


def _provenance_json(provenance: object) -> str:
    if not isinstance(provenance, Mapping) or not provenance:
        raise CostConversionEvidenceError(
            "conversion evidence provenance must be a non-empty object"
        )
    for key, value in provenance.items():
        if not isinstance(key, str) or not key.strip():
            raise CostConversionEvidenceError(f"provenance key {key!r} is not text")
        if isinstance(value, bool) or not (
            (isinstance(value, str) and value.strip() == value and value)
            or isinstance(value, int)
        ):
            raise CostConversionEvidenceError(
                f"provenance {key!r} must be canonical non-empty text or an integer"
            )
    return _compact(dict(provenance))


def _evaluated_input(conn: sqlite3.Connection, candidate_id: int,
                     backtest_id: int) -> _EvaluatedInput:
    """Native ownership, the campaign's bound profile and the durable identities."""
    owned = conn.execute(
        "SELECT c.candidate_id, k.campaign_id, k.id, b.run_hash FROM candidate_backtests AS cb "
        "JOIN candidates AS c ON c.id = cb.candidate_id "
        "JOIN campaigns AS k ON k.id = c.campaign_id "
        "JOIN backtests AS b ON b.id = cb.backtest_id "
        "WHERE cb.candidate_id = ? AND cb.backtest_id = ?",
        (candidate_id, backtest_id),
    ).fetchone()
    if owned is None:
        raise CostConversionEvidenceError(
            f"candidate {candidate_id} does not own backtest {backtest_id}"
        )
    candidate_public, campaign_public, campaign_row, run_hash = owned
    profiles = ExecutionProfileRepository(conn)
    profile_id = profiles.project_for_campaign(campaign_row).profile_id
    if profile_id is None:
        raise CostConversionEvidenceError(
            f"campaign {campaign_public!r} has no bound execution profile"
        )
    try:
        projection = profiles.runtime_projection(profile_id)
    except (KeyError, TypeError, ValueError) as exc:
        raise CostConversionEvidenceError(
            f"execution profile {profile_id!r} is unreadable: {exc}"
        ) from exc
    facts = cost_facts_from_profile(
        projection.runtime_profile,
        profile_sha256=projection.campaign_profile_sha256,
        allow_currency_conversion=True,
    )
    if facts.currency_profit == facts.account_currency:
        raise CostConversionEvidenceError(
            "the profile's profit and account currencies are the same; no conversion "
            "evidence applies"
        )
    raw_route = getattr(projection.runtime_profile, "currency_conversion_route", None)
    try:
        route = None if raw_route is None else parse_route_capability(
            [dict(leg) for leg in raw_route]
        )
    except (ConversionEvidenceError, TypeError, ValueError) as exc:
        raise CostConversionEvidenceError(
            f"execution profile {profile_id!r} conversion route is unreadable: {exc}"
        ) from exc
    return _EvaluatedInput(campaign_public, candidate_public, run_hash, profile_id,
                           projection.campaign_profile_sha256, facts,
                           projection.runtime_profile.clock, route,
                           projection.runtime_profile)


def _require_profile_binding(evidence: ConversionEvidence, identity: _EvaluatedInput) -> None:
    facts = identity.facts
    expected = (facts.profile_sha256, facts.account_currency, facts.currency_profit, facts.symbol)
    actual = (evidence.profile_sha256, evidence.account_currency, evidence.profit_currency,
              evidence.profile_symbol)
    if actual != expected:
        raise CostConversionEvidenceError(
            f"the conversion evidence states profile/account/profit/symbol {actual!r}, "
            f"but the candidate campaign's execution profile is {expected!r}"
        )


def _closes(conn: sqlite3.Connection, backtest_id: int, identity: _EvaluatedInput) -> tuple:
    pairing = pair_deals(DealRepository(conn).list_for_backtest(backtest_id))
    if not pairing.pairing_ok or not pairing.trades:
        raise CostConversionEvidenceError(
            f"backtest {backtest_id} has no complete paired trades to convert"
        )
    try:
        return tuple(sorted({
            utc_text(broker_local_to_utc(trade.exit_time, identity.clock))
            for trade in pairing.trades
        }))
    except ValueError as exc:
        raise CostConversionEvidenceError(f"backtest {backtest_id} closes: {exc}") from exc


def _require_compact_coverage(evidence: ConversionEvidence, identity: _EvaluatedInput,
                              closes: tuple[str, ...]) -> None:
    """Every close answered, and every stored quote selected for some close."""
    try:
        route = resolve_conversion_route(
            evidence, preferred_suffix=identity.facts.symbol_suffix
        )
        if identity.route is not None and tuple(
            leg.instrument for leg in route.legs
        ) != identity.route:
            raise CostConversionEvidenceError(
                "the conversion evidence route differs from the execution profile's "
                "observed conversion route"
            )
        valid_closes = {datetime.fromisoformat(value[:-1]).replace(tzinfo=UTC) for value in closes}
        route_symbols = {leg.symbol for leg in route.legs}
        for symbol, entries in (evidence.session_gap_closes or {}).items():
            if symbol not in route_symbols or not set(entries) <= valid_closes:
                raise CostConversionEvidenceError(
                    "session-gap close is not an evaluated route close")
        selected: set[tuple[str, datetime]] = set()
        for close in closes:
            instant = datetime.fromisoformat(close[:-1]).replace(tzinfo=UTC)
            for leg in route.legs:
                selected.add((leg.symbol, evidence.quote_at_or_before(leg.symbol, instant).time))
    except ConversionEvidenceError as exc:
        raise CostCoverageError(str(exc)) from exc
    unused = sorted(
        f"{symbol}@{utc_text(quote.time)}"
        for symbol, quotes in evidence.quotes.items() for quote in quotes
        if (symbol, quote.time) not in selected
    )
    if unused:
        raise CostConversionEvidenceError(
            f"the batch holds quotes no evaluated close selects ({unused[:5]!r}...); only the "
            "selected quotes are kept"
        )


def conversion_capture_target(
    conn: sqlite3.Connection, *, candidate_id: int, backtest_id: int
) -> ConversionCaptureTarget:
    """The read-only capture view of one evaluated input (same checks as recording)."""
    identity = _evaluated_input(conn, candidate_id, backtest_id)
    profile = identity.profile
    return ConversionCaptureTarget(
        campaign_public_id=identity.campaign_public_id,
        candidate_public_id=identity.candidate_public_id,
        profile_sha256=identity.profile_sha256,
        account_currency=identity.facts.account_currency,
        profit_currency=identity.facts.currency_profit,
        profile_symbol=identity.facts.symbol,
        route=identity.route,
        closes=_closes(conn, backtest_id, identity),
        expected_identity={
            "account_currency": identity.facts.account_currency,
            "broker": getattr(profile, "broker", None),
            "data_server": getattr(profile, "data_server", None),
            "terminal_build": getattr(profile, "terminal_build", None),
        },
        server_clock=identity.clock.reference(),
    )


def recorded_provenance(
    conn: sqlite3.Connection, document: Mapping[str, object]
) -> dict[str, object] | None:
    """The provenance already recorded for this exact evidence document, if any.

    Identical quotes for one profile have one digest and one evidence row. A
    later capture of the same document binds to that row with its original
    provenance (`record_evidence` still verifies its signature), so equivalent
    evaluations never collide on a fresher observation time."""
    row = conn.execute(
        "SELECT provenance_json FROM cost_conversion_evidence WHERE evidence_sha256 = ?",
        (conversion_evidence_sha256(document),),
    ).fetchone()
    return None if row is None else json.loads(row[0])


def record_evidence(
    conn: sqlite3.Connection,
    *,
    candidate_id: int,
    backtest_id: int,
    document: Mapping[str, object],
    provenance: Mapping[str, object],
    authority: EvidenceAuthority,
    recorded_at_utc: str,
) -> StoredConversionEvidence:
    """Store one compact batch bound to one evaluated input (idempotent, write-once)."""
    provenance_json = _provenance_json(provenance)
    digest = conversion_evidence_sha256(document)
    evidence = parse_conversion_evidence(document, expected_sha256=digest)
    identity = _evaluated_input(conn, candidate_id, backtest_id)
    _require_profile_binding(evidence, identity)
    closes = _closes(conn, backtest_id, identity)
    _require_compact_coverage(evidence, identity, closes)
    document_json = _compact(dict(document))
    if hashlib.sha256(document_json.encode("utf-8")).hexdigest() != digest:
        raise CostConversionEvidenceError("the stored evidence text does not hash to its digest")
    closes_json = _compact(list(closes))
    closes_sha256 = hashlib.sha256(closes_json.encode("utf-8")).hexdigest()

    stored = conn.execute(
        "SELECT id, profile_id, provenance_json, authority_signature "
        "FROM cost_conversion_evidence WHERE evidence_sha256 = ?",
        (digest,),
    ).fetchone()
    if stored is not None:
        evidence_id, row_profile, row_provenance, signature = stored
        if row_profile != identity.profile_id or row_provenance != provenance_json:
            raise CostConversionEvidenceError(
                f"evidence {digest} is already recorded with other provenance or profile; "
                "the original row is kept"
            )
        if not authority.verify(
            _evidence_payload(digest, identity.profile_sha256, row_provenance), signature
        ):
            raise CostConversionEvidenceError(f"evidence {digest} signature does not verify")
    bound = conn.execute(
        "SELECT b.id, e.evidence_sha256, b.closes_sha256, b.authority_signature "
        "FROM cost_conversion_evidence_bindings AS b "
        "JOIN cost_conversion_evidence AS e ON e.id = b.evidence_id "
        "WHERE b.candidate_id = ? AND b.backtest_id = ?",
        (candidate_id, backtest_id),
    ).fetchone()
    binding_payload = _binding_payload(identity, digest, closes_sha256)
    if bound is not None:
        binding_id, bound_digest, bound_closes, signature = bound
        if bound_digest != digest or bound_closes != closes_sha256:
            raise CostConversionEvidenceError(
                f"candidate {candidate_id} backtest {backtest_id} is already bound to other "
                "conversion evidence; a binding is never replaced"
            )
        if not authority.verify(binding_payload, signature):
            raise CostConversionEvidenceError("the existing binding signature does not verify")
        return StoredConversionEvidence(stored[0], binding_id, digest, candidate_id,
                                        backtest_id, closes)

    conn.execute("SAVEPOINT cost_conversion_evidence")
    try:
        if stored is None:
            evidence_id = int(conn.execute(
                "INSERT INTO cost_conversion_evidence (evidence_sha256, profile_id, "
                "profile_sha256, account_currency, profit_currency, profile_symbol, "
                "window_from_utc, window_to_utc, document_json, provenance_json, "
                "authority_signature, recorded_at_utc) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                (digest, identity.profile_id, evidence.profile_sha256,
                 evidence.account_currency, evidence.profit_currency, evidence.profile_symbol,
                 document["window_from_utc"], document["window_to_utc"], document_json,
                 provenance_json,
                 authority.sign(_evidence_payload(digest, identity.profile_sha256,
                                                  provenance_json)),
                 recorded_at_utc),
            ).lastrowid)
        else:
            evidence_id = stored[0]
        binding_id = int(conn.execute(
            "INSERT INTO cost_conversion_evidence_bindings (candidate_id, backtest_id, "
            "evidence_id, closes_json, closes_sha256, authority_signature, recorded_at_utc) "
            "VALUES (?,?,?,?,?,?,?)",
            (candidate_id, backtest_id, evidence_id, closes_json, closes_sha256,
             authority.sign(binding_payload), recorded_at_utc),
        ).lastrowid)
    except BaseException:
        conn.execute("ROLLBACK TO SAVEPOINT cost_conversion_evidence")
        conn.execute("RELEASE SAVEPOINT cost_conversion_evidence")
        raise
    conn.execute("RELEASE SAVEPOINT cost_conversion_evidence")
    return StoredConversionEvidence(evidence_id, binding_id, digest, candidate_id,
                                    backtest_id, closes)


def load_bound_evidence(
    conn: sqlite3.Connection,
    *,
    candidate_id: int,
    backtest_id: int,
    authority: EvidenceAuthority,
) -> ConversionEvidence | None:
    """The authenticated batch bound to this evaluated input, or `None` if unbound."""
    row = conn.execute(
        "SELECT e.evidence_sha256, e.profile_id, e.document_json, e.provenance_json, "
        "e.authority_signature, b.closes_json, b.closes_sha256, b.authority_signature "
        "FROM cost_conversion_evidence_bindings AS b "
        "JOIN cost_conversion_evidence AS e ON e.id = b.evidence_id "
        "WHERE b.candidate_id = ? AND b.backtest_id = ?",
        (candidate_id, backtest_id),
    ).fetchone()
    if row is None:
        return None
    (digest, profile_id, document_json, provenance_json, evidence_signature, closes_json,
     closes_sha256, binding_signature) = row
    identity = _evaluated_input(conn, candidate_id, backtest_id)
    if profile_id != identity.profile_id:
        raise CostConversionEvidenceError(
            "the bound evidence profile is not the candidate campaign's bound profile"
        )
    if not authority.verify(
        _evidence_payload(digest, identity.profile_sha256, provenance_json), evidence_signature
    ):
        raise CostConversionEvidenceError(f"evidence {digest} signature does not verify")
    if not authority.verify(_binding_payload(identity, digest, closes_sha256), binding_signature):
        raise CostConversionEvidenceError(
            "the conversion evidence binding signature does not verify for this input"
        )
    evidence = parse_conversion_evidence(json.loads(document_json), expected_sha256=digest)
    _require_profile_binding(evidence, identity)
    closes = _closes(conn, backtest_id, identity)
    if _compact(list(closes)) != closes_json:
        raise CostConversionEvidenceError(
            "the backtest's closes no longer match the closes the evidence was bound to"
        )
    _require_compact_coverage(evidence, identity, closes)
    return evidence
