"""reopen_proof_run.py — run the COMPLETE after-reopen proof, in one isolated directory.

WHY THIS EXISTS
---------------
Four test surfaces are pinned to one real after-reopen capture:

* `backend/tests/test_api_candidate_role_snapshots.py::
  test_the_dossier_and_the_narrative_answer_from_the_same_retained_extensions`
  (the producer — it WRITES the capture),
* `frontend/report/backtest/page.test.js`,
* `frontend/report/final-results/page.test.mjs`,
* `frontend/src/components/RoleSnapshot.test.tsx`.

The committed fixture (`backend/tests/fixtures/reopen_proof/u4b-reopen-proof-core.json`)
is a strict SUBSET of that capture: three multi-megabyte sections are not carried, so the
labels that read one SKIP on a bare checkout. This script is the sanctioned way to run the
FULL thing — complete capture, no skips — without committing 14 MB of machine-local
evidence:

    1. it creates ONE owned directory and points `RTB_U4B_REOPEN_PROOF` at it,
    2. it runs the producer, so the capture is WRITTEN there,
    3. it proves the artifact is a COMPLETE capture (every key the three consumers read,
       and all three heavy sections present), reusing the extractor's own derivation
       rather than restating the key list,
    4. it runs the three frontend suites with that artifact, and FAILS if any label
       reports skipped — a skip on this path means the capture was not complete.

WHAT IT IS NOT
--------------
It is not a new capture format and not a second proof: it drives the same real three-role
funnel (fake external MT5 only) whose temporary database is closed and reopened, reads the
same two real HTTP endpoints and runs the same four surfaces. It never touches the committed
fixture and never runs git. Every file THIS SCRIPT writes goes under ONE owned directory — the
run directory in an ordinary run, and the `--gate-capture` directory (the capture, its log and
its stamp) in gate mode, as set out below. It also disables the caches its own Python children
would otherwise leave behind in the repository (`-p no:cacheprovider` and
`PYTHONDONTWRITEBYTECODE=1`), because exporting `TEMP`/`TMP`/`TMPDIR` does not constrain them.
The database it creates is disposable, under the owned directory, and nothing is committed.

WHAT IT DOES **NOT** CONFINE, measured rather than assumed
---------------------------------------------------------
"Every file this script writes is under the owned directory" is a different statement from
"nothing outside it changes", and the difference is the whole reason this section exists.

* **The vitest cache.** Vitest writes `results.json` and its transform cache under
  `<frontend>/<vite cacheDir>/vitest/<project-hash>/`, which is
  `frontend/node_modules/.vite/vitest/…` unless `cacheDir` moves. `--gate-capture` never runs
  vitest, so this is about the frontend gate that runs OVER its capture:
  `frontend/vite.config.ts` points `cacheDir` at `<gate dir>/vite-cache` when — and only when —
  the caller set `RTB_U4B_GATE_DIR`. A redirected gate therefore leaves
  `frontend/node_modules/.vite/` untouched, and a bare `npm test` keeps using it.
* **The TypeScript build info**, at `frontend/node_modules/.tmp/tsconfig.app.tsbuildinfo` and
  `tsconfig.node.tsbuildinfo`, named by `tsBuildInfoFile` in the committed `tsconfig.app.json`
  and `tsconfig.node.json`. NOTHING here moves it, in either mode: only a `tsc -b` run writes
  those files, and they land in `node_modules/.tmp` whatever `RTB_U4B_GATE_DIR` says.
* **`frontend/node_modules/.vite-temp/`**, where vite bundles the config it loads. Vite creates
  and removes that itself on every invocation, redirected or not.

None of the three is a capture, a report or a log, and none of them is deleted here either:
they are the tools' own caches, and this script's confinement claim is about what it writes.

EXIT CODES
----------
    0  every stage ran, the capture was complete, and no label skipped
    1  a stage failed, the artifact is missing/incomplete, or a label skipped
    2  the invocation or the environment cannot run it (usage, missing interpreter or
       vitest, an artifact already present at the target path)

GATE MODE (`--gate-capture`)
----------------------------
`npm test` is the normal applicable frontend gate, and seven of its labels read one of the
three heavy sections. A skip on that path is a hole in the gate, so the gate cannot lean on
a fixture that deliberately omits them: the vitest global setup
(`frontend/test/u4b-proof-global-setup.ts`) runs THIS script's producer step once, before any
suite starts, and hands the resulting complete capture to the workers through
`RTB_U4B_REOPEN_PROOF`.

    ./.venv/Scripts/python.exe scripts/reopen_proof_run.py --gate-capture \
        --out C:/<checkout>/.rtb-oos-visual-check/delivery-commits-01/gate-capture-01
    ./.venv/Scripts/python.exe scripts/reopen_proof_run.py --gate-capture --reuse <artifact>

The ONE directory this mode writes into is `--out` when given, else `RTB_U4B_GATE_DIR` when
that is set, else `.rtb-oos-visual-check/delivery-commits-01/gate-capture-01/`. The variable is
the same one the vitest setup honours, so a caller who must confine the gate's outputs points
BOTH at the same owned directory; and `--out` must resolve inside this checkout, or the
invocation is refused before anything is launched.

Two rules make that safe to do on every gate run:

* **At most one capture per invocation, and none when one is already usable.** A complete
  artifact in `--out` whose stamp matches the bytes that produce it (the backend sources, the
  report assets, the producer test and this script) is REUSED; otherwise exactly one is
  produced and verified. A capture that no longer verifies, or whose stamp records different
  inputs, is moved aside INSIDE the owned directory (never deleted) and replaced. `--reuse`
  never produces: it verifies an artifact someone else already made, and REFUSES an absent or
  incomplete one. No path here re-enters vitest.
* **The required labels are DERIVED, not restated.** The labels whose reads are refused
  rather than skipped in gate mode are computed from the consumers' own sources by the
  extractor this script already loads (`derive_references()`) and printed for the setup that
  enforces them. A hand-kept list beside them would be the rule stated twice.

The machine-readable lines this mode prints (`RTB-GATE-CAPTURE=`, `RTB-GATE-CAPTURE-SOURCE=`,
`RTB-GATE-REQUIRED-LABELS=`) are its interface to the vitest setup: one line each, so no path
is guessed on the JavaScript side and the label list has exactly one authority.

`RTB_U4B_PRODUCER_CMD` overrides the producer command with a JSON argv array. It exists so
the refusal branch -- "the producer exits non-zero, so the gate fails" -- has a measured
control that does not spend a real drive. It is honored ONLY by `--gate-capture`, it BYPASSES
the cache (a control asks for the producer to actually run, so the cached artifact is moved
aside rather than reused behind it), and what it produces must still pass the SAME completeness
verification as a real producer run.

WHAT EACH MODE WRITES, EXACTLY
------------------------------
An ordinary run writes ONE directory (`--out`, else `RTB_REOPEN_PROOF_OUT/<run-name>`, else
`.rtb-oos-visual-check/reopen-proof-run`): `u4b-reopen-proof.json`, `producer.log`, `suites/`
with one `<suite>.json` and `<suite>.log` per frontend suite, and `tmp/`. Its `--out` holds the
artifact and NOTHING else this script writes, but that mode REFUSES a run whose artifact path
already holds a file (the producer creates it exclusively), naming the file, so a second run
wants `--out <fresh-directory>`.

`--gate-capture` writes ONE directory (`--out`, else `RTB_U4B_GATE_DIR`, else the default gate
directory) and runs NO suite: `u4b-reopen-proof.json`, `gate-producer.log`, `gate-stamp.json`
and `tmp/`. It does NOT refuse an existing capture the way the run mode does: a capture whose
stamp matches the bytes that produce it is verified and REUSED, and one that no longer verifies
or whose stamp records different bytes is moved aside INSIDE that directory as
`<name>.stale-<stamp>` — nothing is ever deleted, so those copies accumulate beside the live
one. A `--reuse <artifact>` invocation writes nothing at all into that directory — it verifies
someone else's artifact, refuses an absent or incomplete one, and never creates the directory
it was pointed at; the vitest setup creates the gate directory itself when gate mode runs over
an explicit capture, because the JSON reporter has to write the guard's report inside it.

`TEMP`/`TMP`/`TMPDIR` are pointed at the owned `tmp/` for every child process in EITHER mode,
so the producer's pytest tree and the frontend's temp files land inside the owned directory
instead of the machine's ambient temp. It also CLEARS an inherited `RTB_U4B_REOPEN_PROOF_CORE`
for every child process: a run that means to use the complete capture it just produced must not
be able to read a different artifact because of an ambient override.

WHERE EVERY ARTIFACT AND CACHE ACTUALLY LANDS
---------------------------------------------

* **This script's own outputs.** The capture (`u4b-reopen-proof.json`), the producer log
  (`producer.log` in the run mode, `gate-producer.log` in gate mode), the stamp
  (`gate-stamp.json`), the run mode's `suites/<name>.{json,log}`, and `tmp/`. Every one of them
  lands under the ONE owned directory that mode resolved.
* **The gate's JSON report** — `<gate dir>/vitest-report-<uuid>.json`. The vitest setup names it
  and vitest's JSON reporter writes it; this script never does. `RTB_U4B_GATE_DIR` is what
  moves it, and a caller-declared `RTB_U4B_GATE_REPORT` that already holds a file is refused
  before that reporter can truncate it.
* **The vitest cache** — `<gate dir>/vite-cache/vitest/<hash>/` when `RTB_U4B_GATE_DIR` is set,
  else `frontend/node_modules/.vite/vitest/<hash>/`. This script never writes it; the frontend's
  vite config decides it, and only a redirected gate moves it.
* **The `tsc` build info** — `frontend/node_modules/.tmp/tsconfig.app.tsbuildinfo` and
  `tsconfig.node.tsbuildinfo`, named by the committed tsconfigs and never moved here.
* **Vite's config bundle** — `frontend/node_modules/.vite-temp/`, created and removed by vite
  itself on every invocation, redirected or not.

RUN (cwd = repository root)
    ./.venv/Scripts/python.exe scripts/reopen_proof_run.py
    ./.venv/Scripts/python.exe scripts/reopen_proof_run.py --out <fresh-directory>
    ./.venv/Scripts/python.exe scripts/reopen_proof_run.py --backend-only
    ./.venv/Scripts/python.exe scripts/reopen_proof_run.py --dry-run
"""

