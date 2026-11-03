"""Resolve one APPROVED_FOR_DEMO candidate into a runnable MQL5 bundle.

Imports NOTHING from `rtb`, deliberately, exactly like `rtb.serialization`
and `rtb.identifiers`. The state name it checks is a literal rather than
`rtb.campaign.states.CandidateState.APPROVED_FOR_DEMO` because importing
that submodule executes `rtb/campaign/__init__.py`, which eagerly
re-exports every gate and therefore reaches `rtb.tester` -- the same
layering break `rtb.identifiers` documents having caused in a real
subprocess. `test_approved_export.py` pins the literal against the enum
so the two cannot drift silently.

WHAT IS CHECKED, AND HOW FAR IT GOES
------------------------------------
The `.mq5` is checked against `.rtb-verification/compile-receipt.json`,
which records the `source_sha256` hashed at mint time, and the export
refuses outright on any mismatch.

Scope that honestly: the receipt is an unauthenticated JSON file sitting
in the SAME writable workspace as the source it attests, and no database
column anchors the SOURCE digest -- `approved_packages.code_sha256` and
`strategy_designs.code_sha256` are both `.ex5` digests. Editing the
`.mq5` and rewriting the receipt beside it defeats the check. This is a
DRIFT DETECTOR against a workspace that moved on after verification, not
tamper-proofing, and it is written down that way because comments which
overclaim protection are this repository's documented signature defect.

The `.ex5` is not checked at all, and that is structural rather than an
omission. `code_sha256` is the binary's digest AS IT WAS AT MINT
(`rtb.flow.verification`: `code_sha256 = final_ex5_sha256`), but
`rtb.orchestrator.driver._step_compiled()` legitimately recompiles on the
way to approval and MQL5 compilation is not byte-reproducible. Measured
on the first approved candidate: frozen `04c199b2...`, on disk
`e15799c6...`, with the source hash identical on both sides. The bundle
therefore records BOTH digests and states the relationship instead of
asserting a match that cannot hold.
"""

from __future__ import annotations

import hashlib
import json
import shutil
import sqlite3
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

__all__ = [
    "APPROVED_DIRECTORY_NAME",
    "APPROVED_STATE",
    "ApprovedExportError",
    "ExportOutcome",
    "default_approved_root",
    "export_approved_package",
]

APPROVED_DIRECTORY_NAME = "approved"
APPROVED_STATE = "APPROVED_FOR_DEMO"

_RECEIPT_RELPATH = Path(".rtb-verification") / "compile-receipt.json"
_KERNEL_RELDIR = Path("Include") / "RTB"
_EXPERTS_RELDIR = Path("Experts")
_PRESETS_RELDIR = Path("Presets")
_STAGING_DIRNAME = ".staging"
_SUPERSEDED_SUFFIX = ".superseded"


class ApprovedExportError(RuntimeError):
    """Any refusal from this module. Every one of them fires BEFORE a
    single byte is written, so a refused export never leaves a half-built
    bundle an operator could mistake for a whole one."""


@dataclass(frozen=True, slots=True)
class ExportOutcome:
    candidate_id: str
    campaign_id: str
    strategy_id: str
    destination: Path
    files: tuple[str, ...]
    approved_params: dict[str, object]
    source_sha256: str
    frozen_code_sha256: str
    exported_ex5_sha256: str
    binary_matches_frozen: bool


def default_approved_root() -> Path:
    """`backend/var/approved` under the repository root.

    Resolved from this module's own location, never the working
    directory -- the composition roots are launched from wherever the
    operator is standing (`rtb.reports_root.default_reports_root()` says
    the same thing for the same reason)."""
    # <repo>/backend/src/rtb/approved/export.py -> <repo>/backend
    return Path(__file__).resolve().parents[3] / "var" / APPROVED_DIRECTORY_NAME


def _preset_name(strategy_id: str) -> str:
    return f"{strategy_id}.set"


