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

import re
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
    _SRC_ROOT / "flow" / "authoring.py",
    _SRC_ROOT / "flow" / "verification.py",
)
"""Every module whose returned dicts become an MCP tool payload -- the
two adapters, the server itself, and the two pure `rtb.flow` modules the
adapters delegate to. Deliberately NOT the whole tree: `rtb.flow.
generation`'s manifest also has a `status` field (`"generated"`/
`"failed"`/`"aborted"`) and is NOT a tool payload -- it is the bounded
loop's own record, never returned through `_text_result()`."""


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
        """PINS coverage at the SOURCE, so an unclassified status is
        loud rather than silently `ok: False`. Scans every module whose
        dicts become a tool payload for `"status": "<literal>"` and
        requires each value to appear in exactly one of the two sets.

        A SECONDARY tripwire, like this package's own generic-dispatch
        scan: it sees only literal spellings, so a status assembled at
        runtime is invisible to it. The runtime derivation still fails
        closed for anything it misses."""
        pattern = re.compile(r'"status":\s*"([^"]*)"')
        found: set[str] = set()
        for path in _PAYLOAD_PRODUCING_SOURCES:
            found |= set(pattern.findall(path.read_text(encoding="utf-8")))

        assert found, "the scan found no status literals at all -- the pattern has rotted"
        assert found <= (OK_STATUSES | NOT_OK_STATUSES)
        assert not (OK_STATUSES & NOT_OK_STATUSES)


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
