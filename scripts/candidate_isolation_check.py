"""candidate_isolation_check.py — run the feature proof against the COMMITTED candidate tree.

WHY THIS EXISTS
---------------
A tree extracted from a committed ref is NOT isolated by construction. `rtb` is installed into
`./.venv` as an editable path append (`site-packages/_editable_impl_rtb.pth` holds the single
line `.../backend/src`), so a child process that inherits nothing special imports THIS checkout's
sources no matter which directory it runs in -- and a suite that reads a file relative to
`rtb.__file__` then reads this checkout's bytes while its own test file came from the candidate.
That is exactly how two pure-read tests failed in an earlier dispatch, and the earlier
explanation ("a meta-path finder outranks PYTHONPATH") was wrong: the editable install is a
plain `sys.path` append with no finder, and the real cause was an MSYS-form `/c/...` PYTHONPATH
entry that Windows Python cannot resolve.

So the isolation this script proves is IMPORT-LEVEL, and it is proved by measurement rather than
by construction:

1. `git archive <ref>` is extracted into ONE owned directory, and the extracted file set is then
   proved EQUAL to `<ref>`'s tracked set (`git ls-tree -r --name-only`): no extra file, none
   missing. That equality is also what makes a second run safe -- an existing tree is verified
   against the ref rather than replaced, so nothing is ever deleted. Nothing else is copied: the
   live config this checkout holds (`research.db`, `.rtb-oos-visual-check/`, `node_modules/`) is
   not in the ref and is refused if it appears. `git archive` and `ls-tree` read the object store
   and mutate nothing -- no `checkout-index`, no `worktree add`, no staging.
2. ADMISSION RUNS FIRST, in a child whose `PYTHONPATH` names the CANDIDATE's `backend/src` and
   `backend` (built with `pathlib` and `str()` of a resolved Windows path -- an MSYS-style
   `/c/...` entry is inert and must never reach a child), whose cwd IS the candidate root, and
   whose `TEMP`/`TMP`/`TMPDIR` point inside the owned directory. That child imports `rtb`,
   `rtb.backtest_snapshot_contract` and `rtb.reporting.assets` and prints every resolved
   `__file__`, plus the asset root `rtb.reporting.assets` DERIVES from its own path
   (`assets.py` computes `Path(__file__).resolve().parents[4]`) and every report asset it
   actually inlined. Each resolved path must lie inside the candidate. The asset half is not
   decoration: a generated page's CSS/JS is read from the repository root inferred from `rtb`,
   so an unisolated import produces a page whose stylesheet came from somewhere else.
3. Only after admission does the script RUN anything: the two pure-read tests that failed in
   the earlier dispatch, the file the delivery's proof is pinned to, and the after-reopen
   feature's own proof gate -- every child under the same confined environment.

WHAT IT DOES NOT CLAIM
----------------------
It is not an OS sandbox and it does not prove the venv is clean: `site-packages` still holds
the editable entry and a stale `rtb/reporting` tree, and this script does not touch either. It
proves the RESOLUTION the child observation actually produced, which is what the tests act on.
It also never modifies git state, installs anything, or writes outside the owned directory.

EXIT CODES
----------
    0  admission established and every stage exited 0
    1  a stage did not exit 0 (its real exit code and summary are printed)
    2  the invocation or the environment cannot run it (usage, missing interpreter, a tree
       that does not equal the ref's tracked set, an unsafe archive member)
    3  ISOLATION NOT ESTABLISHED: a resolved path lies outside the candidate, or the derived
       asset root / every inlined asset did. The message names the offending resolved path and
       the candidate root. Under `--negative-proof` this is the REQUIRED outcome (see below).

RUN (cwd = repository root)
    ./.venv/Scripts/python.exe scripts/candidate_isolation_check.py
    ./.venv/Scripts/python.exe scripts/candidate_isolation_check.py --ref HEAD
    ./.venv/Scripts/python.exe scripts/candidate_isolation_check.py --out <fresh-directory>
    ./.venv/Scripts/python.exe scripts/candidate_isolation_check.py --negative-proof

`--negative-proof` points the SAME admission check at the ambient interpreter with no candidate
on `PYTHONPATH`: `rtb` must then resolve to this checkout's editable install and the check must
REJECT it (exit 3, naming the offending path and the expected root). A control that cannot fail
proves nothing, and a check that cannot tell the candidate from this checkout proves nothing
either. It never modifies the venv, the editable install or any `site-packages` state.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
import tarfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
VENV_PYTHON = ROOT / ".venv" / "Scripts" / "python.exe"
OWNED = ROOT / ".rtb-oos-visual-check" / "delivery-commits-01"
LOGS = OWNED / "logs"
DEFAULT_CANDIDATE = OWNED / "candidate-01"

ADMISSION_MODULES: tuple[str, ...] = (
    "rtb",
    "rtb.backtest_snapshot_contract",
    "rtb.reporting.assets",
)
ADMISSION_PAGE = "backtest"

# The two pure-read tests that FAILED in the earlier candidate tree, named by the delivery's own
# record (`odd/tasks/model1-is-results.md`): they assert that an imported module's `__file__`
# equals `<repo>/backend/src/...`, which an unisolated import cannot satisfy. The third stage is
# the file the delivery pinned its proof to, and the fourth is the after-reopen feature's own
# proof gate -- the producer whose capture the frontend labels read.
PURE_READ_TESTS: tuple[str, ...] = (
    "backend/tests/test_backtest_snapshot.py::"
    "test_pure_read_contract_does_not_load_parser_reporting_or_tester",
    "backend/tests/test_backtest_snapshot_read.py::"
    "test_the_read_path_module_graph_excludes_the_builder_reporting_and_tester",
)
SELECTED_FINAL_TESTS = ("backend/tests/test_backtest_snapshot_selected_final.py",)
FEATURE_PROOF_GATE = ("backend/tests/test_api_candidate_role_snapshots.py",)

# Environment names that would change what a candidate child reads. A candidate run is about the
# candidate's bytes, so every override this checkout's own gate uses is cleared before launch.
INHERITED_OVERRIDES: tuple[str, ...] = (
    "RTB_U4B_REOPEN_PROOF",
    "RTB_U4B_REOPEN_PROOF_CORE",
    "RTB_U4B_REOPEN_PROOF_GATE",
    "RTB_U4B_PRODUCER_CMD",
)

# Directories/files that are NEVER part of a committed ref: they are live, machine-local state.
# Their presence would mean this script copied more than a ref carries, and a candidate that
# carried `research.db` would be measuring a database rather than a checkout. (`.pi/` is NOT
# here on purpose: its extension is TRACKED, so it travels with the ref like any other source.)
FORBIDDEN_IN_CANDIDATE: tuple[str, ...] = (
    ".git",
    ".rtb-oos-visual-check",
    "research.db",
    "frontend/node_modules",
)

PROBE = r'''
import hashlib
import json
import os
import sys
from pathlib import Path

report = {
    "executable": sys.executable,
    "cwd": os.getcwd(),
    "pythonpath": os.environ.get("PYTHONPATH"),
    "sys_path": [entry for entry in sys.path if "backend" in entry],
}
modules = {}
for name in ("rtb", "rtb.backtest_snapshot_contract", "rtb.reporting.assets"):
    try:
        module = __import__(name, fromlist=["__file__"])
    except Exception as error:  # noqa: BLE001 - reported as data, never swallowed
        report["failure"] = f"{name}: {type(error).__name__}: {error}"
        print(json.dumps(report))
        raise SystemExit(1)
    report.setdefault("modules", {})[name] = str(Path(module.__file__).resolve())

import rtb.reporting.assets as assets  # noqa: E402 - after the resolved-path report

search = [Path(path).resolve() for path in assets.asset_search_paths()]
report["asset_search_paths"] = [str(path) for path in search]
root = None
for path in search:
    if (path / "shared").is_dir() and (path / "backtest").is_dir():
        root = path
        break
assets_report = {
    "page": "backtest",
    "root": None if root is None else str(root),
    "search_paths": [str(path) for path in search],
}
if root is not None:
    page = assets.load_page_assets("backtest")
    inlined = {}
    for path in sorted((root / "shared").glob("*")) + sorted((root / "backtest").glob("*")):
        if not path.is_file():
            continue
        text = path.read_text(encoding="utf-8", errors="replace")
        inlined[path.relative_to(root).as_posix()] = {
            "path": str(path.resolve()),
            "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
            "inlined": text in page.css or text in page.js,
        }
    assets_report["css_bytes"] = len(page.css)
    assets_report["js_bytes"] = len(page.js)
    assets_report["js_sha256"] = hashlib.sha256(page.js.encode("utf-8")).hexdigest()
    assets_report["files"] = inlined
report["assets"] = assets_report
print(json.dumps(report))
'''.lstrip("\n")


class Refused(Exception):
    """The invocation or the environment cannot run this: nothing was executed."""


class CandidateIsolationError(RuntimeError):
    """A resolved path lies outside the candidate tree: the bytes are not the candidate's."""


