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

1. `git archive <ref>` is extracted into ONE owned directory, and the extracted tree is then
   proved EQUAL to `<ref>`'s tracked set **by CONTENT, not by file names**: the ref's
   path -> blob OID map (`git ls-tree -r <ref>`) is compared against the cleaned OID of every
   extracted file, computed with ONE batched `git hash-object --stdin-paths` call over the whole
   tree (1573 files in well under a second). "Cleaned" is deliberate and measured: `git archive`
   writes the working-tree form here (`core.autocrlf=true`), so `--no-filters` mismatched 1508 of
   the 1573 files while the filtered hash, run with the candidate as the work tree and
   ref-relative paths so the ref's own `.gitattributes` applies, matched 1573 of 1573. That is
   git's own content identity, the same one `git status` uses; a line-ending-only difference git
   would normalize is disclosed as the one thing it does not distinguish. A missing file, an
   extra file, and a file whose bytes differ all refuse, naming the offending paths — and a
   reused tree whose files were edited but not renamed can no longer pass, which a name-only
   comparison could not see. The paths THIS script generates under that tree (`tmp/`,
   `proof/`, `logs/`, `proof-manifest.json`) are excluded one entry at a time, by name, and that
   exclusion is itself REFUSED if any of those names is a tracked path of the ref: an exclusion
   that could hide a real tracked-file edit is not an exclusion.
2. The proof is RECORDED and the tree is RE-RUNNABLE. Immediately after extraction the OID map
   is written to `<out>/proof-manifest.json` together with the resolved ref commit, so a tree
   can be re-verified against the ref WITHOUT re-extracting. An existing `--out` is therefore
   handled explicitly rather than silently reused: its content is re-proved against the same
   ref commit and against its own manifest, and any disagreement refuses and names the paths.
   A tree this script did not extract carries no manifest, so it is REFUSED (a name-equal tree
   from another ref, or one whose bytes were edited in place, has nothing to prove it); the
   remedy is a fresh `--out`. A tree that already carries a COMPLETED proof capture is refused
   for a full run because the proof's producer creates its artifact exclusively and this script
   never deletes evidence — `--check-only` still re-verifies it, and it never touches the
   capture.
3. ADMISSION RUNS FIRST, in a child whose `PYTHONPATH` names the CANDIDATE's `backend/src` and
   `backend` (built with `pathlib` and `str()` of a resolved Windows path -- an MSYS-style
   `/c/...` entry is inert and must never reach a child), whose cwd IS the candidate root, and
   whose `TEMP`/`TMP`/`TMPDIR` point inside the owned directory. That child imports `rtb`,
   `rtb.backtest_snapshot_contract` and `rtb.reporting.assets` and prints every resolved
   `__file__`, plus the asset root `rtb.reporting.assets` DERIVES from its own path
   (`assets.py` computes `Path(__file__).resolve().parents[4]`) and every report asset it
   actually inlined — and then EVERY module the interpreter actually loaded whose file either
   carries a `backend/src` path segment or lies under that derived asset root. The claim is
   therefore about the LOADED GRAPH, not about the three names the probe happened to import: a
   straggler under another checkout's `backend/src` is reported by name and refused. The asset
   half is not decoration and it is deliberately NARROW: a generated page's CSS/JS is read from
   the repository root inferred from `rtb`, so an unisolated import produces a page whose
   stylesheet came from somewhere else — and only the `backtest` page's inlined assets are
   proved here, not every page's.
4. Only after admission does the script RUN anything: the two pure-read tests that failed in
   the earlier dispatch, the file the delivery's proof is pinned to, and the after-reopen
   feature's own proof gate -- every child under the same confined environment.

WHERE IT WRITES
---------------
Every destination is an explicit resolved absolute path inside this repository, and it is
verified before the child that writes it is launched:

* the candidate tree: `--out`, default `<owned>/candidate-01`;
* the logs: `--logs`, default `<out>/logs/`, one file per stage.