def _preset_bytes(values: dict[str, object]) -> bytes:
    """MT5 preset bytes for `values`, in the order given.

    Byte-identical to `rtb.tester.config_gen.write_ea_set_file` (a test pins
    that): UTF-16LE with a leading BOM and clean CRLF endings, lowercase
    `true`/`false` booleans, `str()` for everything else. Reimplemented here
    only because this module must import nothing from `rtb`.
    """
    lines: list[str] = []
    for key, value in values.items():
        text = ("true" if value else "false") if isinstance(value, bool) else str(value)
        if (
            not isinstance(key, str) or not key or "=" in key
            # The tester writer's own rule: any control character (0-31, 127).
            or any(ord(char) < 32 or ord(char) == 127 for char in key + text)
        ):
            raise ApprovedExportError(
                f"approved input {key!r} cannot be written to an MT5 preset safely"
            )
        lines.append(f"{key}={text}")
    if not lines:
        return b""
    return ("\ufeff" + "\r\n".join(lines) + "\r\n").encode("utf-16-le")


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _contained(root: Path, segment: str, *, what: str) -> Path:
    """`root / segment`, refused unless it stays strictly under `root`.

    Neither identifier reaching this module is guaranteed sanitised.
    `candidates.candidate_id` and `strategy_designs.design_id` are plain
    `TEXT NOT NULL UNIQUE` columns with no shape CHECK, and CLAUDE.md is
    explicit that `validate_identifier()` runs at the three creation
    SURFACES (`POST /campaigns`, `register_strategy_design`,
    `freeze_and_mint`) and NOT inside `CampaignRepository.create()` or
    `rtb.flow.minting` -- so a row written by a test, by a pre-gate
    import, or by any future non-MCP caller can carry anything at all.

    Two pathlib behaviours make that dangerous rather than untidy: an
    ABSOLUTE right-hand operand discards the left entirely, so
    `Path(root) / "C:/Windows"` IS `C:/Windows`; and `..` is not
    collapsed by pathlib, it is resolved by the OS at access time. The
    destination join feeds `shutil.rmtree()`, so an unchecked `..` would
    delete this root's PARENT -- `backend/var`, taking `generation/` and
    `reports/` with it.

    The repository's own convention is to re-check containment at the
    consuming module (`_DESIGN_ID_PATTERN` is described as "a
    path-containment check applied downstream and at read time"), which
    is exactly what this is.

    ONE NORMAL SEGMENT, not merely "somewhere underneath". Strict
    containment alone still admits `a/b` (which silently nests) and
    `x/../x` (which resolves to the same place as `x`, so two distinct
    rows alias one directory and overwriting either destroys the other).
    Requiring `resolved.parent == root` refuses that whole class up
    front, and it also makes the staging names below collision-free by
    construction."""
    root = Path(root).resolve()
    if "\x00" in segment:
        # Checked explicitly rather than left to `resolve()`: measured on
        # Python 3.14/Windows, `resolve()` accepts an embedded NUL and the
        # ValueError only surfaces later, from `os.lstat` deep inside
        # `shutil.rmtree` -- past every guard and inside the write phase.
        raise ApprovedExportError(
            f"{what} {segment!r} is not a usable path segment: it contains a NUL byte"
        )
    if segment in ("", ".", "..") or "/" in segment or "\\" in segment:
        # Rejected TEXTUALLY, before resolution, because resolution hides
        # the cases that matter: `x/../x` resolves to `root/x`, whose
        # parent IS root, so the containment test below passes it while
        # two different rows silently alias one bundle directory and an
        # overwrite of either destroys the other.
        raise ApprovedExportError(
            f"{what} {segment!r} must be a single path segment carrying no separator "
            f"and no `.`/`..` component; refusing to derive a location from it"
        )
    try:
        resolved = (root / segment).resolve()
    except (ValueError, OSError) as exc:
        # An embedded NUL, or anything else the platform's path
        # resolution refuses outright. SQLite TEXT columns store all of
        # it happily, and a bare ValueError here would reproduce the very
        # "raw traceback instead of a refusal" defect this module fixed.
        raise ApprovedExportError(
            f"{what} {segment!r} is not a usable path segment: {exc}"
        ) from exc
    if resolved == root or not resolved.is_relative_to(root) or resolved.parent != root:
        raise ApprovedExportError(
            f"{what} {segment!r} must be a single path segment directly inside {str(root)!r} "
            f"(it resolves to {str(resolved)!r}); refusing to read or write anywhere else"
        )
    return resolved