def _key(path: str | Path) -> str:
    """A comparison key for a path: resolved, with platform case/separator folding.

    Windows resolves `C:/x` and `c:\\x` to one directory, so a predicate that compares the
    strings verbatim would report a false escape (or a false containment) on the same tree.
    """
    return os.path.normcase(str(Path(path).resolve()))


def resolved_inside(path: str | Path, root: str | Path) -> bool:
    """True when `path`, resolved, is `root` or lies inside it."""
    folded = _key(path)
    base = _key(root)
    return folded == base or folded.startswith(base.rstrip(os.sep) + os.sep)


def require_inside(label: str, path: str | Path, candidate_root: Path) -> str:
    """Prove one resolved path belongs to the candidate, or refuse naming both paths."""
    resolved = str(Path(path).resolve())
    if not resolved_inside(resolved, candidate_root):
        raise CandidateIsolationError(
            f"{label} resolved to {resolved}, which is OUTSIDE the candidate tree "
            f"{candidate_root}. The bytes being imported and read are not the committed "
            "candidate's, so nothing this run measures is evidence about that ref."
        )
    return resolved


def check_admission(probe: dict, candidate_root: Path) -> list[str]:
    """Every resolved rtb path, the derived asset root and its inlined assets must be inside.

    Returns the confirmed paths, so the caller prints what was PROVED rather than that a check
    ran.
    """
    if probe.get("failure"):
        raise CandidateIsolationError(
            f"the admission probe could not import the candidate's own modules: "
            f"{probe['failure']}"
        )
    modules = probe.get("modules")
    if not isinstance(modules, dict) or not modules:
        raise CandidateIsolationError("the admission probe reported no resolved module path")
    confirmed = [
        require_inside(module, resolved, candidate_root)
        for module, resolved in sorted(modules.items())
    ]

    assets = probe.get("assets")
    if not isinstance(assets, dict) or not assets.get("root"):
        raise CandidateIsolationError(
            "rtb.reporting.assets resolved no presentation-asset root, so a generated page in "
            "this candidate would have no stylesheet at all"
        )
    confirmed.append(
        require_inside(
            f"assets.asset_search_paths()[0] ({ADMISSION_PAGE})", assets["root"], candidate_root
        )
    )
    files = assets.get("files")
    if not isinstance(files, dict) or not files:
        raise CandidateIsolationError(
            f"rtb.reporting.assets reported no file for page {ADMISSION_PAGE!r}, so nothing it "
            "inlined can be traced to the candidate"
        )
    inlined = sorted(name for name, entry in files.items() if entry.get("inlined"))
    if not inlined:
        raise CandidateIsolationError(
            f"not one of the {len(files)} asset file(s) under the resolved root was actually "
            f"inlined into the {ADMISSION_PAGE!r} page, so the page's CSS/JS cannot be traced "
            "to candidate bytes"
        )
    for name in inlined:
        confirmed.append(
            require_inside(f"inlined asset {name}", files[name]["path"], candidate_root)
        )
    return confirmed


