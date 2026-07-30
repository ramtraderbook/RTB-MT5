"""The uniform success discriminator every MCP tool payload carries.

## The problem this closes

Across the research-mode tool surface, `status` carries FIVE unrelated
vocabularies and seven tools omit it entirely:

  - `"error"` -- the error envelope (`rtb.mcp.authoring`,
    `rtb.mcp.verification`, and `RtbMcpServer.dispatch()`'s own
    malformed-arguments refusal);
  - `"ok"` / `"ok_false"` -- `rtb.flow.verification`'s verify tools;
  - `"DRAFTED"` -- a DOMAIN STATE, `register_strategy_design`;
  - `"minted"` / `"rejected"` -- `freeze_and_mint`;
  - `"not_implemented"` -- the declaration-only `compile`/`backtest`/
    `optimize` members;
  - absent -- `check_prior_attempts`, `list_project_files`,
    `read_project_file`, `write_project_file`, AND the three read tools
    `read_account`, `read_history`, `read_market`, whose success payloads
    are plain `mt5client` dataclass dumps carrying no `status` key. Seven,
    not four: the read tools are stamped through the SAME choke point, so
    the absent-status rule below is applied to them too and the count has
    to include them or the rule's justification is incomplete for the
    layer it actually runs in.

A consumer testing `status == "ok"` reads `register_strategy_design`'s
SUCCESSFUL `"DRAFTED"` as a failure. Note what this is and is not:
`"error"` is a reliable FAILURE marker today, so no failure has ever been
readable as a success. This is a consumer trap, not a correctness defect,
and the fix is correspondingly conservative -- strictly ADDITIVE. Every
existing `status` value is preserved verbatim; nothing is renamed,
nothing is removed.

## What `ok` means -- state this to a consumer, do not let them guess

`ok` is TRUE when the call produced the outcome the tool exists to
produce, and FALSE when it did not. It is NOT "no exception was raised":

  - `freeze_and_mint` returning `status: "rejected"` is `ok: False`. A
    gate refusal is a legitimate, expected verdict -- it is not an error
    -- but it minted NOTHING, so a consumer that branches on `ok` must
    not proceed as if a candidate now exists. The distinction between a
    refusal and a fault stays available in `status` (`"rejected"` vs
    `"error"`), which is exactly why `status` is preserved.
  - `compile_project` returning `status: "ok_false"` is `ok: False` --
    the compile failed and there is no artifact.
  - `run_static_checks`/`run_smoke`/`run_semantic` returning
    `status: "ok"` are `ok: True` EVEN WHEN their own verdict is
    negative (`passed: false`, a REFUTED outcome). These tools exist to
    REPORT a verdict; reporting one is the outcome they exist to
    produce. Their verdict is a separate field and must be read as one.
    `ok` never restates a per-tool verdict -- if it did, it would not be
    uniform.

The rule is therefore mechanical: `ok` is a boolean RESTATEMENT of
whether `status` denotes an affirmative terminal status. It is derived
from `status`, never from the payload's domain fields.

## Why the derivation lives here and not in the handlers

`with_ok()` is applied inside each module's `_text_result()` -- the ONE
function every tool payload in that module is serialized through (there
is no other construction of `types.TextContent` anywhere in
`rtb.mcp`). A future tool therefore gets `ok` by construction: it would
have to bypass `_text_result()` entirely to lack one. Sprinkling the key
across handlers is what leaves the sixth new tool without it.

`rtb.flow.verification.verify_compile()` ALREADY emitted its own `ok`
key (`ok: True` alongside `status: "ok"`, `ok: False` alongside
`status: "ok_false"`) before this module existed. That pre-existing key
is never overwritten -- and it does not need to be: the table below
derives exactly the same values for those two statuses. The agreement is
pinned by a test rather than left to inspection.
"""

from __future__ import annotations

__all__ = ["NOT_OK_STATUSES", "OK_CONTRACT_NOTE", "OK_STATUSES", "derive_ok", "with_ok"]

OK_STATUSES: frozenset[str] = frozenset({"ok", "DRAFTED", "minted"})
"""Every `status` value that denotes an affirmative outcome."""