from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import os
import shutil
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT_DIR = Path(__file__).resolve().parent
FRONTEND = ROOT / "frontend"
VENV_PYTHON = ROOT / ".venv" / "Scripts" / "python.exe"
VITEST_ENTRY = FRONTEND / "node_modules" / "vitest" / "vitest.mjs"

PRODUCER_TEST = "backend/tests/test_api_candidate_role_snapshots.py"
PRODUCER_LABEL = (
    "test_the_dossier_and_the_narrative_answer_from_the_same_retained_extensions"
)

# The three suites, in the order they are run. `suites/<name>.json` and `.log` are written
# inside the run directory, so a failure leaves both the machine-readable counts and the
# full child output behind.
SUITES: tuple[tuple[str, str], ...] = (
    ("backtest", "report/backtest/page.test.js"),
    ("final-results", "report/final-results/page.test.mjs"),
    ("role-snapshot", "src/components/RoleSnapshot.test.tsx"),
)

DEFAULT_BASE = ROOT / ".rtb-oos-visual-check"
RUN_DIR_NAME = "reopen-proof-run"
ARTIFACT_NAME = "u4b-reopen-proof.json"

# `--gate-capture`: the ONE directory the frontend gate's capture is produced into or reused
# from, and the stamp that records which producer sources produced it.
DEFAULT_GATE_DIR = DEFAULT_BASE / "delivery-commits-01" / "gate-capture-01"
GATE_DIR_ENV = "RTB_U4B_GATE_DIR"
STAMP_NAME = "gate-stamp.json"
PRODUCER_CMD_ENV = "RTB_U4B_PRODUCER_CMD"
GATE_CAPTURE_LINE = "RTB-GATE-CAPTURE="
GATE_SOURCE_LINE = "RTB-GATE-CAPTURE-SOURCE="
GATE_LABELS_LINE = "RTB-GATE-REQUIRED-LABELS="