def candidate_env(candidate_root: Path, temp_dir: Path, *, isolated: bool) -> dict[str, str]:
    """The child environment: the candidate on PYTHONPATH, temp inside the owned tree.

    The two entries are built with `pathlib` and `str()` of a RESOLVED path, which is Windows
    form on Windows. A POSIX-style `/c/...` entry is unresolvable to Windows Python: the child
    then falls back to the editable install and imports this checkout, which is the failure this
    module exists to detect -- so the form is built here, once, and never assembled by hand.
    """
    env = dict(os.environ)
    if isolated:
        env["PYTHONPATH"] = os.pathsep.join(
            [
                str((candidate_root / "backend" / "src").resolve()),
                str((candidate_root / "backend").resolve()),
            ]
        )
    else:
        env.pop("PYTHONPATH", None)
    for name in ("TEMP", "TMP", "TMPDIR"):
        env[name] = str(temp_dir)
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    for name in INHERITED_OVERRIDES:
        env.pop(name, None)
    return env


def _log_path(name: str) -> Path:
    LOGS.mkdir(parents=True, exist_ok=True)
    return LOGS / f"candidate-isolation-{name}.log"


def _run(
    label: str,
    argv: list[str],
    cwd: Path,
    env: dict[str, str],
    log_name: str,
    input_text: str | None = None,
) -> tuple[int, str]:
    """Run one child in the foreground, tee its output to an owned log, return its own code."""
    log_path = _log_path(log_name)
    print(f"\n== {label}")
    print(f"   cd {cwd}")
    print(f"   PYTHONPATH={env.get('PYTHONPATH')}")
    print(f"   TEMP={env.get('TEMP')}")
    completed = subprocess.run(
        argv,
        cwd=str(cwd),
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        input=None if input_text is None else input_text.encode("utf-8"),
        check=False,
    )
    output = completed.stdout.decode("utf-8", errors="replace")
    log_path.write_text(output, encoding="utf-8", newline="\n")
    print(f"   exit code: {completed.returncode}")
    print(f"   output:    {log_path}")
    return completed.returncode, output


