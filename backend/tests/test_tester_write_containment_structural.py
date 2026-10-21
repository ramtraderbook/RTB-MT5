"""Structural gate: every function that writes into a path derived from
an `ApprovedTarget` must pass that destination through
`rtb.tester.guard.assert_write_destination_approved` first.

Change `audit-queue-hardening`, closing the highest-value follow-up left
by change `tester-write-containment`.

WHY STRUCTURAL RATHER THAN ANOTHER LIST. That change enumerated the
write sites by hand and got the enumeration WRONG TWICE in a single
change: the first pass found two sites and shipped a comment claiming a
third was already covered when it was not, and review then found a
fourth (the production orchestrator staging path). Three of the four
ended up with no junction test of their own. A hand-maintained list is
exactly the artefact that failed; this test derives the obligation from
the source instead, so a NEW write added tomorrow fails here rather than
waiting for the next audit round.

WHAT IT CANNOT DO. This is a source scan, not a proof. It shows the
guard is CALLED in the same function as the write; it cannot show the
call precedes the write on every path, nor that the argument is the
right destination. Those remain the behavioural tests' job — see
`test_tester_backtest.py::TestWriteContainmentPrecedesTheSpawnGuard`,
which junctions a real directory and asserts nothing reached the far
side. Stating that boundary matters: a green structural gate must not
be mistaken for containment.
"""

from __future__ import annotations

import ast
import symtable
from pathlib import Path

import pytest

_SOURCE_ROOT = Path(__file__).resolve().parents[1] / "src" / "rtb"

_GUARD = "assert_write_destination_approved"

# The primitives that create or overwrite something on disk. `unlink`
# and `rmtree` are included deliberately: change `tester-write-
# containment`'s round-2 review found a DESTRUCTIVE `_safe_rmtree`
# running before its guard, and its own containment could not save it
# because it was scoped to the same redirected root.
_WRITE_CALLS = frozenset(
    {
        "mkdir",
        "write_text",
        "write_bytes",
        "copyfile",
        "copytree",
        "copy2",
        "rmtree",
        "_safe_rmtree",
        "unlink",
        "write_ea_set_file",
        "write_tester_ini",
    }
)

# Functions that legitimately write into a terminal tree WITHOUT the
# guard, each with the reason it is sound. Keyed by MODULE::FUNCTION
# (a blind judge caught the bare-name version: it would silently
# exempt any future function that merely SHARES a name with one of
# these, anywhere under rtb/). Anything not listed here must
# call the guard; adding an entry is a deliberate, reviewable act.
_EXEMPT: dict[str, str] = {
    "tester/compile.py::_derive_metaeditor_target": (
        "rtb.tester.compile -- performs its OWN realpath-vs-prefix check, "
        "which is the check this guard generalises; it predates the shared "
        "helper and is covered by its own tests"
    ),
    "tester/backtest.py::_await_report": "read-only poll; no write primitive of its own",
    "tester/process.py::launch": (
        "rtb.tester.process -- its only write is the JOB directory, which "
        "derives from `cwd`/`jobs_root` and never from `approved.path`. It "
        "does re-check the executable realpath against the prefix at spawn "
        "time, which is a different obligation from this one"
    ),
    "flow/adapters.py::_diagnostic": (
        "rtb.flow.adapters -- its only terminal-tree write is a `_safe_rmtree` "
        "of the directory `_stage_ex5_for_backtest()` just created, and that "
        "function calls the guard before creating it"
    ),
    "flow/adapters.py::make_real_diagnostic_fn": (
        "rtb.flow.adapters -- same as `_diagnostic`: the cleanup it owns acts "
        "only on a path already validated at staging time"
    ),
}


def _iter_module_files() -> list[Path]:
    return sorted(_SOURCE_ROOT.rglob("*.py"))