class Refused(Exception):
    """The invocation or the environment cannot run this: nothing was executed."""


def _load_extractor():
    """The extractor's own derivations, imported rather than restated.

    The set of keys the three consumers read lives in ONE place. A copy here would be the
    rule-stated-twice failure this repository keeps paying for: the completeness check and
    the committed fixture would drift, and the check would pass while the fixture shrank.
    """
    spec = importlib.util.spec_from_file_location(
        "reopen_proof_fixture", SCRIPT_DIR / "reopen_proof_fixture.py"
    )
    if spec is None or spec.loader is None:
        raise Refused("the extractor scripts/reopen_proof_fixture.py could not be loaded")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _run_dir(explicit: str | None) -> Path:
    """The ONE owned directory this run writes into, resolved deterministically.

    `--out` wins; otherwise `RTB_REOPEN_PROOF_OUT` is the base and the run directory is the
    same fixed name under it; otherwise the base is `.rtb-oos-visual-check/` in this
    checkout. Same invocation, same paths — which is what makes a failure reproducible.
    """
    if explicit:
        return Path(explicit).expanduser().resolve()
    base = os.environ.get("RTB_REOPEN_PROOF_OUT") or str(DEFAULT_BASE)
    return (Path(base).expanduser().resolve() / RUN_DIR_NAME)


