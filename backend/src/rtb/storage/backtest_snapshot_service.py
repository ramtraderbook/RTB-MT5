"""Build-side composition of one retained snapshot extension.

The driver owns no persistence logic and the storage layer owns no parsing: this
module is the single seam that turns ONE dispatch's real native bytes plus the
report the tester seam returned into the typed payloads
`rtb.storage.backtest_snapshots` validates and stores inside the ingestion
transaction.

The correspondence check is the reason this seam exists rather than a helper on
the builder. A `parse_report_fn` double, or a stale file left beside a fresh
report, would otherwise let the retained bytes and the persisted run describe two
different measurements while every individual artefact still validates. So the
raw bytes are parsed here and compared with the report being ingested; a
disagreement REFUSES the extension instead of silently skipping it, and the run's
honest state is preserved because nothing has been written yet.

The module owns one more thing the two professional roles need and the initial
full-window role got for free: the RESOLUTION of a decisive attempt's own raw
bytes. The initial run reads the file its own dispatch just wrote; a selected or
final attempt is retained later, from a run whose report file may already be gone,
and its bytes therefore have to be found again -- first in this drive's fresh-only
capture, then in the extension the database already retains, and only then at the
program-owned path. `read_native_report_bytes()` is that last step, and it
distinguishes ABSENT from CORRUPT: a missing file is an honest legacy absence,
while a file that exists and is not this attempt's own report REFUSES.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from rtb.backtest_snapshot import build_snapshot
from rtb.backtest_snapshot_analysis import build_rich_analysis
from rtb.backtest_snapshot_contract import RunContext, SnapshotIdentity
from rtb.native_report import _decode_report_bytes, _parse_html_rows, parse_report_bytes
from rtb.report_errors import ReportParseError
from rtb.reporting.costs import CostModel
from rtb.reporting.integrity import OrphanPolicy
from rtb.storage.backtest_snapshots import SnapshotEvidenceError, SnapshotWrite
from rtb.tester.report import BacktestReport

__all__ = [
    "FreshProfessionalReportCapture",
    "RetainedReportBytes",
    "build_snapshot_write",
    "read_native_report_bytes",
    "verify_retained_report_bytes",
]


def build_snapshot_write(
    raw: bytes,
    report: BacktestReport,
    *,
    identity: SnapshotIdentity,
    run_identity: object,
    created_at: datetime,
    evidence_locator: str,
    context: RunContext | None = None,
    declared_cost_model: CostModel | None = None,
    orphan_policy: OrphanPolicy | None = None,
) -> SnapshotWrite:
    """Build the validated extension bundle for ONE run, or refuse.

    `raw` are the exact native bytes the run produced; `report` is the parsed
    report the ingestion seam will persist. They must describe the same
    measurement, and this function proves it rather than assuming it.

    `run_identity` is the `rtb.reporting.models.RunIdentity` of this dispatch
    (duck-typed): its measured window is what the exposure fractions divide by and
    its declared window is what the provenance section records.

    `orphan_policy` is the caller's existing declared-maximum-hold policy when it
    has one, forwarded unchanged to the shared analyzer. It is optional: with no
    declared bound the analyzer's own robust fallback decides, and a sample it
    refuses is reported unavailable rather than as zero orphans.
    """
    if not raw:
        raise SnapshotEvidenceError("no native report bytes were retained for this run")
    parsed = parse_report_bytes(raw)
    if parsed != report:
        raise SnapshotEvidenceError(
            "the retained native bytes do not parse to the report being ingested"
        )
    snapshot = build_snapshot(
        raw, identity=identity, created_at=created_at, evidence_locator=evidence_locator,
        context=context,
    )
    rich = build_rich_analysis(
        parsed, snapshot=snapshot, identity=run_identity,
        declared_cost_model=declared_cost_model, orphan_policy=orphan_policy,
    )
    return SnapshotWrite(
        snapshot_json=snapshot.to_json(),
        rich_json=rich.to_json(),
        raw_report=raw,
        candidate_id=identity.candidate_id,
    )


# The tester input the instrumented kernel records on every decisive run. MT5
# prints an Expert's inputs in the report's own settings table, so a report whose
# settings name a DIFFERENT attempt is that attempt's report whatever its bytes
# hash to. The marker is read when it is PRESENT and never demanded when it is
# absent: a captured native report that predates the instrumented kernel carries no
# such row, and refusing those would refuse real evidence.
_ATTESTED_ATTEMPT_INPUT = "InpAttestationAttemptId="


@dataclass(frozen=True, slots=True)
class RetainedReportBytes:
    """The exact native bytes of one run, with the locator they were read from.

    `locator` is a program-owned path, kept as the provenance of the persisted
    extension rather than re-derived later: it is part of the extension's content
    digest, and deriving it twice is how two writers end up disagreeing.
    """

    raw: bytes
    locator: str


def _attested_attempt_markers(raw: bytes, *, path: object) -> tuple[str, ...]:
    """Every attempt identity this report's own inputs name, in report order."""
    rows = _parse_html_rows(_decode_report_bytes(raw, path=path), path=path)
    return tuple(
        cell[len(_ATTESTED_ATTEMPT_INPUT):]
        for row in rows
        for cell in row
        if cell.startswith(_ATTESTED_ATTEMPT_INPUT)
    )