def _function_writes_under_approved(node: ast.FunctionDef) -> bool:
    """True when this function both DERIVES a path from an
    `ApprovedTarget` and calls a write primitive.

    `approved.path` is the single source every terminal-tree path in
    this codebase is built from, so referencing it is the marker that a
    write may land inside a terminal install."""
    source = ast.dump(node)
    if "approved" not in source:
        return False
    derives_from_approved = any(
        isinstance(child, ast.Attribute)
        and child.attr == "path"
        and isinstance(child.value, ast.Name)
        and child.value.id == "approved"
        for child in ast.walk(node)
    )
    if not derives_from_approved:
        return False
    writes = [child for child in ast.walk(node) if isinstance(child, ast.Call) and (
        (isinstance(child.func, ast.Attribute) and child.func.attr in _WRITE_CALLS)
        or (isinstance(child.func, ast.Name) and child.func.id in _WRITE_CALLS)
    )]
    # The smoke artifact has a read-only approved.path marker, not a terminal
    # write. Recognize only its exact workspace binding and direct destinations;
    # missing proof, rebinding or any other write retains conservative detection.
    binding = ast.parse(
        "artifact = expert.parent.parent / '.rtb-verification/smoke-diagnostics.json'"
    ).body[0]
    bindings = [child for child in node.body if ast.dump(child) == ast.dump(binding)]
    stores = [child.id for child in ast.walk(node) if isinstance(child, ast.Name)
              and isinstance(child.ctx, ast.Store) and child.id in {"artifact", "expert"}]
    mutated_roots = any(isinstance(child, ast.Attribute) and isinstance(child.ctx, ast.Store)
                        and any(isinstance(name, ast.Name) and name.id in {"artifact", "expert"}
                                for name in ast.walk(child)) for child in ast.walk(node))
    destinations = {ast.dump(ast.parse(expr, mode="eval").body) for expr in (
        "artifact.parent.mkdir", "artifact.write_bytes")}
    # Unsupported scopes and non-Name binding forms cannot establish identity.
    unsupported = any(
        (child is not node and isinstance(child, (
            ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda, ast.ClassDef)))
        or isinstance(child, ast.Match)
        or (isinstance(child, ast.ExceptHandler) and child.name is not None)
        for child in ast.walk(node)
    )
    try:
        function_table, = (
            table for table in symtable.symtable(
                ast.unparse(node), "<workspace-write-proof>", "exec").get_children()
            if table.get_type() == symtable.SymbolTableType.FUNCTION
            and table.get_name() == node.name
        )
        artifact_symbol = function_table.lookup("artifact")
        expert_symbol = function_table.lookup("expert")
        lexical_proof = (function_table.get_name() == node.name
                         and all(symbol.is_local() and not symbol.is_imported()
                                 and not symbol.is_global() and not symbol.is_nonlocal()
                                 for symbol in (artifact_symbol, expert_symbol))
                         and expert_symbol.is_parameter() and not expert_symbol.is_assigned()
                         and not artifact_symbol.is_parameter())
    except (SyntaxError, KeyError, ValueError):
        lexical_proof = False
    if (lexical_proof and not unsupported and len(bindings) == 1
            and stores == ["artifact"] and not mutated_roots
            and all(call.lineno > bindings[0].lineno
                    and ast.dump(call.func) in destinations for call in writes)):
        return False
    return bool(writes)


def _calls_guard(node: ast.FunctionDef) -> bool:
    return any(
        isinstance(child, ast.Call)
        and (
            (isinstance(child.func, ast.Name) and child.func.id == _GUARD)
            or (isinstance(child.func, ast.Attribute) and child.func.attr == _GUARD)
        )
        for child in ast.walk(node)
    )


@pytest.mark.parametrize("mutation", ["workspace", "terminal", "reassigned", "extra",
                                       "alias", "missing", "expert-reassigned", "attribute",
                                       "wrong-path", "duplicate", "before-binding", "nonparameter"])
def test_workspace_artifact_destination_proof(mutation: str) -> None:
    source = (
        "def capture(approved, expert):\n"
        "    marker = approved.path\n"
        "    artifact = expert.parent.parent / '.rtb-verification/smoke-diagnostics.json'\n"
        "    artifact.parent.mkdir(exist_ok=True)\n"
        "    artifact.write_bytes(b'payload')\n"
    )
    if mutation == "terminal":
        source = source.replace("expert.parent.parent", "approved.path.parent")
    elif mutation == "reassigned":
        source += "    artifact = approved.path\n"
    elif mutation == "extra":
        source += "    approved.path.write_bytes(b'extra')\n"
    elif mutation == "alias":
        source = source.replace("    artifact.write_bytes",
                                "    alias = artifact\n    alias.write_bytes")
    elif mutation == "missing":
        source = source.replace("    artifact = expert.parent.parent / "
                                "'.rtb-verification/smoke-diagnostics.json'\n", "")
    elif mutation == "expert-reassigned":
        source = source.replace("    marker", "    expert = approved.path\n    marker")
    elif mutation == "attribute":
        source += "    artifact.parent = approved.path\n"
    elif mutation == "wrong-path":
        source = source.replace("smoke-diagnostics.json", "other.json")
    elif mutation == "duplicate":
        source += source.splitlines(keepends=True)[2]
    elif mutation == "before-binding":
        source = source.replace("    marker", "    artifact.write_bytes(b'early')\n    marker")
    elif mutation == "nonparameter":
        source = source.replace("approved, expert", "approved")
    node = ast.parse(source).body[0]
    assert isinstance(node, ast.FunctionDef)
    assert _function_writes_under_approved(node) is (mutation != "workspace")


@pytest.mark.parametrize("form", ["function", "async", "lambda", "class", "except", "match",
                                  "except-expert", "match-expert"])