def _gate_dir() -> Path:
    """The ONE directory `--gate-capture` writes into when no `--out` is given.

    `RTB_U4B_GATE_DIR` is the same variable the vitest setup honours, so an operator who must
    confine the gate's outputs points both at the same owned directory. The caller's value is
    used verbatim (resolved); `main()` refuses it when it escapes this checkout.
    """
    declared = os.environ.get(GATE_DIR_ENV)
    if declared:
        return Path(declared).expanduser().resolve()
    return DEFAULT_GATE_DIR.resolve()


def producer_argv() -> list[str]:
    """The ONE producer command, shared by the run mode and by `--gate-capture`."""
    return [
        str(VENV_PYTHON), "-m", "pytest", "-q", "-p", "no:cacheprovider",
        PRODUCER_TEST, "-k", PRODUCER_LABEL,
    ]


def producer_env(artifact: Path, temp_dir: Path) -> dict[str, str]:
    """The child environment the producer runs under: its destination, and nothing ambient.

    `TEMP`/`TMP`/`TMPDIR` are pointed at the run directory so the temporary database, the
    report pages and pytest's own scratch space land inside it. A child pytest does not read
    them for its caches, so `-p no:cacheprovider` and `PYTHONDONTWRITEBYTECODE=1` are set too
    rather than trusted to .gitignore.
    """
    env = dict(os.environ)
    env["RTB_U4B_REOPEN_PROOF"] = str(artifact)
    env.pop("RTB_U4B_REOPEN_PROOF_CORE", None)
    for name in ("TEMP", "TMP", "TMPDIR"):
        env[name] = str(temp_dir)
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    return env


def required_labels(extractor) -> list[dict[str, str]]:
    """The labels that must RUN in gate mode, derived from the consumers' own sources.

    A heavy section whose derivation yields no label is a REFUSAL: it means the extractor
    stopped recognising a consumer, and a gate that enforces an empty list would pass by
    enforcing nothing.
    """
    references = extractor.derive_references()
    labels: list[dict[str, str]] = []
    for section in extractor.HEAVY_SECTIONS:
        locations = references.capture.get(section, [])
        if not locations:
            raise Refused(
                f"no consumer read of capture.{section} could be derived from the suite "
                "sources, so the gate cannot know which labels it must require; the derivation "
                "in scripts/reopen_proof_fixture.py is the authority and has stopped "
                "recognising a consumer"
            )
        for location in locations:
            labels.append({"section": section, "suite": location.path, "label": location.label})
    return sorted(labels, key=lambda item: (item["suite"], item["section"], item["label"]))


# The bytes that PRODUCE the capture. It is INPUT to the frontend labels -- the published
# role/narrative payloads and the inlined page bytes all come from here -- so a capture
# produced by different bytes is a different observation and must be re-measured rather than
# reused. Everything generated inside a checkout is excluded by `_gate_input_paths`.
GATE_INPUT_PATTERNS: tuple[str, ...] = (
    "backend/src/**/*.py",
    "frontend/report/**/*",
    "backend/tests/test_api_candidate_role_snapshots.py",
    "scripts/reopen_proof_run.py",
)
GATE_INPUT_EXCLUDED_PARTS = frozenset({"node_modules", "__pycache__", "test-results", "_assets"})


def _gate_input_paths() -> list[Path]:
    """Every file the digest covers, sorted, so the digest is path-order independent."""
    paths: set[Path] = set()
    for pattern in GATE_INPUT_PATTERNS:
        for path in ROOT.glob(pattern):
            if not path.is_file():
                continue
            if GATE_INPUT_EXCLUDED_PARTS.intersection(path.parts):
                continue
            paths.add(path)
    return sorted(paths)