def verify_retained_report_bytes(
    raw: bytes,
    *,
    report: BacktestReport,
    expected_sha256: str | None,
    attempt_id: str | None = None,
    locator: str,
) -> RetainedReportBytes:
    """Refuse `raw` unless it is exactly the authenticated run's own report.

    Three independent conditions, each closing a different substitution:

    * the bytes must hash to the digest the authenticated receipt attests, so a
      tampered report, or another run's report, is refused;
    * every attestation marker the report itself carries must name THIS attempt, so
      a report produced for a different attempt is refused even when it was
      published under this one;
    * the bytes must parse to the very report being ingested, so a report that is
      merely similar is refused rather than quietly described by another run's
      metrics -- the same correspondence rule `build_snapshot_write()` enforces.

    A digest is REQUIRED. `None` is not a weaker attestation to tolerate: a receipt
    that attests no report digest cannot authorize retaining one.
    """
    if not raw:
        raise SnapshotEvidenceError(f"the report at {locator} is empty")
    if not isinstance(expected_sha256, str) or not expected_sha256:
        raise SnapshotEvidenceError(
            f"the run whose report is at {locator} attests no report digest"
        )
    digest = hashlib.sha256(raw).hexdigest()
    if digest != expected_sha256:
        raise SnapshotEvidenceError(
            f"the report at {locator} does not match the digest the run attests"
        )
    try:
        markers = _attested_attempt_markers(raw, path=locator)
    except (ReportParseError, ValueError, TypeError, IndexError) as error:
        raise SnapshotEvidenceError(
            f"the report at {locator} is not a readable native report"
        ) from error
    foreign = tuple(marker for marker in markers if marker != attempt_id)
    if foreign:
        raise SnapshotEvidenceError(
            f"the report at {locator} names a different attestation attempt"
        )
    try:
        parsed = parse_report_bytes(raw)
    except (ReportParseError, ValueError, TypeError) as error:
        raise SnapshotEvidenceError(
            f"the report at {locator} is not a readable native report"
        ) from error
    if parsed != report:
        raise SnapshotEvidenceError(
            f"the report at {locator} does not describe the run it would be retained for"
        )
    return RetainedReportBytes(raw=raw, locator=locator)


def read_native_report_bytes(
    report_path: str | Path,
    *,
    report: BacktestReport,
    expected_sha256: str | None,
    attempt_id: str | None = None,
) -> RetainedReportBytes | None:
    """Read ONE program-owned report path, or report it ABSENT.

    `None` means exactly one thing: the path does not exist, so this run kept no
    report file this build can find. Everything else REFUSES -- an unreadable,
    empty or unauthenticated file is a real evidence defect, and reading it as an
    absent report is how a corrupted run would be laundered into a legacy one.
    """
    path = Path(report_path)
    if not path.is_file():
        return None
    try:
        raw = path.read_bytes()
    except OSError as error:
        raise SnapshotEvidenceError(f"the report at {path} could not be read") from error
    return verify_retained_report_bytes(
        raw, report=report, expected_sha256=expected_sha256, attempt_id=attempt_id,
        locator=str(path),
    )


class FreshProfessionalReportCapture:
    """The call-scoped, NON-DURABLE channel one fresh professional run publishes to.

    The boundary that actually ran the tester is the only thing that can prove
    bytes are FRESH: the storage layer never executes anything, and the driver
    cannot tell a stale file left beside a fresh dispatch from the report that
    dispatch produced. So the boundary publishes the attempt's own bytes here, and
    the driver consumes them here, inside ONE drive. Nothing is persisted to this
    channel and nothing is shared across processes: losing it (a crash, a replay)
    degrades into the retained-extension/file resolution the committed-replay path
    already performs, never into fabricated evidence.

    `capture()` is IDEMPOTENT for identical bytes of one attempt. The final-OOS
    sealing callback runs twice by construction, and re-publishing the same
    execution's exact facts must be a no-op; publishing DIFFERENT bytes for the
    same attempt is a refusal, never a silent replacement.
    """

    def __init__(self) -> None:
        self._captured: dict[str, RetainedReportBytes] = {}

    def capture(
        self,
        *,
        attempt_id: str,
        report_path: str | Path,
        expected_sha256: str | None,
        report: BacktestReport,
    ) -> RetainedReportBytes:
        """Retain the exact bytes this fresh execution produced, or REFUSE.

        A missing file is a REFUSAL here, unlike the recovery read above: this call
        is made by the boundary that has just produced the report, so the file's
        absence means evidence was lost between production and retention, and the
        commit or seal that follows must not proceed.
        """
        located = read_native_report_bytes(
            report_path, report=report, expected_sha256=expected_sha256,
            attempt_id=attempt_id,
        )
        if located is None:
            raise SnapshotEvidenceError(
                f"the fresh report of attempt {attempt_id!r} is absent at the "
                "program-owned path it was produced under"
            )
        existing = self._captured.get(attempt_id)
        if existing is not None:
            if existing.raw != located.raw:
                raise SnapshotEvidenceError(
                    f"attempt {attempt_id!r} published different report bytes for "
                    "one fresh execution"
                )
            return existing
        self._captured[attempt_id] = located
        return located

    def take(self, attempt_id: str) -> RetainedReportBytes | None:
        """The bytes THIS drive captured for `attempt_id`, if it captured any."""
        return self._captured.get(attempt_id)