def _load_json(source: Path | str, *, what: str) -> object:
    """Parse JSON that came out of the database or off the disk, turning
    every malformed-input failure into this module's own refusal.

    Without this the CLI's contract breaks exactly where it matters most:
    `main()` catches `ApprovedExportError` alone, so a truncated compile
    receipt or a corrupt `manifest_json` reached the operator as a raw
    traceback and exit 1 instead of `error: ...` and exit 3."""
    try:
        text = source.read_text("utf-8") if isinstance(source, Path) else source
        return json.loads(text)
    except (OSError, UnicodeDecodeError, json.JSONDecodeError, TypeError) as exc:
        raise ApprovedExportError(f"{what} could not be read as JSON: {exc}") from exc


def _require_object(value: object, *, what: str) -> dict[str, object]:
    if not isinstance(value, dict):
        raise ApprovedExportError(f"{what} is not a JSON object")
    return value


def _row(conn: sqlite3.Connection, sql: str, args: tuple[object, ...]) -> tuple[object, ...] | None:
    cursor = conn.execute(sql, args)
    try:
        return cursor.fetchone()
    finally:
        cursor.close()


def export_approved_package(
    conn: sqlite3.Connection,
    candidate_id: str,
    *,
    generation_root: Path,
    destination_root: Path | None = None,
    now_utc: datetime | None = None,
    overwrite: bool = False,
) -> ExportOutcome:
    """Materialise `candidate_id`'s approved Expert into one directory.

    Refuses -- with nothing written -- when the candidate is not
    `APPROVED_FOR_DEMO`, when no `approved_packages` row exists for it,
    when either identifier would escape its root, when the design
    workspace or any expected artifact is missing, when persisted JSON is
    malformed, or when the workspace `.mq5` no longer hashes to the
    `source_sha256` the compile receipt froze.

    `overwrite=False` reuses only an existing bundle whose complete file
    set and bytes verify against the frozen inputs; divergent content is
    refused rather than merged. `overwrite=True` assembles the replacement in a
    staging directory and swaps it in, so the existing bundle survives
    until the new one is complete.
    """
    now = now_utc or datetime.now(UTC)
    destination_root = destination_root or default_approved_root()

    candidate = _row(
        conn,
        "SELECT id, state, campaign_id FROM candidates WHERE candidate_id = ?",
        (candidate_id,),
    )
    if candidate is None:
        raise ApprovedExportError(f"no candidate {candidate_id!r} exists in this database")
    candidate_rowid, state, campaign_rowid = candidate
    if state != APPROVED_STATE:
        raise ApprovedExportError(
            f"candidate {candidate_id!r} is in state {state!r}, not {APPROVED_STATE!r} -- "
            "only an approved candidate has a package to export"
        )

    package = _row(
        conn,
        "SELECT manifest_json, code_sha256 FROM approved_packages WHERE candidate_id = ?",
        (candidate_rowid,),
    )
    if package is None:
        raise ApprovedExportError(
            f"candidate {candidate_id!r} is {APPROVED_STATE} but carries no approved_packages "
            "row; refusing to invent one from the workspace"
        )
    manifest_json, frozen_code_sha256 = package
    what_manifest = f"approved_packages.manifest_json for {candidate_id!r}"
    manifest = _require_object(_load_json(manifest_json, what=what_manifest), what=what_manifest)

    # The APPROVED parameters, which are the whole point: the workspace's
    # own params.json was written at mint and predates the optimization.
    candidate_section = _require_object(
        manifest.get("candidate", None), what=f"{what_manifest}: its `candidate` section"
    )
    if "params_json" not in candidate_section:
        raise ApprovedExportError(
            f"{what_manifest} has no candidate.params_json; refusing to guess the "
            "approved parameters rather than read them"
        )
    approved_params = _require_object(
        _load_json(candidate_section["params_json"], what="the manifest's candidate.params_json"),
        what="the manifest's candidate.params_json",
    )

    campaign = _row(conn, "SELECT campaign_id FROM campaigns WHERE id = ?", (campaign_rowid,))
    campaign_public_id = str(campaign[0]) if campaign else str(campaign_rowid)

    design = _row(
        conn,
        "SELECT design_id FROM strategy_designs WHERE candidate_id = ?",
        (candidate_rowid,),
    )
    if design is None:
        raise ApprovedExportError(
            f"candidate {candidate_id!r} has no strategy_designs row pointing at it, so its "
            "generation workspace cannot be located"
        )
    design_id = str(design[0])

    workspace = _contained(Path(generation_root), design_id, what="design_id")
    if not workspace.is_dir():
        raise ApprovedExportError(f"generation workspace {str(workspace)!r} does not exist")

    receipt_path = workspace / _RECEIPT_RELPATH
    if not receipt_path.is_file():
        raise ApprovedExportError(
            f"compile receipt {str(receipt_path)!r} is missing, so the workspace source cannot "
            "be checked against what was verified; refusing to export unverifiable bytes"
        )
    what_receipt = f"compile receipt {str(receipt_path)!r}"
    receipt = _require_object(_load_json(receipt_path, what=what_receipt), what=what_receipt)
    strategy_id = str(receipt.get("strategy_id") or design_id)

    # `strategy_id` comes out of the receipt, which this module already
    # treats as unauthenticated -- so it gets the same containment as the
    # two database identifiers rather than being trusted because of where
    # it was read from.
    experts_dir = workspace / _EXPERTS_RELDIR
    mq5_path = _contained(experts_dir, f"{strategy_id}.mq5", what="receipt strategy_id")
    ex5_path = _contained(experts_dir, f"{strategy_id}.ex5", what="receipt strategy_id")
    for artifact in (mq5_path, ex5_path):
        if not artifact.is_file():
            raise ApprovedExportError(f"expected artifact {str(artifact)!r} is missing")

    try:
        source_sha256 = _sha256_file(mq5_path)
    except OSError as exc:
        raise ApprovedExportError(f"{str(mq5_path)!r} could not be read: {exc}") from exc
    receipt_source = str(receipt.get("source_sha256", ""))
    if source_sha256 != receipt_source:
        raise ApprovedExportError(
            f"workspace source {str(mq5_path)!r} hashes to {source_sha256!r} but the compile "
            f"receipt froze {receipt_source!r} -- the Expert changed after it was verified; "
            "refusing to export a modified strategy under an approval"
        )

    kernel_dir = workspace / _KERNEL_RELDIR
    kernel_files = sorted(kernel_dir.glob("*.mqh")) if kernel_dir.is_dir() else []
    if not kernel_files:
        raise ApprovedExportError(
            f"no audited kernel headers found under {str(kernel_dir)!r}; the Expert includes "
            "them by relative path and does not compile without them"
        )

    root = Path(destination_root).resolve()
    if candidate_id == _STAGING_DIRNAME:
        raise ApprovedExportError(
            f"candidate_id {candidate_id!r} collides with this module's staging directory; "
            "refusing to export it under that name"
        )
    destination = _contained(root, candidate_id, what="candidate_id")
    if destination.exists() and not overwrite:
        return _reuse_existing_bundle(
            destination=destination,
            candidate_id=candidate_id,
            campaign_public_id=campaign_public_id,
            design_id=design_id,
            strategy_id=strategy_id,
            approved_params=approved_params,
            source_sha256=source_sha256,
            frozen_code_sha256=str(frozen_code_sha256),
            manifest=manifest,
            mq5_path=mq5_path,
            ex5_path=ex5_path,
            kernel_files=kernel_files,
        )

    # ---- every refusal above fired before this line; now write ----
    #
    # Assembled under a dedicated `.staging/` directory and swapped in at
    # the end, so an existing bundle survives until its replacement is
    # complete. Copying into the destination directly would mean a
    # disk-full or a locked file mid-copy leaves the operator with NO
    # runnable bundle and a partial tree whose `Experts/` looks finished.
    #
    # Staging lives in its OWN directory rather than beside the bundle as
    # `<name>.partial`: `_contained` restricts a candidate to one segment
    # directly under the root, so `.staging/<id>` can never collide with
    # any bundle, whereas a sibling suffix would let a candidate genuinely
    # named `<other>.partial` be deleted by the pre-clean below.
    staging = root / _STAGING_DIRNAME / candidate_id
    superseded = root / _STAGING_DIRNAME / f"{candidate_id}{_SUPERSEDED_SUFFIX}"
    swapped = False
    try:
        for stale in (staging, superseded):
            if stale.exists():
                shutil.rmtree(stale)
        (staging / _EXPERTS_RELDIR).mkdir(parents=True)
        (staging / _KERNEL_RELDIR).mkdir(parents=True)
        (staging / _PRESETS_RELDIR).mkdir(parents=True)
        (staging / _PRESETS_RELDIR / _preset_name(strategy_id)).write_bytes(
            _preset_bytes(dict(sorted(approved_params.items())))
        )

        shutil.copy2(mq5_path, staging / _EXPERTS_RELDIR / mq5_path.name)
        shutil.copy2(ex5_path, staging / _EXPERTS_RELDIR / ex5_path.name)
        for header in kernel_files:
            shutil.copy2(header, staging / _KERNEL_RELDIR / header.name)

        exported_ex5_sha256 = _sha256_file(staging / _EXPERTS_RELDIR / ex5_path.name)

        (staging / "params.json").write_text(
            json.dumps(approved_params, indent=2, sort_keys=True) + "\n", "utf-8"
        )
        (staging / "MANIFEST.json").write_text(
            json.dumps(
                _bundle_manifest(
                    now=now,
                    candidate_id=candidate_id,
                    campaign_public_id=campaign_public_id,
                    design_id=design_id,
                    strategy_id=strategy_id,
                    approved_params=approved_params,
                    source_sha256=source_sha256,
                    frozen_code_sha256=str(frozen_code_sha256),
                    exported_ex5_sha256=exported_ex5_sha256,
                    manifest=manifest,
                ),
                indent=2,
                sort_keys=True,
            )
            + "\n",
            "utf-8",
        )
        (staging / "README.md").write_text(
            _render_readme(
                candidate_id=candidate_id,
                campaign_public_id=campaign_public_id,
                strategy_id=strategy_id,
                manifest=manifest,
                approved_params=approved_params,
                source_sha256=source_sha256,
                frozen_code_sha256=str(frozen_code_sha256),
                exported_ex5_sha256=exported_ex5_sha256,
                mq5_name=mq5_path.name,
                ex5_name=ex5_path.name,
            ),
            "utf-8",
        )

        # THE SWAP. Move the old bundle ASIDE rather than deleting it, so
        # the destroying step happens only after the replacement is in
        # place. Deleting first was the round-1 shape and it reintroduced
        # the exact hazard staging exists to remove: `rmtree(destination)`
        # can fail partway on Windows when a file is locked -- realistically,
        # the exported `.ex5` open in a running terminal -- and the cleanup
        # below would then destroy the finished staging tree too, leaving
        # neither bundle.
        if destination.exists():
            destination.rename(superseded)
        staging.rename(destination)
        swapped = True
    except BaseException:
        # Put the old bundle back if it was moved aside and the new one
        # never landed, THEN discard the half-built tree. Order matters:
        # the operator must never be left with no bundle at the canonical
        # path because this module raised.
        if not swapped and superseded.exists() and not destination.exists():
            try:
                superseded.rename(destination)
            except OSError:
                pass
        shutil.rmtree(staging, ignore_errors=True)
        raise
    finally:
        # The superseded copy is only ever reachable here, and only after
        # the new bundle is in place, so removing it can never be the step
        # that loses the last good copy.
        if swapped:
            shutil.rmtree(superseded, ignore_errors=True)

    files = tuple(
        sorted(str(p.relative_to(destination)) for p in destination.rglob("*") if p.is_file())
    )
    return ExportOutcome(
        candidate_id=candidate_id,
        campaign_id=campaign_public_id,
        strategy_id=strategy_id,
        destination=destination,
        files=files,
        approved_params=approved_params,
        source_sha256=source_sha256,
        frozen_code_sha256=str(frozen_code_sha256),
        exported_ex5_sha256=exported_ex5_sha256,
        binary_matches_frozen=exported_ex5_sha256 == frozen_code_sha256,
    )