NOT_OK_STATUSES: frozenset[str] = frozenset({
    "error",
    "ok_false",
    "rejected",
    "not_implemented",
})
"""Every `status` value that denotes a NON-affirmative outcome. Three
readings live here, deliberately, and they are not the same thing --
which is why `status` remains the field that tells them apart:
`"error"` is a fault, `"ok_false"`/`"rejected"` are legitimate negative
verdicts, and `"not_implemented"` is a standing declaration that the
tool does no work at all (see `rtb.mcp.server._declaration_only_handler`
-- an architectural decision, not unfinished wiring). What they share,
and all `ok` claims, is that none of them produced the outcome a
consumer would act on."""


def with_ok(payload: object) -> object:
    """Return `payload` with a uniform boolean `ok` added, derived from
    its own `status`.

    Three deliberate non-actions:

    - A payload that is not a `dict` is returned UNCHANGED. There is
      nowhere to put a key, and inventing an envelope around it would
      change the shape of a tool's result -- the one thing a "strictly
      additive" fix must not do. (No tool returns a non-dict today; this
      is the guard, not a live path.)
    - A payload that ALREADY carries `ok` is returned UNCHANGED, key
      order and value intact -- `rtb.flow.verification.verify_compile()`
      sets its own. Never overwritten: silently rewriting a value a
      producer chose would make this helper capable of turning a
      producer's `False` into a `True`, which is precisely the failure
      mode `ok` exists to make impossible. The two agree today, and
      `TestOkIsAdditiveOnly.test_the_derivation_agrees_with_verify_
      compiles_own_ok_key` pins that they do.
    - Nothing is RAISED for an unrecognized `status`. These module
      docstrings promise that no raw exception ever crosses the MCP tool
      boundary, and a payload-shape surprise is the worst possible
      moment to break that promise.

    An unrecognized (or non-`str`) `status` derives `ok: False`. That is
    the fail-closed DIRECTION for a success discriminator: the dangerous
    error is announcing success for something that failed, so an
    unenumerated status is reported as "did not succeed" while `status`
    itself still travels verbatim for the consumer to inspect. A future
    tool introducing a new affirmative status must add it to
    `OK_STATUSES`; until it does, its successes read as `ok: False`
    -- conservative, visible, and cheap to fix.

    An ABSENT `status` derives `ok: True`. This is not a guess: in this
    layer every failure path produces an envelope that DOES carry
    `status` (`"error"`, from `_error_result()`/
    `_missing_argument_result()`/`_database_error_result()`), so a
    payload arriving here without one is a delegated success return by
    construction -- the four `status`-less tools (`check_prior_attempts`,
    `list_project_files`, `read_project_file`, `write_project_file`).
    Deriving `False` there would mark every one of their successes a
    failure, which is not caution, it is a broken tool surface."""
    if not isinstance(payload, dict):
        return payload
    if "ok" in payload:
        return payload
    return {**payload, "ok": derive_ok(payload)}


def derive_ok(payload: dict[str, object]) -> bool:
    """The pure `status` -> `ok` derivation, split out so a test can
    exercise the table directly instead of through JSON serialization.
    See `with_ok()` for the reasoning behind each branch."""
    if "status" not in payload:
        return True
    status = payload["status"]
    return isinstance(status, str) and status in OK_STATUSES


OK_CONTRACT_NOTE = (
    " Every result payload carries a boolean `ok`: true means this call produced the "
    "outcome the tool exists to produce, false means it did not (an error envelope, a "
    "failed check, or a refusal that changed nothing). `ok` is NOT a restatement of a "
    "diagnostic verdict -- a tool whose job is to REPORT a verdict is ok:true even when "
    "the verdict is negative. `status` keeps its own per-tool vocabulary and remains the "
    "field that distinguishes a refusal from a fault."
)
"""The single source of the `ok` contract sentence appended to EVERY
`types.Tool.description` on this surface -- the description text is what
a Model-A caller actually reads, so the contract has to be stated there,
not only in Python docstrings. Defined once and concatenated at each
definition site (rather than injected by a wrapper) so the tool literals
stay plain data;
`TestOkContractIsOnEveryToolDescription.test_every_tool_description_
states_the_ok_contract` asserts every registered tool's
description contains it, which is what makes an omission fail the build
instead of shipping silently."""