`--out` and `--logs` must both resolve inside the repository, and the candidate's temp
directory stays inside the candidate. Nothing else is written, nothing is deleted, and no git
state is mutated: `git archive`, `ls-tree`, `hash-object` and `rev-parse` only read the object
store — no `checkout-index`, no `worktree add`, no staging.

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
       that does not equal the ref's tracked set by content, a reused tree with no manifest or
       from another ref, a completed proof capture on a full re-run, an unsafe archive member,
       a destination outside the repository)
    3  ISOLATION NOT ESTABLISHED: a resolved path lies outside the candidate, or the derived
       asset root / an inlined asset / a swept module did. The message names the offending
       resolved path and the candidate root. Under `--negative-proof` this is the REQUIRED,
       and ONLY accepted, outcome.
    4  the isolation check could not be COMPLETED: the probe failed to import, printed no JSON
       report, reported no asset root or no inlined asset, or the sweep had nothing to inspect.
       This is deliberately NOT exit 3 and is never accepted as the negative proof's rejection,
       because "the check could not run" and "the check caught an escape" are different facts.

RUN (cwd = repository root)
    ./.venv/Scripts/python.exe scripts/candidate_isolation_check.py
    ./.venv/Scripts/python.exe scripts/candidate_isolation_check.py --ref HEAD
    ./.venv/Scripts/python.exe scripts/candidate_isolation_check.py --out <fresh-directory>
    ./.venv/Scripts/python.exe scripts/candidate_isolation_check.py --logs <owned-directory>
    ./.venv/Scripts/python.exe scripts/candidate_isolation_check.py --negative-proof

`--negative-proof` points the SAME admission check at the ambient interpreter with no candidate
on `PYTHONPATH`: `rtb` must then resolve to this checkout's editable install and the check must
REJECT it (exit 3, naming the offending path and the expected root). A control that cannot fail
proves nothing, and a check that cannot tell the candidate from this checkout proves nothing
either. It requires that SPECIFIC rejection: any other failure is exit 4 and says so, so a
missing file or an unreadable probe cannot stand in for the escape the control exists to
demonstrate. It never modifies the venv, the editable install or any `site-packages` state.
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
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
VENV_PYTHON = ROOT / ".venv" / "Scripts" / "python.exe"
OWNED = ROOT / ".rtb-oos-visual-check" / "delivery-commits-01"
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
    "RTB_U4B_GATE_DIR",
    "RTB_U4B_GATE_REPORT",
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

# What THIS script generates under the candidate it extracted. Excluded from the ref comparison
# by NAME, one entry at a time -- never by a blanket "ignore untracked files" rule, which is how
# a real tracked-file edit would hide. `_generated_names()` refuses the exclusion outright when
# any of these is a tracked path of the ref.
MANIFEST_NAME = "proof-manifest.json"
GENERATED_IN_CANDIDATE: tuple[str, ...] = ("tmp", "proof", "logs", MANIFEST_NAME)
PROOF_RELATIVE = Path("proof") / "u4b-reopen-proof.json"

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

# EVERY module the interpreter actually loaded, so the caller can judge the whole loaded graph
# rather than the three names above. Reported unfiltered: the caller owns the predicate, and a
# filter applied only here could hide a straggler from the caller that must refuse it.
loaded = {}
for name, module in list(sys.modules.items()):
    file = getattr(module, "__file__", None)
    if not file:
        continue
    try:
        loaded[name] = str(Path(file).resolve())
    except (OSError, ValueError):  # pragma: no cover - reported by absence, never fatal
        continue