def _reuse_existing_bundle(
    *,
    destination: Path,
    candidate_id: str,
    campaign_public_id: str,
    design_id: str,
    strategy_id: str,
    approved_params: dict[str, object],
    source_sha256: str,
    frozen_code_sha256: str,
    manifest: dict[str, object],
    mq5_path: Path,
    ex5_path: Path,
    kernel_files: list[Path],
) -> ExportOutcome:
    """Return a byte-verified prior export, or refuse divergent content unchanged."""
    expected_files = {
        str(_EXPERTS_RELDIR / mq5_path.name),
        str(_EXPERTS_RELDIR / ex5_path.name),
        *(str(_KERNEL_RELDIR / item.name) for item in kernel_files),
        str(_PRESETS_RELDIR / _preset_name(strategy_id)),
        "params.json",
        "MANIFEST.json",
        "README.md",
    }
    try:
        actual_files = {
            str(path.relative_to(destination))
            for path in destination.rglob("*")
            if path.is_file()
        }
        exported_ex5_sha256 = _sha256_file(destination / _EXPERTS_RELDIR / ex5_path.name)
        actual_manifest = _require_object(
            _load_json(destination / "MANIFEST.json", what="existing bundle manifest"),
            what="existing bundle manifest",
        )
        exported_at = actual_manifest.get("exported_at_utc")
        expected_manifest = _bundle_manifest(
            now=datetime.now(UTC),
            candidate_id=candidate_id,
            campaign_public_id=campaign_public_id,
            design_id=design_id,
            strategy_id=strategy_id,
            approved_params=approved_params,
            source_sha256=source_sha256,
            frozen_code_sha256=frozen_code_sha256,
            exported_ex5_sha256=exported_ex5_sha256,
            manifest=manifest,
        )
        expected_manifest["exported_at_utc"] = exported_at
        expected_readme = _render_readme(
            candidate_id=candidate_id,
            campaign_public_id=campaign_public_id,
            strategy_id=strategy_id,
            manifest=manifest,
            approved_params=approved_params,
            source_sha256=source_sha256,
            frozen_code_sha256=frozen_code_sha256,
            exported_ex5_sha256=exported_ex5_sha256,
            mq5_name=mq5_path.name,
            ex5_name=ex5_path.name,
        )
        identical = (
            actual_files == expected_files
            and _sha256_file(destination / _EXPERTS_RELDIR / mq5_path.name)
            == source_sha256
            and _sha256_file(destination / _EXPERTS_RELDIR / ex5_path.name)
            == _sha256_file(ex5_path)
            and all(
                _sha256_file(destination / _KERNEL_RELDIR / item.name)
                == _sha256_file(item)
                for item in kernel_files
            )
            and _load_json(destination / "params.json", what="existing bundle params")
            == approved_params
            and (destination / _PRESETS_RELDIR / _preset_name(strategy_id)).read_bytes()
            == _preset_bytes(dict(sorted(approved_params.items())))
            and isinstance(exported_at, str)
            and actual_manifest == expected_manifest
            and (destination / "README.md").read_text("utf-8") == expected_readme
        )
    except (ApprovedExportError, OSError, UnicodeDecodeError):
        identical = False
        exported_ex5_sha256 = ""
    if not identical:
        raise ApprovedExportError(
            f"{str(destination)!r} already exists with divergent or unverifiable content; "
            "refusing to overwrite it"
        )
    return ExportOutcome(
        candidate_id=candidate_id,
        campaign_id=campaign_public_id,
        strategy_id=strategy_id,
        destination=destination,
        files=tuple(sorted(expected_files)),
        approved_params=approved_params,
        source_sha256=source_sha256,
        frozen_code_sha256=frozen_code_sha256,
        exported_ex5_sha256=exported_ex5_sha256,
        binary_matches_frozen=exported_ex5_sha256 == frozen_code_sha256,
    )