def _producer_source_digest() -> str:
    """The digest that decides whether a cached gate capture is still the right one."""
    digest = hashlib.sha256()
    for path in _gate_input_paths():
        digest.update(path.relative_to(ROOT).as_posix().encode("utf-8"))
        digest.update(b"\0")
        digest.update(path.read_bytes())
        digest.update(b"\0")
    return digest.hexdigest()


def _require_inside(path: Path, root: Path) -> None:
    """Refuse an output directory this run does not own."""
    resolved = path.resolve()
    if not resolved.is_relative_to(root.resolve()):
        raise Refused(
            f"the gate's output directory {resolved} is outside the repository at {root}; every "
            "artifact this mode writes stays inside the checkout that runs it"
        )


def _set_aside(path: Path) -> Path:
    """Move a file aside INSIDE its own directory. Nothing is ever deleted."""
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    target = path.with_name(f"{path.name}.stale-{stamp}")
    suffix = 1
    while target.exists():
        target = path.with_name(f"{path.name}.stale-{stamp}-{suffix}")
        suffix += 1
    path.rename(target)
    print(f"   moved aside: {path} -> {target}")
    return target


def _command_text(argv: list[str], cwd: Path, env_extra: dict[str, str]) -> str:
    parts = " ".join(f"{name}={value}" for name, value in env_extra.items())
    return f"cd {cwd} && {parts} {' '.join(argv)}".strip()


def _stage(
    label: str,
    argv: list[str],
    cwd: Path,
    env: dict[str, str],
    log_path: Path,
    dry_run: bool,
    env_extra: dict[str, str],
) -> int:
    """Run one subprocess in the foreground, tee its output to `log_path`, return its code.

    The process's OWN exit code is returned (`returncode`), never a pipeline status and
    never a summary derived from its text.
    """
    print(f"\n== {label}")
    print(f"   {_command_text(argv, cwd, env_extra)}")
    if dry_run:
        print("   (dry run: not executed)")
        return 0
    log_path.parent.mkdir(parents=True, exist_ok=True)
    completed = subprocess.run(
        argv, cwd=str(cwd), env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, check=False
    )
    output = completed.stdout.decode("utf-8", errors="replace")
    log_path.write_text(output, encoding="utf-8", newline="\n")
    print(f"   exit code: {completed.returncode}")
    print(f"   output:    {log_path}")
    if completed.returncode != 0:
        tail = output.strip().splitlines()[-15:]
        print("   --- last lines ---")
        for line in tail:
            print(f"   {line}")
    return completed.returncode


def _read_suite_json(path: Path, suite: str) -> dict:
    if not path.is_file():
        raise Refused(f"suite {suite} wrote no machine-readable report at {path}")
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except ValueError as error:
        raise Refused(f"suite {suite} report at {path} is not JSON: {error}") from error


def _suite_summary(suite: str, report: dict) -> tuple[str, list[str], list[str]]:
    """`(one line, failed names, skipped names)` from the machine-readable report."""
    failed = [
        result["fullName"]
        for result in report.get("testResults", [{}])[0].get("assertionResults", [])
        if result.get("status") == "failed"
    ]
    skipped = [
        result["fullName"]
        for result in report.get("testResults", [{}])[0].get("assertionResults", [])
        if result.get("status") == "skipped"
    ]
    line = (
        f"{suite}: {report.get('numPassedTests', 0)} passed, "
        f"{report.get('numFailedTests', 0)} failed, "
        f"{report.get('numPendingTests', 0)} skipped, "
        f"{report.get('numTotalTests', 0)} total"
    )
    return line, failed, skipped