def _pytest_argv(paths: tuple[str, ...]) -> list[str]:
    """One pytest command shape, for every stage: no repository cache, explicit paths."""
    return [
        str(VENV_PYTHON), "-m", "pytest", "-q", "-p", "no:cacheprovider", *paths,
    ]


_COUNT = re.compile(r"(\d+) (passed|failed|skipped|error|errors|deselected)")


def _counts(output: str) -> dict[str, int]:
    """The counts pytest's OWN summary states: the last number per word in its output.

    Read from the text pytest printed rather than counted by hand, so a stage that reports
    `deselected` or `errors` cannot be summarised into a cleaner number than it produced.
    """
    counts: dict[str, int] = {}
    for line in output.splitlines():
        for number, word in _COUNT.findall(line):
            counts[word.rstrip("s")] = int(number)
    return counts


def _git(argv: list[str]) -> str:
    """Run one read-only git command in this repository and return its stdout."""
    completed = subprocess.run(
        ["git", *argv], cwd=str(ROOT), capture_output=True, check=False
    )
    if completed.returncode != 0:
        raise Refused(
            f"git {' '.join(argv)} exited {completed.returncode}: "
            f"{completed.stderr.decode('utf-8', errors='replace').strip()}"
        )
    return completed.stdout.decode("utf-8", errors="replace")


def tracked_paths(ref: str) -> list[str]:
    """Every path the ref carries, straight from the object store. Read-only."""
    return [line for line in _git(["ls-tree", "-r", "--name-only", ref]).splitlines() if line]


def _candidate_files(destination: Path) -> list[str]:
    return sorted(
        path.relative_to(destination).as_posix()
        for path in destination.rglob("*")
        if path.is_file()
    )


def _prove_tree_is_the_ref(destination: Path, ref: str, members: list[str] | None) -> list[str]:
    """Prove the candidate holds EXACTLY the ref's tracked files -- no more, no fewer.

    This is the check that makes reusing an already-extracted tree safe (an interrupted
    extraction, or a tree from another ref, is refused rather than measured), and it is also
    what states the requirement directly: a live file such as `research.db` cannot be in the
    ref, so it cannot be in a tree that equals the ref.
    """
    expected = sorted(tracked_paths(ref))
    actual = sorted(members) if members is not None else _candidate_files(destination)
    if actual != expected:
        missing = sorted(set(expected) - set(actual))[:5]
        extra = sorted(set(actual) - set(expected))[:5]
        raise Refused(
            f"the candidate tree does not equal {ref}'s tracked set: "
            f"{len(expected)} tracked path(s) expected, {len(actual)} present"
            + (f"; missing e.g. {missing}" if missing else "")
            + (f"; extra e.g. {extra}" if extra else "")
        )
    for forbidden in FORBIDDEN_IN_CANDIDATE:
        if (destination / forbidden).exists():
            raise Refused(
                f"the candidate tree carries {forbidden}, which is live machine-local state and "
                "never a tracked byte of a ref"
            )
    print(
        f"   the tree EQUALS {ref}'s tracked set: {len(expected)} file(s); live state absent: "
        + ", ".join(FORBIDDEN_IN_CANDIDATE)
    )
    return expected