def _bundle_manifest(
    *,
    now: datetime,
    candidate_id: str,
    campaign_public_id: str,
    design_id: str,
    strategy_id: str,
    approved_params: dict[str, object],
    source_sha256: str,
    frozen_code_sha256: str,
    exported_ex5_sha256: str,
    manifest: dict[str, object],
) -> dict[str, object]:
    return {
        "bundle_version": 1,
        "exported_at_utc": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "candidate_id": candidate_id,
        "campaign_id": campaign_public_id,
        "design_id": design_id,
        "strategy_id": strategy_id,
        "state": APPROVED_STATE,
        "approved_params": approved_params,
        "source_sha256": source_sha256,
        "source_sha256_verified_against": "compile-receipt.json",
        "frozen_code_sha256": frozen_code_sha256,
        "exported_ex5_sha256": exported_ex5_sha256,
        "binary_matches_frozen": exported_ex5_sha256 == frozen_code_sha256,
        "binary_note": (
            "frozen_code_sha256 is the .ex5 digest taken at MINT time. The orchestrator "
            "recompiles the project on its way to approval and MQL5 compilation is not "
            "byte-reproducible, so a difference here is expected and is not tampering. The "
            "SOURCE hash is what was checked, and it matched the compile receipt -- which "
            "detects a workspace that drifted after verification, not a deliberate edit "
            "that rewrote the receipt alongside the source."
        ),
        "approved_package_manifest": manifest,
    }


