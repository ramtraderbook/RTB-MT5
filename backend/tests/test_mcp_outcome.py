"""Tests for the uniform `ok` success discriminator on MCP tool payloads
(`rtb.mcp.outcome`, change `outcome-and-payload-ergonomics`).

The finding this closes: `status` carries four unrelated vocabularies
across the 16 research-mode tools and four tools omit it entirely, so a
consumer testing `status == "ok"` reads `register_strategy_design`'s
SUCCESSFUL `"DRAFTED"` as a failure. `"error"` was already a reliable
FAILURE marker, so this was a consumer trap, never a correctness defect
-- which is why the fix is strictly additive and every existing `status`
value is preserved.

The end-to-end evidence that real dispatched payloads carry `ok` lives
with the tools themselves (`test_mcp_authoring.py`'s round-trip,
`test_mcp_verification.py`'s compile/mint paths); this file pins the
derivation, its fail-closed direction, and the coverage rules that make
a future tool unable to skip it."""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

from rtb.mcp.outcome import (
    NOT_OK_STATUSES,
    OK_CONTRACT_NOTE,
    OK_STATUSES,
    derive_ok,
    with_ok,
)

_SRC_ROOT = Path(__file__).resolve().parents[1] / "src" / "rtb"

_PAYLOAD_PRODUCING_SOURCES = (
    _SRC_ROOT / "mcp" / "server.py",
    _SRC_ROOT / "mcp" / "authoring.py",
    _SRC_ROOT / "mcp" / "verification.py",
)
_FLOW_PAYLOAD_SOURCES = {
    "register_strategy_design": _SRC_ROOT / "flow" / "authoring.py",
    "list_project_files": _SRC_ROOT / "flow" / "authoring.py",
    "read_project_file": _SRC_ROOT / "flow" / "authoring.py",
    "read_project_file_snapshot": _SRC_ROOT / "flow" / "authoring.py",
    "write_project_file": _SRC_ROOT / "flow" / "authoring.py",
    "check_prior_attempts": _SRC_ROOT / "flow" / "authoring.py",
    "verify_compile": _SRC_ROOT / "flow" / "verification.py",
    "verify_static": _SRC_ROOT / "flow" / "verification.py",
    "verify_smoke": _SRC_ROOT / "flow" / "verification.py",
    "verify_semantic": _SRC_ROOT / "flow" / "verification.py",
    "freeze_and_mint": _SRC_ROOT / "flow" / "verification.py",
}
"""Every production result source that reaches MCP `_text_result()`:
direct dictionaries in the server/adapters, and the exact pure-flow functions
the adapters delegate to. Deliberately NOT the whole tree: `rtb.flow.
generation`'s manifest also has a `status` field (`"generated"`/
`"failed"`/`"aborted"`) and is NOT a tool payload -- it is the bounded
loop's own record, never returned through `_text_result()`."""


def _literal_status(payload: ast.expr) -> set[str]:
    if not isinstance(payload, ast.Dict):
        return set()
    return {
        value.value
        for key, value in zip(payload.keys, payload.values, strict=True)
        if isinstance(key, ast.Constant)
        and key.value == "status"
        and isinstance(value, ast.Constant)
        and isinstance(value.value, str)
    }


def _function_scope_nodes(function: ast.FunctionDef):
    """Walk `function` while excluding descendants that define a new scope."""
    pending = [function]
    while pending:
        node = pending.pop()
        if node is not function and isinstance(
            node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Lambda)
        ):
            continue
        yield node
        pending.extend(reversed(list(ast.iter_child_nodes(node))))


def _function_assignments(function: ast.FunctionDef) -> dict[str, ast.expr]:
    assignments: dict[str, ast.expr] = {}
    for node in _function_scope_nodes(function):
        if isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name):
                    assignments[target.id] = node.value
        elif (
            isinstance(node, ast.AnnAssign)
            and isinstance(node.target, ast.Name)
            and node.value is not None
        ):
            assignments[node.target.id] = node.value
    return assignments


def _returned_statuses(function: ast.FunctionDef) -> set[str]:
    assignments = _function_assignments(function)
    statuses: set[str] = set()
    for node in _function_scope_nodes(function):
        if not isinstance(node, ast.Return) or node.value is None:
            continue
        statuses |= _literal_status(node.value)
        if isinstance(node.value, ast.Name) and node.value.id in assignments:
            statuses |= _literal_status(assignments[node.value.id])
    return statuses