def extract_candidate(ref: str, destination: Path) -> list[str]:
    """Extract `git archive <ref>` into `destination`. Read-only with respect to git state."""
    destination.mkdir(parents=True, exist_ok=False)
    argv = ["git", "archive", "--format=tar", ref]
    print(f"\n== candidate tree from {ref}")
    print(f"   {argv[0]} {' '.join(argv[1:])}  ->  {destination}")
    process = subprocess.Popen(
        argv, cwd=str(ROOT), stdout=subprocess.PIPE, stderr=subprocess.PIPE,
    )
    members: list[str] = []
    try:
        assert process.stdout is not None
        with tarfile.open(fileobj=process.stdout, mode="r|") as archive:
            for member in archive:
                name = member.name
                target = (destination / name).resolve()
                if not resolved_inside(target, destination):
                    raise Refused(
                        f"the archive member {name!r} would extract outside {destination}; "
                        "refusing the whole tree"
                    )
                if member.issym() or member.islnk():
                    raise Refused(f"the archive carries a link member {name!r}; refusing")
                archive.extract(member, path=str(destination), filter="data")
                if member.isfile():
                    members.append(name)
    finally:
        if process.stdout is not None:
            process.stdout.close()
        code = process.wait()
    stderr = process.stderr.read().decode("utf-8", errors="replace") if process.stderr else ""
    if code != 0:
        raise Refused(f"git archive exited {code}: {stderr.strip()}")
    print(f"   tracked files extracted: {len(members)}")
    _prove_tree_is_the_ref(destination, ref, members)
    return members


def admit(
    candidate_root: Path, temp_dir: Path, *, isolated: bool, log_name: str
) -> list[str]:
    """Run the admission probe and prove every resolved path belongs to the candidate."""
    temp_dir.mkdir(parents=True, exist_ok=True)
    env = candidate_env(candidate_root, temp_dir, isolated=isolated)
    label = (
        "admission: import rtb from the candidate"
        if isolated
        else "admission control: the SAME check with no candidate on PYTHONPATH"
    )
    code, output = _run(
        label,
        [str(VENV_PYTHON), "-"],
        candidate_root,
        env,
        log_name,
        input_text=PROBE,
    )
    if code != 0:
        raise CandidateIsolationError(
            f"the admission probe exited {code}; its own output is the log above"
        )
    line = [row for row in output.splitlines() if row.startswith("{")]
    if not line:
        raise CandidateIsolationError("the admission probe printed no JSON report")
    probe = json.loads(line[-1])
    confirmed = check_admission(probe, candidate_root)
    print("   resolved and PROVED inside the candidate:")
    for path in confirmed:
        print(f"     - {path}")
    print(f"   pythonpath: {probe.get('pythonpath')}")
    print(f"   sys.path backend entries: {probe.get('sys_path')}")
    assets = probe["assets"]
    print(
        f"   inlined for page {assets['page']!r}: "
        + ", ".join(
            f"{name} {len(entry['sha256'])}" for name, entry in sorted(assets["files"].items())
            if entry.get("inlined")
        )
        + f" (js {assets.get('js_bytes')} B, css {assets.get('css_bytes')} B)"
    )
    return confirmed