def _render_readme(
    *,
    candidate_id: str,
    campaign_public_id: str,
    strategy_id: str,
    manifest: dict[str, object],
    approved_params: dict[str, object],
    source_sha256: str,
    frozen_code_sha256: str,
    exported_ex5_sha256: str,
    mq5_name: str,
    ex5_name: str,
) -> str:
    rows = "\n".join(
        f"| `{name}` | `{approved_params[name]}` |" for name in sorted(approved_params)
    )
    identity = manifest.get("identity", {})
    symbol = identity.get("symbol", "?") if isinstance(identity, dict) else "?"
    timeframe = identity.get("timeframe", "?") if isinstance(identity, dict) else "?"

    return f"""# {strategy_id} — approved for demo

Candidate `{candidate_id}` of campaign `{campaign_public_id}`, exported by
`python -m rtb.approved`.

## Install

Copy `Experts/`, `Include/` and `Presets/` into the terminal's `MQL5/` directory,
keeping them at the same level. The Expert includes the audited kernel by
the relative path `../Include/RTB/...`, so it does not compile if the
headers are left behind.

    MQL5/Experts/{mq5_name}
    MQL5/Experts/{ex5_name}
    MQL5/Include/RTB/*.mqh
    MQL5/Presets/{strategy_id}.set

## Inputs — load the preset

**The compiled defaults are NOT the approved values.** The optimization
ran after the Expert was built, so the binary still carries the design's
original defaults. Copy `Presets/` into `MQL5/` as well, then in the
Expert's Inputs tab press **Load** and pick
`MQL5/Presets/{strategy_id}.set`. It holds exactly these values; check
them on the chart before starting:

| Input | Approved value |
|---|---|
{rows}

Symbol **{symbol}**, timeframe **{timeframe}**. Give each running instance
its own `InpMagicNumber`: ownership, and therefore every close, is keyed
on it.

## Hashes

| Artifact | Digest |
|---|---|
| `{mq5_name}` (checked) | `{source_sha256}` |
| `{ex5_name}` (as exported) | `{exported_ex5_sha256}` |
| `.ex5` frozen at mint | `{frozen_code_sha256}` |

The source digest matched the compile receipt. That detects a workspace
which drifted after verification; it is not tamper-proofing, since the
receipt lives in the same writable directory as the source it attests.

The two binary digests differ whenever the orchestrator recompiled on the
way to approval, which it normally does; MQL5 builds are not
byte-reproducible, so that difference is expected and is not evidence of
tampering.

`MANIFEST.json` carries the full approved-package manifest, including the
evidence the gates recorded.
"""