def _text_result_calls(function: ast.FunctionDef) -> list[ast.Call]:
    return [
        node
        for node in _function_scope_nodes(function)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id == "_text_result"
        and node.args
    ]


def _module_target_functions(tree: ast.Module) -> list[ast.FunctionDef]:
    """Return module-level functions and direct methods of module-level classes."""
    targets: list[ast.FunctionDef] = []
    for node in tree.body:
        if isinstance(node, ast.FunctionDef):
            targets.append(node)
        elif isinstance(node, ast.ClassDef):
            targets.extend(
                method for method in node.body if isinstance(method, ast.FunctionDef)
            )
    return targets


def _returned_handler_scopes(function: ast.FunctionDef) -> list[ast.FunctionDef]:
    """Return direct child handlers the module-level target returns."""
    children = {
        node.name: node for node in function.body if isinstance(node, ast.FunctionDef)
    }
    return [
        children[node.value.id]
        for node in _function_scope_nodes(function)
        if isinstance(node, ast.Return)
        and isinstance(node.value, ast.Name)
        and node.value.id in children
    ]


def _payload_target_functions(tree: ast.Module) -> list[ast.FunctionDef]:
    roots = _module_target_functions(tree)
    return roots + [handler for root in roots for handler in _returned_handler_scopes(root)]


def _collect_emitted_statuses(
    payload_trees: tuple[ast.Module, ...], flow_functions: dict[str, ast.FunctionDef]
) -> tuple[set[str], set[str]]:
    found: set[str] = set()
    delegated_names: set[str] = set()
    for tree in payload_trees:
        for function in _payload_target_functions(tree):
            assignments = _function_assignments(function)
            for call in _text_result_calls(function):
                payload = call.args[0]
                found |= _literal_status(payload)
                if not isinstance(payload, ast.Name):
                    continue
                assigned = assignments.get(payload.id)
                if assigned is None:
                    continue
                found |= _literal_status(assigned)
                if not isinstance(assigned, ast.Call) or not isinstance(assigned.func, ast.Name):
                    continue
                target = assignments.get(assigned.func.id, assigned.func)
                targets = (
                    (target.body, target.orelse) if isinstance(target, ast.IfExp) else (target,)
                )
                for branch in targets:
                    if not isinstance(branch, ast.Name):
                        continue
                    delegated = flow_functions.get(branch.id)
                    if delegated is not None:
                        delegated_names.add(branch.id)
                        found |= _returned_statuses(delegated)
    return found, delegated_names


class TestAstPayloadCoverageScope:
    def test_conditional_reader_alias_covers_both_result_sources(self) -> None:
        tree = ast.parse("""
def handler():
    reader = read_project_file_snapshot if include_sha256 else read_project_file
    result = reader()
    return _text_result(result)
""")
        sources = ast.parse("""
def read_project_file():
    return {"status": "ok"}
def read_project_file_snapshot():
    return {"status": "error"}
""")
        functions = {node.name: node for node in sources.body}
        found, delegated = _collect_emitted_statuses((tree,), functions)
        assert delegated == set(functions)
        assert found == {"ok", "error"}

    def test_nested_scopes_do_not_contribute_assignments_or_return_statuses(self) -> None:
        tree = ast.parse(
            """
def handler():
    payload = {"status": "ok"}
    def nested():
        payload = {"status": "unknown"}
        return {"status": "rejected"}
    class Inner:
        payload = {"status": "error"}
    return payload
"""
        )
        handler = tree.body[0]
        assert isinstance(handler, ast.FunctionDef)

        assert _literal_status(_function_assignments(handler)["payload"]) == {"ok"}
        assert _returned_statuses(handler) == {"ok"}

    def test_nested_scopes_do_not_contribute_text_result_statuses(self) -> None:
        tree = ast.parse(
            """
def handler():
    _text_result({"status": "ok"})
    if enabled:
        _text_result({"status": "minted"})
    def nested():
        _text_result({"status": "unknown"})
    class Inner:
        payload = _text_result({"status": "error"})
    callback = lambda: _text_result({"status": "rejected"})
"""
        )
        handler = tree.body[0]
        assert isinstance(handler, ast.FunctionDef)

        statuses = {
            status
            for call in _text_result_calls(handler)
            for status in _literal_status(call.args[0])
        }

        assert statuses == {"ok", "minted"}


    def test_complete_status_scan_excludes_nested_scope_roots(self) -> None:
        payload_tree = ast.parse(
            """
def module_handler():
    direct = {"status": "ok"}
    delegated = delegated_result()
    _text_result(direct)
    _text_result(delegated)

    def nested_function():
        nested = {"status": "unknown"}
        nested_delegated = nested_result()
        _text_result(nested)
        _text_result(nested_delegated)
        return nested

    class NestedClass:
        def nested_method(self):
            nested = {"status": "unknown"}
            _text_result(nested)
            return nested

class Tool:
    def method(self):
        payload = {"status": "minted"}
        _text_result(payload)
"""
        )
        flow_tree = ast.parse(
            """
def delegated_result():
    payload = {"status": "rejected"}
    return payload

def nested_result():
    payload = {"status": "unknown"}
    return payload
"""
        )
        flow_functions = {
            node.name: node
            for node in flow_tree.body
            if isinstance(node, ast.FunctionDef)
        }

        found, delegated_names = _collect_emitted_statuses((payload_tree,), flow_functions)

        assert found == {"ok", "minted", "rejected"}
        assert delegated_names == {"delegated_result"}