def _stage(
    title: str, paths: tuple[str, ...], candidate_root: Path, env: dict[str, str], log_name: str
) -> int:
    for relative in paths:
        target = candidate_root / relative.split("::")[0]
        if not target.is_file():
            raise Refused(
                f"the candidate tree has no {relative.split('::')[0]}; the ref does not carry "
                "the surface this stage measures"
            )
    code, output = _run(title, _pytest_argv(paths), candidate_root, env, log_name)
    counts = _counts(output)
    print(
        "   labels: "
        + ", ".join(f"{word} {count}" for word, count in sorted(counts.items()))
    )
    if code != 0:
        tail = output.strip().splitlines()[-12:]
        for row in tail:
            print(f"   {row}")
    return code


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=(
            "Prove the isolated COMMITTED candidate -- not this checkout's editable install -- is "
            "what imports and runs, then run the feature proof against it."
        )
    )
    parser.add_argument("--ref", default="HEAD", help="the committed ref to extract (default HEAD)")
    parser.add_argument(
        "--out",
        default=None,
        help=(
            f"the owned candidate directory (default {DEFAULT_CANDIDATE}); an existing tree is "
            "verified against the ref, never replaced or deleted"
        ),
    )
    parser.add_argument(
        "--negative-proof",
        action="store_true",
        help=(
            "point the SAME admission check at the ambient interpreter with no candidate on "
            "PYTHONPATH; the check MUST reject it (exit 3) or it proves nothing"
        ),
    )
    parser.add_argument(
        "--check-only",
        action="store_true",
        help="run admission and stop before the pytest stages",
    )
    arguments = parser.parse_args(argv)

    try:
        if not VENV_PYTHON.is_file():
            raise Refused(
                f"the pinned interpreter {VENV_PYTHON} is missing; build the environment as "
                "CLAUDE.md's Toolchain section records"
            )
        destination = (
            Path(arguments.out).expanduser().resolve() if arguments.out else DEFAULT_CANDIDATE
        )
        if not resolved_inside(destination, ROOT):
            raise Refused(f"{destination} is outside the repository at {ROOT}")
        LOGS.mkdir(parents=True, exist_ok=True)
        print("candidate isolation check")
        print(f"  repository: {ROOT}")
        print(f"  candidate:  {destination}")

        if arguments.negative_proof:
            # The control runs the SAME check over an EXISTING extracted candidate: same tree,
            # same predicate, and the only difference is the candidate's absence from the
            # child's PYTHONPATH. That is what makes the rejection evidence about the check
            # rather than about a tree nobody ever isolated.
            if not (destination / "backend" / "src" / "rtb").is_dir():
                raise Refused(
                    f"--negative-proof checks an EXISTING candidate tree, and {destination} holds "
                    "no backend/src/rtb; run this script once to extract one"
                )
            print("\n== negative proof (the control that MUST be rejected)")
            try:
                admit(
                    destination,
                    destination / "tmp",
                    isolated=False,
                    log_name="negative-proof",
                )
            except CandidateIsolationError as rejection:
                print(f"\nREJECTED as required (exit 3):\n  {rejection}")
                return 3
            print(
                "\nFAILED: the admission check accepted this checkout with no candidate on "
                "PYTHONPATH, so it cannot tell the candidate from the editable install"
            )
            return 1

        if destination.exists():
            # An existing tree is VERIFIED against the ref rather than replaced: the equality
            # check below is what makes that safe, and nothing is ever deleted.
            print(
                f"\n== candidate tree already present at {destination}: verifying it equals "
                f"{arguments.ref}'s tracked set instead of extracting again"
            )
            _prove_tree_is_the_ref(destination, arguments.ref, None)
        else:
            members = extract_candidate(arguments.ref, destination)
            if not members:
                raise Refused(f"git archive {arguments.ref} extracted no file")
        confirmed = admit(
            destination, destination / "tmp", isolated=True, log_name="admission-candidate"
        )
        if arguments.check_only:
            print(f"\nadmission established for {len(confirmed)} resolved path(s); no stage run")
            return 0

        env = candidate_env(destination, destination / "tmp", isolated=True)
        stages = (
            (
                "the two pure-read tests that failed in the earlier candidate tree",
                PURE_READ_TESTS,
                "pure-read",
            ),
            ("the file the delivery's proof is pinned to", SELECTED_FINAL_TESTS, "selected-final"),
        )
        codes: dict[str, int] = {}
        for title, paths, log_name in stages:
            codes[log_name] = _stage(f"candidate stage: {title}", paths, destination, env, log_name)

        proof_capture = destination / "proof" / "u4b-reopen-proof.json"
        proof_capture.parent.mkdir(parents=True, exist_ok=True)
        feature_env = dict(env)
        feature_env["RTB_U4B_REOPEN_PROOF"] = str(proof_capture)
        codes["feature-proof-gate"] = _stage(
            "candidate stage: the after-reopen feature proof gate (writes its own capture)",
            FEATURE_PROOF_GATE,
            destination,
            feature_env,
            "feature-proof-gate",
        )

        print("\n== summary")
        for name, code in codes.items():
            print(f"   {name}: exit {code}")
        if proof_capture.is_file():
            raw = proof_capture.read_bytes()
            print(
                f"   capture written by candidate bytes: {len(raw):,} B, "
                f"sha256 {hashlib.sha256(raw).hexdigest()[:16]}... at {proof_capture}"
            )
        failed = sorted(name for name, code in codes.items() if code != 0)
        if failed:
            print(f"\nFAILED: {', '.join(failed)} did not exit 0")
            return 1
        print("\nOK: admission established and every stage exited 0")
        return 0
    except CandidateIsolationError as rejection:
        print(f"\nISOLATION NOT ESTABLISHED (exit 3):\n  {rejection}")
        return 3
    except Refused as refusal:
        print(f"refused: {refusal}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
