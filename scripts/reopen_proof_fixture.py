"""reopen_proof_fixture.py — extract the COMMITTED core of the U4B after-reopen proof.

WHAT THIS IS
------------
A deterministic, stdlib-only extractor (it imports nothing from `rtb`). It reads ONE
full after-reopen capture and writes the CORE fixture the three frontend test surfaces
fall back to when `RTB_U4B_REOPEN_PROOF` is unset:

    ./.venv/Scripts/python.exe scripts/reopen_proof_fixture.py \
        --from <.rtb-oos-visual-check/.../u4b-reopen-proof.json> \
        --to   backend/tests/fixtures/reopen_proof/u4b-reopen-proof-core.json

The full capture is the artifact `backend/tests/test_api_candidate_role_snapshots.py::
test_the_dossier_and_the_narrative_answer_from_the_same_retained_extensions` publishes
when `RTB_U4B_REOPEN_PROOF` names a path — the exact command is printed by this script and
recorded in `backend/tests/fixtures/reopen_proof/README.md`. Nothing here INVENTS an
observation: every byte written is a byte the real drive produced.

THE KEY SET IS DERIVED, NEVER HAND-COPIED
-----------------------------------------
Three consumers read the artifact, at two different levels, and one file's reads are not
another's: `frontend/report/backtest/page.test.js` and
`frontend/report/final-results/page.test.mjs` read `capturedProof().capture.<key>`, while
`frontend/src/components/RoleSnapshot.test.tsx` reads both `proof.<key>` and
`proof.capture.<key>`, and the two levels carry DIFFERENT observations of the same run
(the top-level projection and the capture's own copy disagree on candidate, run identity
and metric selection). So the core keeps both levels and every key either level reads.

The list is derived by parsing the three files, not by trusting a list kept beside them:

* a **loader** is a function whose body parses JSON read from disk
  (`JSON.parse(readFileSync(`), which is how each of the three files obtains the artifact;
* an **artifact root** is a name bound to a bare loader call, and a **capture view** is a
  name bound to `<loader>().capture` or to `<root>.capture`;
* a **reference** is `<binding>.<key>` for one of those bindings.

Every consumer must yield at least one binding; a consumer that stops being recognised is
a REFUSAL, never a silent narrowing of the fixture's coverage.

WHY ANYTHING IS DROPPED, AND WHY THAT IS SHOUTED ABOUT
-----------------------------------------------------
Two rules drop something, and both print what they dropped:

1. **Three referenced sections**, because they alone are most of the capture:
   `lifecycle_cases`, `pages` and `narrative_blocks`. They are excluded from the COMMITTED
   fixture only — the labels that read them still exist, and they SKIP (with the runner in
   the reason) when the loaded artifact does not carry the section. This script prints every
   excluded section, its byte size, and the labels that will therefore skip, derived from the
   consumer sources.
2. **Absolute-path values** (a Windows drive root, a UNC root or a POSIX root), because they
   name the machine and the run directory that produced the capture and exist nowhere else.
   They are dropped from the COMMITTED fixture only; the complete capture keeps them, which
   is why the frontend labels that render one are covered by `scripts/reopen_proof_run.py`.
   A referenced key holding an absolute path is a REFUSAL, never a drop.

Any OTHER referenced key that would be dropped is a refusal.

WHAT THIS IS NOT
----------------
It is not a new capture, not an authentication step and not a re-measurement. It is a
projection of one real after-reopen capture; a hand-built projection is what this must
never become (the three consumers exist precisely to pin their renderers to the real
seam). It writes nothing outside `--to`, opens no database, starts no process, and reads
no file other than its `--from` argument and the three consumer sources.

DETERMINISM
-----------
`sort_keys=True`, one-space indent, `ensure_ascii=True`, LF line endings and one trailing
newline. Re-running on the same `--from` reproduces one byte-stable file, and the script
prints the SHA-256 and byte count it wrote.

RUN (cwd = repository root)
    ./.venv/Scripts/python.exe scripts/reopen_proof_fixture.py --from <full.json> --to <core.json>

The `<full.json>` this reads is produced by the committed runner, which owns the whole
capture-and-run flow: `./.venv/Scripts/python.exe scripts/reopen_proof_run.py
--backend-only` writes a complete capture and prints its path. Read the provenance note at
`backend/tests/fixtures/reopen_proof/README.md` before regenerating the committed core.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

# The three frontend surfaces that consume the artifact. Named here because a consumer
# that is not scanned is the one failure this extractor could hide, so the list is short,
# explicit and validated (each entry must exist AND must yield a binding).
CONSUMERS: tuple[str, ...] = (
    "frontend/report/backtest/page.test.js",
    "frontend/report/final-results/page.test.mjs",
    "frontend/src/components/RoleSnapshot.test.tsx",
)

# The committed side of the contract, quoted by the refusal messages so a reader gets the
# fixture path and the restoring command from the failure itself.
CORE_FIXTURE = "backend/tests/fixtures/reopen_proof/u4b-reopen-proof-core.json"

# ONE command restores full coverage, and every skip, refusal and note in this repository
# quotes it: the committed runner that produces a COMPLETE capture and runs the four
# surfaces against it with no skips. `--backend-only` stops after the capture, which is
# what `--from` needs; the flag matters because this script only ever READS an artifact.
RUN_COMMAND = "./.venv/Scripts/python.exe scripts/reopen_proof_run.py"
PRODUCE_COMMAND = f"{RUN_COMMAND} --backend-only"
# The only three sections a committed core may drop. Each one is multi-megabyte; together
# they are most of the capture. Anything referenced that is neither kept nor listed here
# is a refusal (see `_check_dropped`).
HEAVY_SECTIONS: tuple[str, ...] = ("lifecycle_cases", "narrative_blocks", "pages")

# A value that names THIS machine: a Windows drive root (`C:\` or `C:/`), a UNC root
# (`\\server`) or a POSIX root. The capture records where it wrote its evidence, and those
# locations exist only on the machine that produced it, so they are dropped from the
# COMMITTED fixture — dropping an unreferenced field is a projection, while editing the
# bytes by hand would be a fabricated observation. A value the consumers READ is never
# dropped: `_without_absolute_paths` refuses instead, so a locator that becomes load-bearing
# is reported rather than silently removed.
_ABSOLUTE_PATH = re.compile(r"^(?:[A-Za-z]:[\\/]|\\\\|/)")

# A reference must look like CODE: a binding name preceded by anything that can precede a
# property access, and never by the inside of a word, a placeholder (`-proof.x`) or a
# quote. Prose is still readable as a reference when it is shaped exactly like code, which
# is why every refusal below names the file and line it derived the key from.
_FORBIDDEN_BEFORE = r"[-\w<>/\"'`\\]"


def _reference(name: str) -> re.Pattern[str]:
    """`<name>.<key>` as it appears in code, one pattern per binding."""
    return re.compile(rf"(?<!{_FORBIDDEN_BEFORE}){re.escape(name)}\.([A-Za-z_][\w]*)")


# The one call shape that means "this value is the artifact, parsed from disk".
_JSON_ARTIFACT = re.compile(r"JSON\.parse\s*\(\s*readFileSync\s*\(")
_FUNCTION = re.compile(
    r"^[ \t]*(?:async[ \t]+)?function[ \t]+([A-Za-z_$][\w$]*)[ \t]*\([^)]*\)",
    re.MULTILINE,
)
_BINDING = re.compile(r"^[ \t]*(?:const|let|var)[ \t]+([A-Za-z_$][\w$]*)[ \t]*=[ \t]*(.+?);[ \t]*$")
_TEST_LABEL = re.compile(r"^[ \t]*(?:it|test)(?:\.[A-Za-z]+)?\(\s*([\"'])(.+?)\1")

INDENT = 1


class Refused(Exception):
    """A structural refusal: the fixture would be wrong, so nothing is written."""


class Location:
    """One reference: which file, which line, and the label that encloses it."""

    __slots__ = ("path", "line", "label")

    def __init__(self, path: str, line: int, label: str) -> None:
        self.path = path
        self.line = line
        self.label = label

    def __str__(self) -> str:
        return f'{self.path}:{self.line}  "{self.label}"'


class References:
    """What the three consumers read, and through which binding."""

    def __init__(self) -> None:
        self.top_level: dict[str, list[Location]] = {}
        self.capture: dict[str, list[Location]] = {}
        self.bindings: dict[str, list[str]] = {}
        self.loaders: dict[str, list[str]] = {}
        self.capture_leaf_paths: dict[tuple[str, ...], list[Location]] = {}
        self.top_level_leaf_paths: dict[tuple[str, ...], list[Location]] = {}

    def add(self, level: dict[str, list[Location]], key: str, location: Location) -> None:
        level.setdefault(key, []).append(location)


def _unique(names: list[str]) -> list[str]:
    """The names in first-seen order; one binding re-declared per label is one binding."""
    seen: list[str] = []
    for name in names:
        if name not in seen:
            seen.append(name)
    return seen


def _bodies(text: str) -> dict[str, str]:
    """Every top-level function in `text`, mapped to its body, by brace counting.

    Brace counting rather than a regex terminator: the loaders end at `}` in one file and
    at a `}` followed by `as Proof;` in another, and a terminator tuned to one of them
    would silently lose the other's body — which is exactly the failure that makes a
    derived key list worse than a hand-kept one.
    """
    bodies: dict[str, str] = {}
    for match in _FUNCTION.finditer(text):
        start = text.find("{", match.end() - 1)
        if start == -1:
            continue
        depth = 0
        for index in range(start, len(text)):
            if text[index] == "{":
                depth += 1
            elif text[index] == "}":
                depth -= 1
                if depth == 0:
                    bodies[match.group(1)] = text[start : index + 1]
                    break
    return bodies


def _enclosing_label(lines: list[str], index: int) -> str:
    """The nearest `it(...)`/`test(...)` label at or above `index`.

    Reporting a skipped section against the label that reads it is what makes the
    exclusion auditable: "8 MB was dropped" is a number, "these seven labels skip" is a
    consequence someone can check.
    """
    for line in reversed(lines[: index + 1]):
        match = _TEST_LABEL.match(line)
        if match:
            return match.group(2)
    return "<outside any label>"


def _path_parts(expression: str) -> tuple[str, ...] | None:
    """Return a property path, accepting a loader call as its root."""
    match = re.fullmatch(
        r"[A-Za-z_$][\w$]*(?:\s*\(\s*\))?((?:\.[A-Za-z_][\w]*)+)",
        expression.strip(),
    )
    if not match:
        return None
    return tuple(part for part in match.group(1).split(".") if part)


def derive_references_from_text(relative: str, text: str) -> References:
    """Derive one consumer's paths while retaining loader provenance and scope.

    A consumer may contain an unrelated JSON loader and reuse names such as ``payload``.
    The old line-wide scan merged those references.  This small lexical walk follows only
    loader-derived bindings, including aliases, and chooses the loader that actually reads
    ``capture``.  BOTH the sibling keys and the nested leaf paths are filtered by that same
    loader provenance: a leaf a binding with no proof-loader origin produced is not a proof
    requirement, while a proof loader's own nested leaf stays one.  It is intentionally
    conservative: an unrecognised proof binding refuses instead of shrinking the fixture.
    """
    references = References()
    lines = text.splitlines()
    loaders = sorted(name for name, body in _bodies(text).items() if _JSON_ARTIFACT.search(body))
    if not loaders:
        raise Refused(
            f"no loader was recognised in {relative}: a loader is a function whose body parses "
            "JSON read from disk. Refusing rather than silently narrowing the fixture."
        )
    references.loaders[relative] = loaders
    loader_calls = "|".join(re.escape(name) for name in loaders)
    direct = re.compile(
        rf"(?<![\w$])(?:{loader_calls})\s*\(\s*\)((?:\.[A-Za-z_][\w]*)+)"
    )
    property_ref = re.compile(
        r"(?<![\w$])([A-Za-z_$][\w$]*)(((?:\.[A-Za-z_][\w]*)+))"
    )
    bindings: dict[tuple[int, str], tuple[str, str, tuple[str, ...]]] = {}
    raw: list[tuple[str, str, tuple[str, ...], Location]] = []
    # Nested-leaf candidates carry the loader that produced them, exactly as `raw` does,
    # because a leaf is only a PROOF leaf when a proof loader derived it. Collected here and
    # filtered below, since which loaders read `capture` is known only after the walk.
    leaf_paths: list[tuple[str, bool, tuple[str, ...], Location]] = []
    all_bindings: list[str] = []
    depth = 0

    def resolve(name: str) -> tuple[str, str, tuple[str, ...]] | None:
        for candidate in range(depth, -1, -1):
            value = bindings.get((candidate, name))
            if value is not None:
                return value
        return None

    def record(
        origin: tuple[str, str, tuple[str, ...]],
        path: tuple[str, ...],
        location: Location,
    ) -> None:
        loader, level, prefix = origin
        full = prefix + path
        if level == "root" and full and full[0] == "capture":
            raw.append((loader, "capture", full[1:], location))
        else:
            raw.append((loader, level, full, location))

    for number, line in enumerate(lines):
        location = Location(relative, number + 1, _enclosing_label(lines, number))
        for match in direct.finditer(line):
            record((match.group(0).split("(")[0].strip(), "root", ()),
                   tuple(part for part in match.group(1).split(".") if part), location)

        binding = _BINDING.match(line)
        if binding:
            name, expression = binding.group(1), binding.group(2).strip()
            loader_match = re.fullmatch(rf"(?:{loader_calls})\s*\(\s*\)", expression)
            loader_view = re.fullmatch(
                rf"({loader_calls})\s*\(\s*\)((?:\.[A-Za-z_][\w]*)+)", expression
            )
            origin: tuple[str, str, tuple[str, ...]] | None = None
            if loader_match:
                loader = loader_match.group(0).split("(")[0].strip()
                origin = (loader, "root", ())
                all_bindings.append(f"{name} (root)")
            elif loader_view:
                origin = (
                    loader_view.group(1),
                    "root",
                    tuple(part for part in loader_view.group(2).split(".") if part),
                )
                all_bindings.append(f"{name} (capture view)")
            else:
                parts = _path_parts(expression)
                if parts:
                    base = expression.split(".", 1)[0].strip()
                    inherited = resolve(base)
                    if inherited is not None:
                        origin = (inherited[0], inherited[1], inherited[2] + parts)
                        full_path = origin[2]
                        if full_path:
                            leaf_paths.append(
                                (
                                    origin[0],
                                    full_path[0] == "capture",
                                    full_path[1:] if full_path[0] == "capture" else full_path,
                                    location,
                                )
                            )
                        all_bindings.append(
                            f"{name} ({'capture view' if origin[1] == 'capture' else 'alias'})"
                        )
            # A declaration that is not loader-derived still shadows an outer binding;
            # retaining the outer provenance would count unrelated DTO fields as proof.
            bindings[(depth, name)] = origin or ("", "unrelated", ())

        for match in property_ref.finditer(line):
            name, dotted = match.group(1), match.group(2)
            origin = resolve(name)
            if origin is not None:
                record(origin, tuple(part for part in dotted.split(".") if part), location)
        depth += line.count("{") - line.count("}")
        depth = max(depth, 0)

    proof_loaders = {loader for loader, level, path, _ in raw if level == "capture" and path}
    if not proof_loaders:
        raise Refused(
            f"{relative} yielded no loader-provenance path rooted at `capture`; refusing rather "
            "than writing a fixture from an unrelated JSON DTO."
        )
    for loader, level, path, location in raw:
        if loader not in proof_loaders or not path:
            continue
        target = references.capture if level == "capture" else references.top_level
        # The completeness contract is the first property below the proof root (or the
        # capture view). Nested leaves are validated by the consumer itself; treating every
        # chained property as a capture sibling would invent keys such as capture.roles.
        references.add(target, path[0], location)
    for loader, captured, key_path, location in leaf_paths:
        # The SAME provenance rule the sibling maps above already apply: a nested leaf an
        # unrelated binding or a loader that never reads the proof produced is not a proof
        # requirement, and demanding it refuses a genuine complete capture. A leaf a proof
        # loader DID derive stays a requirement, by its exact nested path.
        if loader not in proof_loaders:
            continue
        leaf_target = (
            references.capture_leaf_paths if captured else references.top_level_leaf_paths
        )
        leaf_target.setdefault(key_path, []).append(location)
    if not references.capture:
        raise Refused(f"{relative} yielded no proof capture references")
    references.bindings[relative] = _unique(all_bindings)
    return references


def derive_references() -> References:
    """Read the three consumers and collect only their proof-loader paths."""
    references = References()
    for relative in CONSUMERS:
        path = ROOT / relative
        if not path.is_file():
            raise Refused(
                f"the consumer {relative} is missing, so the key set it reads cannot be "
                "derived; restore the file or remove it from CONSUMERS deliberately."
            )
        one = derive_references_from_text(relative, path.read_text(encoding="utf-8"))
        for key, locations in one.top_level.items():
            references.top_level.setdefault(key, []).extend(locations)
        for key, locations in one.capture.items():
            references.capture.setdefault(key, []).extend(locations)
        for key, locations in one.capture_leaf_paths.items():
            references.capture_leaf_paths.setdefault(key, []).extend(locations)
        for key, locations in one.top_level_leaf_paths.items():
            references.top_level_leaf_paths.setdefault(key, []).extend(locations)
        references.bindings.update(one.bindings)
        references.loaders.update(one.loaders)
    return references


def _size(value: object) -> int:
    """The bytes this value occupies in the artifact, compacted — a measurement, not a guess."""
    return len(json.dumps(value, separators=(",", ":"), sort_keys=True))


def _cites(level: dict[str, list[Location]], label: str, keys: list[str]) -> str:
    """The file:line of every reference to `keys`, so a refusal is diagnosable in place.

    A refusal that names only the KEY sends a reader looking for a consumer that reads a
    key it does not read; naming the file:line shows a prose-shaped reference in seconds.
    """
    cites: list[str] = []
    for key in keys:
        for location in level.get(key, ()):
            cites.append(f"\n      {label}.{key} <- {location}")
    return "".join(cites)


def _check_dropped(references: References, kept_capture: set[str]) -> list[str]:
    """Refuse any referenced key this extraction would drop without a declared reason."""
    dropped = sorted(set(references.capture) - kept_capture)
    unexpected = sorted(set(dropped) - set(HEAVY_SECTIONS))
    if unexpected:
        raise Refused(
            "referenced keys would be dropped without a declared reason: "
            + ", ".join(f"capture.{key}" for key in unexpected)
            + ". Add the section to HEAVY_SECTIONS with its reason, or keep it in the core."
            + _cites(references.capture, "capture", unexpected)
        )
    return dropped


def _without_absolute_paths(node, referenced: set[str], path: str = "") -> tuple:
    """Drop absolute-path VALUES, keeping every one whose own key a consumer reads.

    The walk is over the CORE (already pruned to the referenced keys), so anything it can
    reach is nested inside a subtree the consumers read; the guard is on the leaf KEY,
    which is the level the derivation works at. A referenced key holding an absolute path is
    a REFUSAL, not a drop: then the machine-local value is load-bearing and the right answer
    is to report it, exactly as the core's `evidence_locator` values were reported before
    this rule existed. A bare list element has no key to check, so there the drop is
    unconditional and reported as a list element.

    Returns `(rebuilt node, ["<json path>  (key `k`)", ...])`.
    """
    if isinstance(node, dict):
        rebuilt: dict = {}
        drops: list[str] = []
        for key, value in node.items():
            location = f"{path}.{key}" if path else key
            if isinstance(value, str) and _ABSOLUTE_PATH.match(value):
                if key in referenced:
                    raise Refused(
                        f"{location} is an absolute path and `{key}` is a key the consumers "
                        "read; refusing to strip a referenced value. Keep it and report the "
                        "machine-local path instead of dropping it."
                    )
                drops.append(f"{location}  (key `{key}`)")
                continue
            child, child_drops = _without_absolute_paths(value, referenced, location)
            rebuilt[key] = child
            drops += child_drops
        return rebuilt, drops
    if isinstance(node, list):
        rebuilt_list: list = []
        drops = []
        for index, value in enumerate(node):
            location = f"{path}[{index}]"
            if isinstance(value, str) and _ABSOLUTE_PATH.match(value):
                # A bare list element has no key to check against the references, so the
                # rule is unconditional here: an absolute path is dropped and reported.
                drops.append(f"{location}  (list element)")
                continue
            child, child_drops = _without_absolute_paths(value, referenced, location)
            rebuilt_list.append(child)
            drops += child_drops
        return rebuilt_list, drops
    return node, []


def extract(source: dict) -> tuple[dict, References, list[str], list[str]]:
    """Build the core from `source`, validating every derived reference against it."""
    references = derive_references()
    if not isinstance(source.get("capture"), dict):
        raise Refused(
            "the source artifact carries no `capture` object, so it is not an after-reopen "
            "capture; refusing to project a core from it."
        )

    kept_capture = set(references.capture) - set(HEAVY_SECTIONS)
    dropped = _check_dropped(references, kept_capture)

    for key in sorted(references.top_level):
        if key not in source:
            raise Refused(
                f"the consumers read `{key}` at the artifact root and the source has no such "
                "key; the source is not the full capture this fixture is a subset of."
                + _cites(references.top_level, "root", [key])
            )
    missing_capture = sorted(set(references.capture) - set(source["capture"]))
    if missing_capture:
        raise Refused(
            "the source capture is missing referenced section(s): "
            + ", ".join(f"capture.{key}" for key in missing_capture)
            + ". This is a PARTIAL artifact; extract only from a full capture produced by: "
            + PRODUCE_COMMAND
            + _cites(references.capture, "capture", missing_capture)
        )

    for path in sorted(references.capture_leaf_paths):
        node: object = source["capture"]
        for key in path:
            if not isinstance(node, dict) or key not in node:
                locations = "".join(
                    f"\n      capture.{'.'.join(path)} <- {location}"
                    for location in references.capture_leaf_paths[path]
                )
                raise Refused(
                    "the source capture is missing referenced proof leaf `capture."
                    + ".".join(path)
                    + "`. This is a PARTIAL artifact; extract only from a full capture "
                    + "produced by: " + PRODUCE_COMMAND + locations
                )
            node = node[key]

    for path in sorted(references.top_level_leaf_paths):
        node: object = source
        for key in path:
            if not isinstance(node, dict) or key not in node:
                locations = "".join(
                    f"\n      root.{'.'.join(path)} <- {location}"
                    for location in references.top_level_leaf_paths[path]
                )
                raise Refused(
                    "the source artifact is missing referenced proof leaf `root."
                    + ".".join(path)
                    + "`. This is a PARTIAL artifact; extract only from a full capture "
                    + "produced by: " + PRODUCE_COMMAND + locations
                )
            node = node[key]

    core: dict = {key: source[key] for key in sorted(references.top_level)}
    if references.capture:
        core["capture"] = {
            key: source["capture"][key] for key in sorted(kept_capture)
        }
    referenced = set(references.top_level) | set(references.capture)
    core, absolute_paths = _without_absolute_paths(core, referenced)
    return core, references, dropped, absolute_paths


def _report(references: References, source: dict, dropped: list[str], written: dict,
            destination: Path, raw: bytes, absolute_paths: list[str]) -> None:
    print("references derived from the consumers (never a hand-kept list):")
    for relative in CONSUMERS:
        print(f"  {relative}")
        print(f"    loaders:  {', '.join(references.loaders.get(relative, []))}")
        print(f"    bindings: {', '.join(references.bindings.get(relative, []))}")
    for level, keys in (("top level", references.top_level), ("capture  ", references.capture)):
        print(f"  read at {level} ({len(keys)}): {', '.join(sorted(keys))}")

    print("")
    print(f"excluded sections ({len(dropped)} of the referenced ones):")
    if not dropped:
        print("  none")
    for key in dropped:
        print(
            f"  capture.{key}  {_size(source['capture'][key]):,} B  "
            f"-> {len(references.capture[key])} reference(s), these labels SKIP without a "
            "full artifact:"
        )
        for location in references.capture[key]:
            print(f"      {location}")

    skipping = sorted(
        {f'{location.path}::{location.label}'
         for key in dropped for location in references.capture[key]}
    )
    print("")
    print(f"labels that SKIP without a full artifact ({len(skipping)}):")
    for label in skipping:
        print(f"  {label}")

    print("")
    print(f"absolute-path values dropped ({len(absolute_paths)}):")
    if not absolute_paths:
        print("  none")
    for location in absolute_paths:
        print(f"  {location}")
    if absolute_paths:
        print(
            "  rule: a string that names THIS machine (a drive root, a UNC root or a POSIX "
            "root) is dropped from the committed core, because the location exists only on "
            "the machine that produced the capture. No consumer reads any of them "
            "(`derive_references` is the authority: a referenced absolute value is refused, "
            "never dropped). Run the complete capture for the labels that render one: "
            + RUN_COMMAND
        )

    print("")
    try:
        shown = destination.relative_to(ROOT).as_posix()
    except ValueError:
        shown = str(destination)
    print(f"written: {shown}")
    print(f"  keys: {', '.join(sorted(written))}")
    capture_keys = ", ".join(sorted(written["capture"])) if "capture" in written else "(none)"
    print(f"  capture keys: {capture_keys}")
    print(f"  bytes: {len(raw):,}  sha256: {hashlib.sha256(raw).hexdigest()}")
    print(f"  restore full coverage with: {RUN_COMMAND}")


def _serialise(core: dict) -> bytes:
    """The one supported serialisation: byte-stable, LF, one trailing newline."""
    text = json.dumps(core, sort_keys=True, indent=INDENT, ensure_ascii=True)
    return (text + "\n").encode("utf-8")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=(
            "Extract the committed core of the U4B after-reopen proof from a full capture. "
            "The key set is derived from the three frontend consumers; exactly three "
            "multi-megabyte sections are dropped, and every absolute-path value is dropped, "
            "both reported."
        )
    )
    parser.add_argument("--from", dest="source", required=True,
                        help="the FULL after-reopen proof to project the core from")
    parser.add_argument("--to", dest="destination", required=True,
                        help=f"where to write the core (the committed path is {CORE_FIXTURE})")
    arguments = parser.parse_args(argv)

    source_path = Path(arguments.source)
    if not source_path.is_file():
        print(f"refused: --from {source_path} is not a file", file=sys.stderr)
        return 2
    try:
        source = json.loads(source_path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        print(f"refused: --from {source_path} is not readable JSON: {error}", file=sys.stderr)
        return 2
    if not isinstance(source, dict):
        print(f"refused: --from {source_path} is not a JSON object", file=sys.stderr)
        return 2

    try:
        core, references, dropped, absolute_paths = extract(source)
    except Refused as refusal:
        print(f"refused: {refusal}", file=sys.stderr)
        return 2

    raw = _serialise(core)
    destination = Path(arguments.destination).resolve()
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_bytes(raw)

    _report(references, source, dropped, core, destination, raw, absolute_paths)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