def test_workspace_proof_refuses_unsupported_bindings(form: str) -> None:
    source = (
        "def capture(approved, expert):\n"
        "    marker = approved.path\n"
        "    artifact = expert.parent.parent / '.rtb-verification/smoke-diagnostics.json'\n"
    )
    bodies = {
        "function": "    def overwrite(artifact):\n        artifact.write_bytes(b'x')\n"
                    "    overwrite(approved.path)\n",
        "async": "    async def overwrite(artifact):\n        artifact.write_bytes(b'x')\n"
                 "    overwrite(approved.path)\n",
        "lambda": "    overwrite = lambda artifact: artifact.write_bytes(b'x')\n"
                  "    overwrite(approved.path)\n",
        "class": "    class Writer:\n        artifact = approved.path\n"
                 "        artifact.write_bytes(b'x')\n",
        "except": "    try:\n        pass\n    except Exception as artifact:\n"
                  "        artifact.write_bytes(b'x')\n",
        "match": "    match approved.path:\n        case artifact:\n"
                 "            artifact.write_bytes(b'x')\n",
    }
    if form.endswith("-expert"):
        rebinding = bodies[form.removesuffix("-expert")].replace("artifact", "expert")
        source = source.replace("    artifact =", rebinding + "    artifact =")
        body = "    artifact.write_bytes(b'x')\n"
    else:
        body = bodies[form]
    node = ast.parse(source + body).body[0]
    assert isinstance(node, ast.FunctionDef)
    assert _function_writes_under_approved(node)


@pytest.mark.parametrize("binding", [
    "from target_module import target as artifact",
    "import target_module as artifact", "import target_module as expert",
    "import artifact.target_module", "from target_module import artifact",
    "global artifact", "global expert", "nonlocal artifact", "nonlocal expert",
])
def test_workspace_proof_refuses_lexical_rebinding(binding: str) -> None:
    source = (
        "def capture(approved, expert):\n"
        f"    {binding}\n"
        "    marker = approved.path\n"
        "    artifact = expert.parent.parent / '.rtb-verification/smoke-diagnostics.json'\n"
        "    artifact.write_bytes(b'payload')\n"
    )
    if binding.startswith(("import ", "from ")) and "artifact" in binding:
        source = source.replace(f"    {binding}\n", "").replace(
            "    artifact.write_bytes", f"    {binding}\n    artifact.write_bytes")
    # ast.parse admits scope-invalid declarations; the lexical proof must refuse
    # them too. No imported module or write operation is executed by this test.
    node = ast.parse(source).body[0]
    assert isinstance(node, ast.FunctionDef)
    assert _function_writes_under_approved(node)


def _offending_functions() -> list[str]:
    offenders: list[str] = []
    for path in _iter_module_files():
        try:
            tree = ast.parse(path.read_text(encoding="utf-8"))
        except SyntaxError:  # pragma: no cover - a broken module fails elsewhere
            continue
        for node in ast.walk(tree):
            if not isinstance(node, ast.FunctionDef):
                continue
            qualified = f"{path.relative_to(_SOURCE_ROOT).as_posix()}::{node.name}"
            if qualified in _EXEMPT:
                continue
            if _function_writes_under_approved(node) and not _calls_guard(node):
                offenders.append(f"{path.relative_to(_SOURCE_ROOT)}::{node.name}")
    return sorted(offenders)


class TestEveryApprovedDerivedWritePassesTheGuard:
    def test_no_unguarded_write_into_a_terminal_tree(self) -> None:
        offenders = _offending_functions()
        assert offenders == [], (
            "these functions derive a path from an ApprovedTarget and write to "
            "it without calling "
            f"{_GUARD}(): {offenders}. `guard.approve()` is LEXICAL, so a "
            "directory junction anywhere along that destination redirects the "
            "write into a demo or live terminal while the spawn guard still "
            "passes. Add the call before the first write, or add a reviewed "
            "entry to _EXEMPT stating why the function is sound without it."
        )

    def test_the_scan_actually_finds_the_guarded_functions(self) -> None:
        """Guards this test against becoming vacuous.

        If the detector stopped recognising terminal-tree writes it would
        report zero offenders and pass forever while protecting nothing.
        So assert it POSITIVELY identifies the functions known to write
        under an approved target -- if this list shrinks, the detector
        broke, not the codebase."""
        detected: list[str] = []
        for path in _iter_module_files():
            tree = ast.parse(path.read_text(encoding="utf-8"))
            for node in ast.walk(tree):
                if isinstance(node, ast.FunctionDef) and _function_writes_under_approved(node):
                    detected.append(node.name)

        for expected in ("run_backtest", "_stage_ex5_for_backtest", "stage_candidate_artifacts"):
            assert expected in detected, (
                f"the detector no longer recognises {expected!r} as writing under an "
                "approved target -- the scan has gone blind and would pass vacuously"
            )

    @pytest.mark.parametrize("name", sorted(_EXEMPT))
    def test_every_exemption_names_a_function_that_still_exists(self, name: str) -> None:
        """An exemption for a deleted or renamed function is a hole that
        looks like a decision."""
        module_part, _, function_name = name.partition("::")
        module_path = _SOURCE_ROOT / module_part
        assert module_path.is_file(), f"_EXEMPT names {name!r}, whose module is gone"
        tree = ast.parse(module_path.read_text(encoding="utf-8"))
        assert any(
            isinstance(node, ast.FunctionDef) and node.name == function_name
            for node in ast.walk(tree)
        ), f"_EXEMPT names {name!r}, which no longer exists in that module"