report["modules_all"] = loaded
report["modules_scanned"] = len(sys.modules)
print(json.dumps(report))
'''.lstrip("\n")


class Refused(Exception):
    """The invocation or the environment cannot run this: nothing was executed."""


class CandidateIsolationError(RuntimeError):
    """The check could not be COMPLETED, so nobody can say the bytes are the candidate's."""


class ResolvedPathOutsideCandidate(CandidateIsolationError):
    """A resolved path lies outside the candidate: the bytes are not the candidate's.

    This is the ONE condition `--negative-proof` accepts. It names the offending resolved path
    and the candidate root, so the rejection is evidence about what was observed rather than a
    generic failure standing in for it.
    """


EXIT_OK = 0
EXIT_STAGE_FAILED = 1
EXIT_REFUSED = 2
EXIT_ESCAPE = 3
EXIT_INCOMPLETE = 4


def exit_code_for(error: BaseException) -> int:
    """The ONE mapping from a failure to this script's exit code.

    The split is the point: `3` means a resolved path was OBSERVED outside the candidate, `4`
    means the check could not be completed at all (probe failed, no report, no asset root, an
    empty sweep), and `2` means the invocation or the environment never ran. A control that
    requires the escape must not accept "the check could not run" as its rejection, so the two
    never share a code.
    """
    if isinstance(error, ResolvedPathOutsideCandidate):
        return EXIT_ESCAPE
    if isinstance(error, CandidateIsolationError):
        return EXIT_INCOMPLETE
    if isinstance(error, Refused):
        return EXIT_REFUSED
    raise TypeError(f"{type(error).__name__} is not a failure this script classifies")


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
    if not os.path.isabs(str(path)):
        raise CandidateIsolationError(
            f"{label} reported {str(path)!r}, which is not an absolute path, so the check cannot "
            "say what was actually resolved and refuses rather than guessing from a cwd"
        )
    resolved = str(Path(path).resolve())
    if not resolved_inside(resolved, candidate_root):
        raise ResolvedPathOutsideCandidate(
            f"{label} resolved to {resolved}, which is OUTSIDE the candidate tree "
            f"{candidate_root}. The bytes being imported and read are not the committed "
            "candidate's, so nothing this run measures is evidence about that ref."
        )
    return resolved


def is_candidate_relevant_module(path: str | Path, asset_root: str | Path) -> bool:
    """True for a loaded module this check must be able to account for.

    Two shapes qualify, and nothing else: a module whose file carries a `backend/src` path
    segment (`rtb` and every submodule of it lives there, whichever checkout it came from), and
    a module whose file lies under the asset root `rtb.reporting.assets` derived. The predicate
    is deliberately here rather than in the probe: a filter that only the child applied could
    hide a straggler from the caller that is supposed to refuse it.

    Separators are folded through `normcase` and then back to forward slashes, because
    `normcase` on Windows converts every `/` into a backslash, and a segment test written
    against the raw posix form would then select nothing at all.
    """
    normalized = os.path.normcase(str(Path(path).as_posix())).replace("\\", "/")
    if "/backend/src/" in normalized or normalized.endswith("/backend/src"):
        return True
    return resolved_inside(path, asset_root)


def check_admission(probe: dict, candidate_root: Path) -> list[str]:
    """Every resolved rtb path, the derived asset root, its inlined assets and the loaded graph.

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
    asset_root = assets["root"]
    confirmed.append(
        require_inside(
            f"assets.asset_search_paths()[0] ({ADMISSION_PAGE})", asset_root, candidate_root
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
    confirmed += check_module_sweep(probe, candidate_root, asset_root)
    return confirmed


def check_module_sweep(
    probe: dict, candidate_root: Path, asset_root: str | Path
) -> list[str]:
    """EVERY loaded module inside the candidate's import surface, from the child's own list.

    A probe that reports three resolved modules proves three modules. This reads the whole
    `sys.modules` snapshot instead and requires every entry the predicate selects to be inside
    the candidate, so a module that was loaded from another checkout is an offender rather than
    an absence. An empty selection is a REFUSAL: a sweep that inspected nothing must not read as
    a sweep that found nothing.
    """
    loaded = probe.get("modules_all")
    if not isinstance(loaded, dict) or not loaded:
        raise CandidateIsolationError(
            "the admission probe reported no loaded-module snapshot, so the sweep of the "
            "child's import graph cannot be made"
        )
    named = probe.get("modules")
    if not isinstance(named, dict) or set(named) - set(loaded):
        raise CandidateIsolationError(
            "the admission probe's loaded-module snapshot does not contain the modules it "
            "reported by name, so the sweep and the named report disagree about what ran"
        )
    interesting = {
        name: path
        for name, path in loaded.items()
        if isinstance(path, str) and is_candidate_relevant_module(path, asset_root)
    }
    if not interesting:
        raise CandidateIsolationError(
            "the sweep selected none of the "
            f"{len(loaded)} loaded module(s) as living under a backend/src or under the derived "
            "asset root, so it would pass by inspecting nothing"
        )
    confirmed: list[str] = []
    for name, path in sorted(interesting.items()):
        confirmed.append(require_inside(f"swept module {name}", path, candidate_root))
    selected = len(confirmed)
    print(
        f"   loaded-module sweep: {selected} of {len(loaded)} reported module file(s) "
        f"({probe.get('modules_scanned')} entries in sys.modules) live under a `backend/src` "
        "path segment or under the derived asset root, and every one of them is inside the "
        "candidate"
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


def _run(
    label: str,
    argv: list[str],
    cwd: Path,
    env: dict[str, str],
    log_path: Path,
    input_text: str | None = None,
) -> tuple[int, str]:
    """Run one child in the foreground, tee its output to an owned log, return its own code.

    The log destination is resolved and proved inside the repository BEFORE the child starts:
    the caller chose it, and a run whose output would land somewhere nobody chose is refused
    rather than launched.
    """
    resolved_log = log_path.resolve()
    if not resolved_inside(resolved_log, ROOT):
        raise Refused(
            f"the stage log {resolved_log} is outside the repository at {ROOT}; every "
            "destination this script writes is an explicit path inside the checkout that runs it"
        )
    resolved_log.parent.mkdir(parents=True, exist_ok=True)
    print(f"\n== {label}")
    print(f"   cd {cwd}")
    print(f"   log: {resolved_log}")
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
    resolved_log.write_text(output, encoding="utf-8", newline="\n")
    print(f"   exit code: {completed.returncode}")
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


def parse_ls_tree(text: str) -> dict[str, str]:
    """`git ls-tree -r` output as path -> blob OID. Pure: the caller supplies the text.

    The record shape is `<mode> <type> <oid>\\t<path>`; anything else is a hard refusal, because
    a silently skipped line would be a tracked path this comparison never checks.
    """
    oids: dict[str, str] = {}
    for line in text.splitlines():
        if not line.strip():
            continue
        meta, tab, path = line.partition("\t")
        fields = meta.split()
        if not tab or len(fields) != 3:
            raise Refused(f"git ls-tree printed a record this check cannot read: {line!r}")
        mode, kind, oid = fields
        if kind != "blob" or len(oid) != 40:
            raise Refused(
                f"git ls-tree reports {path!r} as {kind} {oid!r}; a committed candidate is "
                "compared by blob OID and nothing else"
            )
        oids[path] = oid
    return oids


def ref_blob_oids(ref: str) -> dict[str, str]:
    """Every path `<ref>` carries and its blob OID, straight from the object store."""
    return parse_ls_tree(_git(["ls-tree", "-r", ref]))


def ref_commit(ref: str) -> str:
    """The resolved commit of `ref`, recorded in the manifest so a moved ref is visible."""
    return _git(["rev-parse", "--verify", f"{ref}^{{commit}}"]).strip()


def hash_object_oids(base: Path, relative_paths: list[str]) -> dict[str, str]:
    """The ref-side blob OID of every extracted file, in ONE batched `git hash-object` call.

    WHY FILTERS, AND NOT `--no-filters` -- MEASURED, because the obvious rule is wrong here.
    The premise that `git archive` emits the blob's raw bytes does NOT hold on this machine:
    `core.autocrlf` is `true`, so the archive writes the WORKING-TREE form of a text file. The
    extracted `README.md` carries CRLF and hashes under `--no-filters` to `a4d0e066...` where
    `HEAD:README.md` is `537b2d0b...`; with filters it hashes back to `537b2d0b...` exactly.
    Measured over the whole ref at 6813d906: `--no-filters` mismatched 1508 of 1573 files (65
    matched) and the filtered hash matched 1573 of 1573. So the comparison is git's OWN content
    identity -- which is also the only comparison that can be agreed with `git status` -- and
    the `--no-filters` variant would have refused a perfectly good candidate.

    The candidate is the WORK TREE (`GIT_WORK_TREE`) and the paths are ref-relative, so the
    attribute source is the candidate's own `.gitattributes` (which the archive carries) with
    patterns matching exactly as they do for a real checkout; `git` still runs against this
    repository's object store and config, read-only. `--stdin-paths` needs a repository even for
    files outside it, and the paths are therefore passed in ref-relative, forward-slash form.

    Residual, disclosed: a line-ending-only difference that git's clean filter normalizes is not
    a content difference in git's model -- `git status` in a real checkout of the ref would not
    report it either -- and this comparison does not distinguish it. Every other byte edit does
    change the cleaned OID and is refused by name.
    """
    if not relative_paths:
        return {}
    env = dict(os.environ)
    env["GIT_DIR"] = str(ROOT / ".git")
    env["GIT_WORK_TREE"] = str(base)
    completed = subprocess.run(
        ["git", "hash-object", "--stdin-paths"],
        cwd=str(base),
        env=env,
        capture_output=True,
        input=("\n".join(relative_paths) + "\n").encode("utf-8"),
        check=False,
    )
    if completed.returncode != 0:
        raise Refused(
            f"git hash-object exited {completed.returncode}: "
            f"{completed.stderr.decode('utf-8', errors='replace').strip()}"
        )
    oids = [line.strip() for line in completed.stdout.decode("utf-8").splitlines() if line]
    if len(oids) != len(relative_paths):
        raise Refused(
            f"git hash-object returned {len(oids)} OID(s) for {len(relative_paths)} file(s), so "
            "the content comparison cannot be trusted and refuses"
        )
    return dict(zip(relative_paths, oids, strict=True))


def compare_blob_maps(expected: dict[str, str], actual: dict[str, str], limit: int = 8) -> None:
    """Refuse unless the two path -> OID maps agree, naming what disagrees."""
    missing = sorted(set(expected) - set(actual))
    extra = sorted(set(actual) - set(expected))
    mismatched = sorted(
        path for path in set(expected) & set(actual) if expected[path] != actual[path]
    )
    if not (missing or extra or mismatched):
        return
    parts = []
    if missing:
        parts.append(f"{len(missing)} missing (e.g. {missing[:limit]})")
    if extra:
        parts.append(f"{len(extra)} extra (e.g. {extra[:limit]})")
    if mismatched:
        parts.append(
            "content differs for "
            + "; ".join(
                f"{path} ({expected[path]} in the ref, {actual[path]} on disk)"
                for path in mismatched[:limit]
            )
            + (f" and {len(mismatched) - limit} more" if len(mismatched) > limit else "")
        )
    raise Refused("the candidate tree does not equal the ref by CONTENT: " + "; ".join(parts))


def _candidate_files(destination: Path, generated: tuple[str, ...]) -> list[str]:
    """Every file under the tree, excluding the generated names ONE BY ONE."""
    generated_set = set(generated)
    return sorted(
        path.relative_to(destination).as_posix()
        for path in destination.rglob("*")
        if path.is_file()
        and path.relative_to(destination).parts[0] not in generated_set
    )


def _generated_names(ref_paths: dict[str, str]) -> tuple[str, ...]:
    """The generated names this script may exclude, refusing any that the ref TRACKS.

    An exclusion is only safe when the name cannot be a tracked path: excluding a name the ref
    carries would hide a real tracked-file edit behind "this script generated it", which is the
    blanket ignore this rule exists to avoid.
    """
    tracked_generated = sorted(
        name
        for name in GENERATED_IN_CANDIDATE
        if any(path == name or path.startswith(f"{name}/") for path in ref_paths)
    )
    if tracked_generated:
        tracked_paths = sorted(
            path
            for path in ref_paths
            if any(
                path == name or path.startswith(f"{name}/")
                for name in tracked_generated
            )
        )
        raise Refused(
            f"the ref tracks {tracked_generated} ({tracked_paths[:5]}), which this script also "
            "generates under its candidate; excluding those paths would hide a real "
            "tracked-file edit, so the invocation refuses"
        )
    return GENERATED_IN_CANDIDATE


def tree_file_paths(destination: Path, expected: dict[str, str]) -> list[str]:
    """The tree's own files, with the generated names excluded ONE BY ONE and named in print."""
    generated = _generated_names(expected)
    paths = _candidate_files(destination, generated)
    print(f"   generated paths excluded by NAME: {', '.join(generated)}")
    return paths


def prove_tree_by_content(
    destination: Path, ref: str, relative_paths: list[str], expected: dict[str, str]
) -> dict[str, str]:
    """Prove names AND bytes, and return the map that was proved."""
    actual_names = sorted(relative_paths)
    expected_names = sorted(expected)
    if actual_names != expected_names:
        missing = sorted(set(expected_names) - set(actual_names))[:5]
        extra = sorted(set(actual_names) - set(expected_names))[:5]
        raise Refused(
            f"the candidate tree does not equal {ref}'s tracked set: "
            f"{len(expected_names)} tracked path(s) expected, {len(actual_names)} present"
            + (f"; missing e.g. {missing}" if missing else "")
            + (f"; extra e.g. {extra}" if extra else "")
        )
    for forbidden in FORBIDDEN_IN_CANDIDATE:
        if (destination / forbidden).exists():
            raise Refused(
                f"the candidate tree carries {forbidden}, which is live machine-local state and "
                "never a tracked byte of a ref"
            )
    started = time.perf_counter()
    actual = hash_object_oids(destination, actual_names)
    elapsed = time.perf_counter() - started
    compare_blob_maps(expected, actual)
    print(
        f"   content proof: {len(actual_names)} file(s) hashed in {elapsed:.2f}s and EQUAL to "
        f"{ref}'s blob OIDs"
    )
    return actual


def _write_manifest(
    destination: Path, ref: str, commit: str, blobs: dict[str, str]
) -> Path:
    """Record the proved content under the out directory, so a re-run need not re-extract."""
    manifest = destination / MANIFEST_NAME
    payload = {
        "ref": ref,
        "ref_commit": commit,
        "file_count": len(blobs),
        "blobs_sha256": hashlib.sha256(
            json.dumps(blobs, sort_keys=True, separators=(",", ":")).encode("utf-8")
        ).hexdigest(),
        "blobs": blobs,
    }
    manifest.write_text(
        json.dumps(payload, indent=1, sort_keys=True) + "\n", encoding="utf-8", newline="\n"
    )
    print(
        f"   manifest: {manifest} ({len(blobs)} path(s), content digest "
        f"{payload['blobs_sha256'][:16]}...)"
    )
    return manifest


def _read_manifest(destination: Path) -> dict:
    """The manifest of a tree this script already extracted, or a refusal that says why."""
    manifest = destination / MANIFEST_NAME
    if not manifest.is_file():
        raise Refused(
            f"{destination} already exists and carries no {MANIFEST_NAME}, so it is not a tree "
            "this script extracted and nothing here can prove its bytes are the ref's (a tree "
            "from another ref, or one edited in place, looks the same from the outside). Pass "
            "--out <fresh-directory> for a tree this script extracts and proves itself."
        )
    try:
        payload = json.loads(manifest.read_text(encoding="utf-8"))
    except ValueError as error:
        raise Refused(f"the manifest at {manifest} is not JSON: {error}") from error
    if not isinstance(payload, dict) or not isinstance(payload.get("blobs"), dict):
        raise Refused(f"the manifest at {manifest} carries no path -> blob map")
    return payload


def extract_candidate(ref: str, destination: Path) -> dict[str, str]:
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
    expected = ref_blob_oids(ref)
    tree_file_paths(destination, expected)
    blobs = prove_tree_by_content(destination, ref, members, expected)
    _write_manifest(destination, ref, ref_commit(ref), blobs)
    return blobs


def verify_candidate(destination: Path, ref: str) -> dict[str, str]:
    """Re-prove an EXISTING tree against the same ref, without re-extracting anything."""
    print(
        f"\n== candidate tree already present at {destination}: re-proving its CONTENT against "
        f"{ref} instead of extracting again"
    )
    manifest = _read_manifest(destination)
    commit = ref_commit(ref)
    recorded = manifest.get("ref_commit")
    if recorded != commit:
        raise Refused(
            f"the tree at {destination} was extracted from {recorded} and this invocation asks "
            f"for {ref} = {commit}. A tree is proved against the ref it came from, so this "
            "refuses rather than measuring bytes the ref no longer describes; pass "
            f"--ref {recorded} to re-prove it against its own ref, or --out <fresh-directory>."
        )
    expected = ref_blob_oids(ref)
    paths = tree_file_paths(destination, expected)
    blobs = prove_tree_by_content(destination, ref, paths, expected)
    compare_blob_maps(manifest["blobs"], blobs)
    if manifest.get("file_count") != len(blobs):
        raise Refused(
            f"the manifest at {destination} records {manifest.get('file_count')} file(s) and "
            f"the tree holds {len(blobs)}"
        )
    return blobs


def admit(
    candidate_root: Path, temp_dir: Path, *, isolated: bool, log_name: str, logs_dir: Path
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
        logs_dir / f"candidate-isolation-{log_name}.log",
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
    title: str,
    paths: tuple[str, ...],
    candidate_root: Path,
    env: dict[str, str],
    log_path: Path,
) -> int:
    for relative in paths:
        target = candidate_root / relative.split("::")[0]
        if not target.is_file():
            raise Refused(
                f"the candidate tree has no {relative.split('::')[0]}; the ref does not carry "
                "the surface this stage measures"
            )
    code, output = _run(title, _pytest_argv(paths), candidate_root, env, log_path)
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
            "re-proved against its own ref by content, never replaced or deleted"
        ),
    )
    parser.add_argument(
        "--logs",
        default=None,
        help=(
            "where this run's stage logs are written (default <out>/logs); must resolve inside "
            "this repository, and it is proved so before any child starts"
        ),
    )
    parser.add_argument(
        "--negative-proof",
        action="store_true",
        help=(
            "point the SAME admission check at the ambient interpreter with no candidate on "
            "PYTHONPATH; the check MUST reject it as a resolved path outside the candidate "
            "(exit 3) or it proves nothing"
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
        logs_dir = (
            Path(arguments.logs).expanduser().resolve()
            if arguments.logs
            else destination / "logs"
        )
        if not resolved_inside(logs_dir, ROOT):
            raise Refused(
                f"the log directory {logs_dir} is outside the repository at {ROOT}; every "
                "destination this run writes is an explicit path inside the checkout that runs it"
            )
        print("candidate isolation check")
        print(f"  repository: {ROOT}")
        print(f"  candidate:  {destination}")
        print(f"  logs:       {logs_dir}")
        print(f"  ref:        {arguments.ref}")

        if arguments.negative_proof:
            # The control runs the SAME check over an EXISTING extracted candidate: same tree,
            # same predicate, and the only difference is the candidate's absence from the
            # child's PYTHONPATH. That is what makes the rejection evidence about the check
            # rather than about a tree nobody ever isolated. It requires the SPECIFIC
            # rejection: any other failure is not the escape the control exists to show.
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
                    logs_dir=logs_dir,
                )
            except ResolvedPathOutsideCandidate as rejection:
                print(f"\nREJECTED as required (exit {EXIT_ESCAPE}):\n  {rejection}")
                return EXIT_ESCAPE
            except CandidateIsolationError as other:
                print(
                    f"\nNOT THE INTENDED REJECTION (exit {EXIT_INCOMPLETE}): the control needs a "
                    "resolved path OUTSIDE the candidate, and the check failed for a different "
                    f"reason:\n  {other}"
                )
                return exit_code_for(other)
            print(
                "\nFAILED: the admission check accepted this checkout with no candidate on "
                "PYTHONPATH, so it cannot tell the candidate from the editable install"
            )
            return EXIT_STAGE_FAILED

        if destination.exists():
            verify_candidate(destination, arguments.ref)
            if not arguments.check_only and (destination / PROOF_RELATIVE).is_file():
                raise Refused(
                    f"the candidate at {destination} already carries a completed proof capture "
                    f"at {destination / PROOF_RELATIVE}; its producer creates that artifact "
                    "exclusively and this script never deletes evidence, so a full run refuses "
                    "rather than measure a capture it did not write. Pass --out "
                    "<fresh-directory>, or --check-only to re-prove this tree and stop."
                )
        else:
            extract_candidate(arguments.ref, destination)
        confirmed = admit(
            destination,
            destination / "tmp",
            isolated=True,
            log_name="admission-candidate",
            logs_dir=logs_dir,
        )
        if arguments.check_only:
            print(f"\nadmission established for {len(confirmed)} resolved path(s); no stage run")
            return EXIT_OK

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
            codes[log_name] = _stage(
                f"candidate stage: {title}",
                paths,
                destination,
                env,
                logs_dir / f"candidate-isolation-{log_name}.log",
            )

        proof_capture = destination / PROOF_RELATIVE
        proof_capture.parent.mkdir(parents=True, exist_ok=True)
        feature_env = dict(env)
        feature_env["RTB_U4B_REOPEN_PROOF"] = str(proof_capture)
        codes["feature-proof-gate"] = _stage(
            "candidate stage: the after-reopen feature proof gate (writes its own capture)",
            FEATURE_PROOF_GATE,
            destination,
            feature_env,
            logs_dir / "candidate-isolation-feature-proof-gate.log",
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
            return EXIT_STAGE_FAILED
        print("\nOK: admission established and every stage exited 0")
        return EXIT_OK
    except ResolvedPathOutsideCandidate as rejection:
        print(f"\nISOLATION NOT ESTABLISHED (exit {EXIT_ESCAPE}):\n  {rejection}")
        return exit_code_for(rejection)
    except CandidateIsolationError as incomplete:
        print(
            f"\nTHE CHECK COULD NOT BE COMPLETED (exit {EXIT_INCOMPLETE}):\n  {incomplete}\n"
            "  This is not an escape observation: nothing here says a path was outside the "
            "candidate, so it is never accepted as the negative proof's rejection."
        )
        return exit_code_for(incomplete)
    except Refused as refusal:
        print(f"refused: {refusal}", file=sys.stderr)
        return exit_code_for(refusal)


if __name__ == "__main__":
    raise SystemExit(main())