def _verify_capture(artifact: Path, extractor) -> dict[str, int]:
    """Prove the artifact is a COMPLETE capture, key by key, from the consumers' own reads."""
    if not artifact.is_file():
        raise Refused(
            f"the producer ran but wrote no artifact at {artifact}; a capture that cannot "
            "be produced leaves no partial proof behind, and this run cannot continue"
        )
    try:
        capture = json.loads(artifact.read_text(encoding="utf-8"))
    except ValueError as error:
        raise Refused(f"the artifact at {artifact} is not JSON: {error}") from error
    if not isinstance(capture, dict):
        raise Refused(f"the artifact at {artifact} is not a JSON object")
    references = extractor.derive_references()
    missing = sorted(key for key in references.top_level if key not in capture)
    capture_body = capture.get("capture")
    if not isinstance(capture_body, dict):
        raise Refused(f"the artifact at {artifact} carries no `capture` object")
    missing += sorted(f"capture.{key}" for key in references.capture if key not in capture_body)
    if missing:
        raise Refused(
            "the artifact is INCOMPLETE: missing "
            + ", ".join(missing)
            + f". Re-run this script so the producer writes a whole capture at {artifact}"
        )
    sizes: dict[str, int] = {}
    for section in extractor.HEAVY_SECTIONS:
        value = capture_body[section]
        sizes[section] = len(json.dumps(value, separators=(",", ":"), sort_keys=True))
        if not value:
            raise Refused(f"the artifact's `capture.{section}` is present but empty")
    print(
        "   complete: every referenced key present; "
        + ", ".join(f"{name} {size:,} B" for name, size in sorted(sizes.items()))
    )
    return sizes


def _read_stamp(path: Path) -> dict | None:
    if not path.is_file():
        return None
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except ValueError:
        return None
    return value if isinstance(value, dict) else None


def _write_stamp(path: Path, digest: str, artifact: Path) -> None:
    raw = artifact.read_bytes()
    path.write_text(
        json.dumps(
            {
                "artifact": str(artifact),
                "artifact_bytes": len(raw),
                "artifact_sha256": hashlib.sha256(raw).hexdigest(),
                "producer_source_sha256": digest,
            },
            indent=1,
            sort_keys=True,
        )
        + "\n",
        encoding="utf-8",
        newline="\n",
    )


def _print_gate_lines(artifact: Path, source: str, labels: list[dict[str, str]]) -> None:
    """The one-line interface the vitest setup reads: path, provenance, required labels."""
    print(f"\n{GATE_CAPTURE_LINE}{artifact}")
    print(f"{GATE_SOURCE_LINE}{source}")
    print(f"{GATE_LABELS_LINE}{json.dumps(labels, separators=(',', ':'))}")
    print(f"   gate capture: {source}; {len(labels)} label(s) required in gate mode")


def _gate_producer(artifact: Path, out_dir: Path, temp_dir: Path) -> int:
    """Run the producer command for the gate, honoring the documented control override."""
    argv = producer_argv()
    override = os.environ.get(PRODUCER_CMD_ENV)
    if override:
        try:
            parsed = json.loads(override)
        except ValueError as error:
            raise Refused(f"{PRODUCER_CMD_ENV} is not JSON: {error}") from error
        if not isinstance(parsed, list) or not parsed or not all(
            isinstance(item, str) and item for item in parsed
        ):
            raise Refused(
                f"{PRODUCER_CMD_ENV} must be a JSON array of non-empty strings naming a command"
            )
        argv = parsed
        print(f"   producer command OVERRIDDEN by {PRODUCER_CMD_ENV}: {' '.join(argv)}")
    return _stage(
        "producer (writes the gate capture)",
        argv,
        ROOT,
        producer_env(artifact, temp_dir),
        out_dir / "gate-producer.log",
        False,
        {"RTB_U4B_REOPEN_PROOF": str(artifact), "TEMP": str(temp_dir)},
    )


