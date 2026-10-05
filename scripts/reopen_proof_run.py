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
fixture and never runs git. Everything it writes goes under the run directory: the capture, the
suite reports and the logs. It also disables the caches its children would otherwise leave behind
in the repository (`-p no:cacheprovider` and `PYTHONDONTWRITEBYTECODE=1`), because exporting
`TEMP`/`TMP`/`TMPDIR` does not constrain them; the vitest children may still refresh their own
gitignored transform cache under `frontend/node_modules/`. The database it creates is disposable,
under the run directory, and nothing is committed.

EXIT CODES
----------
    0  every stage ran, the capture was complete, and no label skipped
    1  a stage failed, the artifact is missing/incomplete, or a label skipped
    2  the invocation or the environment cannot run it (usage, missing interpreter or
       vitest, an artifact already present at the target path)

SIDE EFFECTS, BOUNDED
---------------------
One directory is created (and its `tmp/` and `suites/` subdirectories). `TEMP`/`TMP`/`TMPDIR`
are pointed at `tmp/` for every child process, so the producer's pytest tree and the
frontend's caches land inside the run directory instead of the machine's ambient temp.
Nothing is deleted: if the artifact path already holds a file (the producer creates it
EXCLUSIVELY), this script refuses and names the file rather than overwriting it. For the
same reason it CLEARS an inherited `RTB_U4B_REOPEN_PROOF_CORE` for every child process: a
run that means to use the complete capture it just produced must not be able to read a
different artifact because of an ambient override.

RUN (cwd = repository root)
    ./.venv/Scripts/python.exe scripts/reopen_proof_run.py
    ./.venv/Scripts/python.exe scripts/reopen_proof_run.py --out <fresh-directory>
    ./.venv/Scripts/python.exe scripts/reopen_proof_run.py --backend-only
    ./.venv/Scripts/python.exe scripts/reopen_proof_run.py --dry-run
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import os
import shutil
import subprocess
import sys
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


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=(
            "Produce a COMPLETE after-reopen capture in one owned directory, verify it, and "
            "run the three frontend suites against it with no skips."
        )
    )
    parser.add_argument(
        "--out",
        default=None,
        help=(
            "the owned directory to write into; default: the fixed run directory under "
            "RTB_REOPEN_PROOF_OUT, else .rtb-oos-visual-check/"
        ),
    )
    parser.add_argument(
        "--backend-only",
        action="store_true",
        help="produce and verify the capture, then stop before the frontend suites",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="print the exact commands and paths without executing anything",
    )
    arguments = parser.parse_args(argv)

    try:
        extractor = _load_extractor()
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

        producer_env = dict(os.environ)
        producer_env["RTB_U4B_REOPEN_PROOF"] = str(artifact)
        producer_env.pop("RTB_U4B_REOPEN_PROOF_CORE", None)
        for name in ("TEMP", "TMP", "TMPDIR"):
            producer_env[name] = str(temp_dir)
        # A child pytest writes .pytest_cache beside its rootdir and bytecode beside its sources;
        # neither is bounded by TEMP/TMP/TMPDIR, so both are switched off rather than trusted to
        # .gitignore. The repository gate is `ruff check`, which does not read caches either way.
        producer_env["PYTHONDONTWRITEBYTECODE"] = "1"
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

        producer_argv = [
            str(VENV_PYTHON), "-m", "pytest", "-q", "-p", "no:cacheprovider",
            PRODUCER_TEST, "-k", PRODUCER_LABEL,
        ]
        code = _stage(
            "producer (writes the complete capture)",
            producer_argv,
            ROOT,
            producer_env,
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
                producer_env,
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