class TestOkDerivation:
    @pytest.mark.parametrize("status", sorted(OK_STATUSES))
    def test_affirmative_statuses_derive_true(self, status: str) -> None:
        """PINS the affirmative half of the table, including the two
        values that are NOT the string "ok": `register_strategy_design`'s
        domain state `"DRAFTED"` and `freeze_and_mint`'s `"minted"`.
        These are exactly the successes a `status == "ok"` consumer
        misread as failures."""
        assert derive_ok({"status": status}) is True

    @pytest.mark.parametrize("status", sorted(NOT_OK_STATUSES))
    def test_non_affirmative_statuses_derive_false(self, status: str) -> None:
        """PINS the negative half. Note it holds THREE different
        readings that `ok` deliberately collapses and `status` keeps
        apart: a fault (`"error"`), two legitimate negative verdicts
        (`"ok_false"`, `"rejected"`), and a standing declaration
        (`"not_implemented"`). What they share is that none of them
        produced anything a caller should act on."""
        assert derive_ok({"status": status}) is False

    def test_freeze_and_mint_rejection_is_not_ok(self) -> None:
        """PINS the ONE decision this change had to make and state
        plainly: `freeze_and_mint`'s `"rejected"` is `ok: False`. A gate
        refusal is not an error -- but it minted NOTHING, so a consumer
        branching on `ok` must not proceed as if a candidate now exists.
        The refusal-vs-fault distinction stays readable in `status`."""
        assert with_ok({"status": "rejected", "reasons": ["static check failed"]}) == {
            "status": "rejected",
            "reasons": ["static check failed"],
            "ok": False,
        }

    def test_a_reporting_tool_is_ok_even_when_its_verdict_is_negative(self) -> None:
        """PINS the boundary that keeps `ok` UNIFORM: `run_static_checks`
        /`run_smoke`/`run_semantic` exist to REPORT a verdict, so a
        negative verdict is still the outcome they exist to produce.
        `ok` must never restate a per-tool verdict -- if it did, it would
        mean something different in every tool and be useless as a
        discriminator."""
        assert with_ok({"status": "ok", "passed": False, "findings": ["E001"]})["ok"] is True
        assert with_ok({"status": "ok", "outcome": "REFUTED"})["ok"] is True

    @pytest.mark.parametrize("status", ["completed", "OK", "", "unknown", 1, None, True])
    def test_an_unrecognized_status_fails_closed_to_false(self, status: object) -> None:
        """PINS the fail-closed DIRECTION. For a SUCCESS discriminator
        the dangerous error is announcing success for something that
        failed, so an unenumerated (or non-`str`) status derives
        `False`. A future tool with a new affirmative status must add it
        to `OK_STATUSES`; until it does, its successes read as
        `ok: False` -- conservative and visible, never the reverse.

        Note `"OK"` and `""`: matching is exact and case-sensitive, and
        no truthiness shortcut is taken."""
        assert derive_ok({"status": status}) is False

    def test_an_absent_status_derives_true(self) -> None:
        """PINS the four tools that carry no `status` at all
        (`check_prior_attempts`, `list_project_files`,
        `read_project_file`, `write_project_file`). This is not a guess:
        in this layer EVERY failure path produces an envelope that does
        carry `status: "error"`, so a payload without one is a delegated
        success by construction. Deriving `False` here would mark all of
        their successes failures -- that is not caution, it is a broken
        tool surface."""
        assert with_ok({"files": ["Experts/MyEA.mq5"]}) == {
            "files": ["Experts/MyEA.mq5"],
            "ok": True,
        }