def provision_gate_capture(out_dir: Path, extractor, reuse: Path | None) -> tuple[Path, str]:
    """Produce-or-reuse the gate capture, verify it, and print the setup's machine lines.

    Returns `(artifact, source)`. `source` is `produced`, `reused` (the cached complete
    artifact in `--out`) or `reused-explicit` (`--reuse`), and the gate log says which: "the
    capture was measured for this run" and "a verified capture was already here" are
    different statements about the same green result.
    """
    labels = required_labels(extractor)
    if reuse is not None:
        artifact = Path(reuse).expanduser().resolve()
        if not artifact.is_file():
            raise Refused(
                f"the gate was told to reuse {artifact}, which is not a file; an artifact the "
                "gate did not verify is never handed to its labels"
            )
        _verify_capture(artifact, extractor)
        source = "reused-explicit"
    else:
        out_dir.mkdir(parents=True, exist_ok=True)
        artifact = out_dir / ARTIFACT_NAME
        stamp = out_dir / STAMP_NAME
        digest = _producer_source_digest()
        # The override seam is a CONTROL: it asks for the producer to actually run, so it never
        # short-circuits on a cache the control did not produce. The cached artifact is moved
        # aside rather than reused behind the control's back.
        forced = os.environ.get(PRODUCER_CMD_ENV) is not None
        if artifact.is_file():
            cached = _read_stamp(stamp)
            if not forced and cached is not None and cached.get("producer_source_sha256") == digest:
                try:
                    _verify_capture(artifact, extractor)
                except Refused as refusal:
                    print(f"   the cached capture no longer verifies: {refusal}")
                else:
                    _print_gate_lines(artifact, "reused", labels)
                    return artifact, "reused"
            else:
                print(
                    "   the cached capture was produced by different bytes than the ones here "
                    "now, or a control asked for the producer to run; producing a fresh one"
                )
            _set_aside(artifact)
            if stamp.is_file():
                _set_aside(stamp)
        temp_dir = out_dir / "tmp"
        temp_dir.mkdir(parents=True, exist_ok=True)
        code = _gate_producer(artifact, out_dir, temp_dir)
        if code != 0:
            raise Refused(
                f"the producer exited {code}; a capture that cannot be produced leaves no "
                "partial proof behind, and the gate does not hand an unmeasured artifact to "
                "the labels that require one"
            )
        _verify_capture(artifact, extractor)
        _write_stamp(stamp, digest, artifact)
        source = "produced"
    _print_gate_lines(artifact, source, labels)
    return artifact, source


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=(
            "Produce a COMPLETE after-reopen capture in one owned directory, verify it, and "
            "run the three frontend suites against it with no skips."
        ),
        epilog=(
            "Destinations: this script writes the capture, its log, its stamp and a tmp/ under "
            "--out (or RTB_U4B_GATE_DIR, or the default owned directory). It does NOT confine "
            "the vitest cache — frontend/node_modules/.vite/vitest/<hash>/ unless the CALLER "
            "sets RTB_U4B_GATE_DIR, which makes the frontend's vite config put it at "
            "<gate dir>/vite-cache — nor the tsc build info at "
            "frontend/node_modules/.tmp/tsconfig.{app,node}.tsbuildinfo, which the committed "
            "tsconfigs fix in either mode — nor frontend/node_modules/.vite-temp/, which vite "
            "creates and removes itself."
        ),
    )
    parser.add_argument(
        "--out",
        default=None,
        help=(
            "the owned directory to write into; default: the fixed run directory under "
            "RTB_REOPEN_PROOF_OUT, else .rtb-oos-visual-check/. The capture, its log, the "
            "stamp and tmp/ land here; the vitest cache and the tsc build info do not (see "
            "the destinations note below)"
        ),
    )
    parser.add_argument(
        "--backend-only",
        action="store_true",
        help="produce and verify the capture, then stop before the frontend suites",
    )
    parser.add_argument(
        "--gate-capture",
        action="store_true",
        help=(
            "the frontend gate's provisioning step: produce the capture into --out when none "
            "usable is there, or verify and reuse one already there; print the "
            "machine-readable lines the vitest setup reads, and run no suite"
        ),
    )
    parser.add_argument(
        "--reuse",
        default=None,
        help=(
            "with --gate-capture: verify and reuse this artifact instead of producing one; an "
            "absent or incomplete artifact is refused"
        ),
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="print the exact commands and paths without executing anything",
    )
    arguments = parser.parse_args(argv)

    try:
        extractor = _load_extractor()
        if arguments.gate_capture:
            if arguments.backend_only or arguments.dry_run:
                raise Refused("--gate-capture is a whole run; it takes no --backend-only/--dry-run")
            if not VENV_PYTHON.is_file():
                raise Refused(
                    f"the pinned interpreter {VENV_PYTHON} is missing, so the gate's producer "
                    "step cannot run; the gate does not fall back to a fixture that SKIPS its "
                    "own required labels"
                )
            out_dir = (
                Path(arguments.out).expanduser().resolve()
                if arguments.out
                else _gate_dir()
            )
            _require_inside(out_dir, ROOT)
            print("gate capture")
            print(f"  directory: {out_dir}")
            artifact, _source = provision_gate_capture(
                out_dir, extractor, Path(arguments.reuse) if arguments.reuse else None
            )
            print(f"\ngate capture ready at {artifact}")
            return 0
        run_dir = _run_dir(arguments.out)
        artifact = run_dir / ARTIFACT_NAME
        temp_dir = run_dir / "tmp"
        suites_dir = run_dir / "suites"

        if not VENV_PYTHON.is_file():
            raise Refused(
                f"the pinned interpreter {VENV_PYTHON} is missing; build the environment as "
                "CLAUDE.md's Toolchain section records"
            )
        node = shutil.which("node")
        if not arguments.backend_only and node is None:
            raise Refused("`node` is not on PATH, so the frontend suites cannot run")
        if not arguments.backend_only and not VITEST_ENTRY.is_file():
            raise Refused(f"vitest is not installed at {VITEST_ENTRY}")
        if artifact.exists() and not arguments.dry_run:
            raise Refused(
                f"{artifact} already exists; the producer creates its artifact EXCLUSIVELY and "
                "this script never deletes evidence. Pass --out <fresh-directory> for a new run."
            )

        # The producer's child environment (destination, temp, caches) is built in ONE place,
        # `producer_env`, because `--gate-capture` uses the same rule.
        producer_child_env = producer_env(artifact, temp_dir)
        env_extra = {
            "RTB_U4B_REOPEN_PROOF": str(artifact),
            "TEMP": str(temp_dir),
            "TMP": str(temp_dir),
            "TMPDIR": str(temp_dir),
        }

        print("reopen proof run")
        print(f"  run directory: {run_dir}")
        print(f"  artifact:      {artifact}")
        print(f"  temp:          {temp_dir}")
        print(f"  suites:        {suites_dir}")
        if arguments.dry_run:
            print("  (dry run: nothing below is executed and no directory is created)")

        if not arguments.dry_run:
            temp_dir.mkdir(parents=True, exist_ok=True)
            suites_dir.mkdir(parents=True, exist_ok=True)

        code = _stage(
            "producer (writes the complete capture)",
            producer_argv(),
            ROOT,
            producer_child_env,
            run_dir / "producer.log",
            arguments.dry_run,
            env_extra,
        )
        if code != 0:
            print(f"\nFAILED: the producer exited {code}; no capture was verified")
            return 1

        if arguments.dry_run:
            print(
                "   (dry run: the completeness check runs against the artifact once the "
                "producer has written it)"
            )
        else:
            try:
                _verify_capture(artifact, extractor)
            except Refused as refusal:
                print(f"\nFAILED: {refusal}", file=sys.stderr)
                return 1

        if arguments.backend_only:
            if arguments.dry_run:
                print("\nbackend-only dry run: the producer stage above is the whole run")
            else:
                print("\nbackend-only run: capture produced and verified; suites not run")
            return 0

        suite_lines: list[str] = []
        failures: list[str] = []
        skipped: list[str] = []
        for name, path in SUITES:
            report_path = suites_dir / f"{name}.json"
            suite_argv = [
                str(node), str(VITEST_ENTRY), "run", path,
                "--reporter=verbose", "--reporter=json", f"--outputFile={report_path}",
            ]
            code = _stage(
                f"frontend suite: {path}",
                suite_argv,
                FRONTEND,
                producer_child_env,
                suites_dir / f"{name}.log",
                arguments.dry_run,
                {"RTB_U4B_REOPEN_PROOF": str(artifact)},
            )
            if arguments.dry_run:
                suite_lines.append(f"{name}: not run (dry run)")
                continue
            if code != 0:
                failures.append(f"{name} exited {code}")
                continue
            try:
                report = _read_suite_json(report_path, name)
            except Refused as refusal:
                failures.append(str(refusal))
                continue
            line, suite_failed, suite_skipped = _suite_summary(name, report)
            suite_lines.append(line)
            failures += suite_failed
            skipped += suite_skipped

        print("\n== summary")
        for line in suite_lines:
            print(f"   {line}")
        if skipped:
            print(f"   SKIPPED LABELS ({len(skipped)}) — a complete capture skips none:")
            for label in skipped:
                print(f"     - {label}")
        if failures:
            print(f"   FAILURES ({len(failures)}):")
            for failure in failures:
                print(f"     - {failure}")
        if arguments.dry_run:
            print("   dry run: no stage was executed")
            return 0
        if failures or skipped:
            print("\nFAILED: see the suite logs and reports under the run directory")
            return 1
        print("   OK: complete capture, every label ran, 0 skipped")
        return 0
    except Refused as refusal:
        print(f"refused: {refusal}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