class TestOkIsAdditiveOnly:
    def test_an_existing_ok_is_never_overwritten(self) -> None:
        """PINS the no-overwrite rule. `rtb.flow.verification.
        verify_compile()` sets its own `ok`; a helper that recomputed
        over an existing one could turn a producer's `False` into a
        `True`, which is the exact failure mode `ok` exists to prevent.
        The stamped payload is returned verbatim, key order included."""
        payload = {"status": "error", "ok": True, "note": "deliberately contradictory"}

        assert with_ok(payload) == payload
        assert list(with_ok(payload)) == list(payload)

    def test_the_original_payload_is_not_mutated(self) -> None:
        payload = {"status": "ok"}

        with_ok(payload)

        assert "ok" not in payload

    @pytest.mark.parametrize("payload", ["a string", 42, None, ["a", "list"]])
    def test_a_non_dict_payload_passes_through_unchanged(self, payload: object) -> None:
        """PINS the shape guard: there is nowhere to put a key, and
        wrapping the value in an envelope would CHANGE a tool's result
        shape -- the one thing a strictly-additive fix must not do. No
        tool returns a non-dict today; this is the guard, not a live
        path."""
        assert with_ok(payload) is payload

    def test_the_derivation_agrees_with_verify_compiles_own_ok_key(self) -> None:
        """PINS the pre-existing-key agreement. `verify_compile()`
        already emitted `{"status": "ok", "ok": True, ...}` and
        `{"status": "ok_false", "ok": False, ...}` before this module
        existed. `with_ok()` leaves those untouched, so the two would
        drift silently if the table ever disagreed -- this asserts they
        do not, rather than leaving it to inspection."""
        assert derive_ok({"status": "ok"}) is True
        assert derive_ok({"status": "ok_false"}) is False

    def test_every_text_content_construction_stamps_ok(self) -> None:
        """PINS the claim the `_text_result()` docstrings make -- that
        stamping at that one function covers EVERY payload this surface
        emits. That claim is only true while `_text_result()` is the
        only place a `TextContent` is constructed, which is a property
        of the source, not of the docstring. Without this scan the
        comment would be exactly the kind of overclaim this repository
        keeps having to correct.

        Line-scoped, and therefore also SECONDARY: it recognises
        one-line constructions (all three that exist). A future
        multi-line construction fails this test rather than passing it
        silently -- a false alarm that forces a look is the right side
        to be wrong on here."""
        offenders: list[str] = []
        stamped: list[str] = []
        for path in sorted((_SRC_ROOT / "mcp").glob("*.py")):
            for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
                if "TextContent(" not in line:
                    continue
                (stamped if "with_ok(" in line else offenders).append(f"{path.name}:{number}")

        assert offenders == []
        # Not vacuous: the scan must still be FINDING the constructions
        # it claims to police (one per adapter module, plus the server's
        # own). A pattern that stopped matching would otherwise pass this
        # test by seeing nothing at all. A LOWER bound, not an exact
        # count: three exist today (one per adapter module plus the
        # server's own), and a legitimately-stamped fourth should not
        # have to edit this line to land.
        assert len(stamped) >= 3

    def test_every_emitted_status_literal_is_classified(self) -> None:
        """PINS every documented MCP result source, so a new top-level
        status is loud rather than silently `ok: False`: direct literal
        dictionaries, delegated flow payloads, and named variables passed
        into `_text_result()`. It deliberately reads only a result
        dictionary's TOP-LEVEL `status`; nested domain/preview statuses
        are data, not MCP result classifications.

        This bounded AST data-flow scan follows assignments, returns, and
        calls only. A dynamically assembled status remains outside its
        proof and still fails closed at runtime."""
        flow_functions: dict[str, ast.FunctionDef] = {}
        for path in set(_FLOW_PAYLOAD_SOURCES.values()):
            tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
            flow_functions.update(
                {
                    node.name: node
                    for node in tree.body
                    if isinstance(node, ast.FunctionDef)
                }
            )

        payload_trees = tuple(
            ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
            for path in _PAYLOAD_PRODUCING_SOURCES
        )
        found, delegated_names = _collect_emitted_statuses(payload_trees, flow_functions)

        assert delegated_names == set(_FLOW_PAYLOAD_SOURCES)
        assert found, "the top-level payload scan found no status literals -- the scan has rotted"
        assert found <= (OK_STATUSES | NOT_OK_STATUSES)
        assert not (OK_STATUSES & NOT_OK_STATUSES)

    def test_top_level_unknown_is_found_but_nested_statuses_are_not(self) -> None:
        tree = ast.parse(
            """
def handler():
    payload = {"status": "unknown", "preview": {"status": "available"}}
    return _text_result(payload)
"""
        )
        handler = tree.body[0]
        assert isinstance(handler, ast.FunctionDef)
        text_result_call = next(
            node
            for node in ast.walk(handler)
            if isinstance(node, ast.Call)
            and isinstance(node.func, ast.Name)
            and node.func.id == "_text_result"
        )
        assert isinstance(text_result_call.args[0], ast.Name)
        payload = _function_assignments(handler)[text_result_call.args[0].id]
        statuses = _literal_status(payload)

        assert statuses == {"unknown"}
        assert not statuses <= (OK_STATUSES | NOT_OK_STATUSES)


class TestOkContractIsOnEveryToolDescription:
    """The `types.Tool` description is the surface a Model-A caller
    actually reads, so the `ok` contract has to be stated there. These
    tests are what make an omission fail the build."""

    def _all_tool_definitions(self):
        from rtb.mcp.authoring import AuthoringContext, build_authoring_tool_definitions
        from rtb.mcp.server import _CAPABILITY_TOOL_DEFINITIONS
        from rtb.mcp.verification import (
            VerificationContext,
            build_mint_tool_definitions,
            build_verify_tool_definitions,
        )

        # Schema-only inspection: the contexts are never touched by a
        # tool DEFINITION, only by its handler closure, so placeholder
        # fields are sufficient here and keep this test free of the
        # workspace/campaign fixtures the dispatch tests need.
        authoring_ctx = AuthoringContext(workspace=None, now_fn=None, campaign=None)  # type: ignore[arg-type]
        verification_ctx = VerificationContext(
            workspace=None,  # type: ignore[arg-type]
            deps=None,  # type: ignore[arg-type]
            now_fn=None,  # type: ignore[arg-type]
            usage_fn=None,  # type: ignore[arg-type]
            campaign=None,  # type: ignore[arg-type]
        )
        return (
            [definition.tool for definition in _CAPABILITY_TOOL_DEFINITIONS.values()]
            + [d.tool for d in build_authoring_tool_definitions(authoring_ctx)]
            + [d.tool for d in build_verify_tool_definitions(verification_ctx)]
            + [d.tool for d in build_mint_tool_definitions(verification_ctx)]
        )

    def test_the_surface_is_the_sixteen_tools_this_change_reviewed(self) -> None:
        """PINS the denominator. If a 17th tool appears, this fails and
        forces whoever added it past the coverage test below rather than
        letting it slip in undescribed."""
        names = {tool.name for tool in self._all_tool_definitions()}

        assert names == {
            "read_account",
            "read_history",
            "read_market",
            "compile",
            "backtest",
            "optimize",
            "register_strategy_design",
            "list_project_files",
            "read_project_file",
            "write_project_file",
            "check_prior_attempts",
            "compile_project",
            "run_static_checks",
            "run_smoke",
            "run_semantic",
            "freeze_and_mint",
        }

    def test_every_tool_description_states_the_ok_contract(self) -> None:
        missing = [
            tool.name
            for tool in self._all_tool_definitions()
            if OK_CONTRACT_NOTE not in (tool.description or "")
        ]

        assert missing == []
