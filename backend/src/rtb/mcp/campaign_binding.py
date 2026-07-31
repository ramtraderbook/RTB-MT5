"""The campaign a research-mode MCP server is BOUND to for its whole
lifetime (change `mcp-campaign-bound-window`), plus the refusals raised
when a per-call tool argument names a different one, or when a tool
reaches a DESIGN whose own stored campaign is a different one.

Why this exists. `python -m rtb.mcp` now takes a REQUIRED
`--campaign-id` for `research` mode and validates its
`--from-date`/`--to-date` evidence window against THAT campaign's
declared out-of-sample period, refusing at startup when the two overlap
(`rtb.mcp.__main__._validate_evidence_window_or_exit`). That startup
check is worth exactly nothing on its own, because the campaign a tool
call writes into is a PER-CALL argument: `register_strategy_design`
takes `campaign_id` (the campaign's INTEGER row id) and
`freeze_and_mint` takes `campaign_id` (the campaign's PUBLIC text id).
Without the binding enforced here, an operator could launch with a
window validated against campaign A and then mint into campaign B --
whose OOS period the window may sit squarely inside. The startup
refusal would have passed, and the leak it exists to close would be
wide open.

So this module makes the launcher's flag and the tools' arguments ONE
decision: the launcher resolves `--campaign-id` once, hands the two
resulting identity values down as a `BoundCampaign`, and every campaign-
carrying tool refuses any argument that does not name that same
campaign.

WHICH OF THE TWO CHECKS CARRIES THE WEIGHT, since they are not
symmetric. `register_strategy_design`'s is the load-bearing one: it is
what stops a design ever being registered against an unbound campaign,
and therefore what closes the register-then-mint path. `freeze_and_mint`
is defence in depth -- `rtb.flow.minting.mint_generated_candidate()`
INDEPENDENTLY refuses when the design's own stored campaign row id does
not equal the campaign being minted into, so a design registered under
the bound campaign was already unmintable elsewhere. The freeze-side
check adds a clear, early refusal for a design that reached another
campaign by some path this module does not get to see, and costs a
diagnostic backtest less than letting the mint discover it.

THE OTHER HALF: A DESIGN'S OWN CAMPAIGN (change
`mcp-bind-iteration-tools`). The two argument checks above only reach
the tools that TAKE a `campaign_id`. The iteration-loop tools --
`write_project_file`, `list_project_files`, `read_project_file`,
`compile_project`, `run_static_checks`, `run_smoke`, `run_semantic` --
take none: they are keyed by `design_id` alone. That left a real
residual, disclosed at the time in `rtb.mcp.__main__`'s Decision 9 and
found by a Judgment Day judge: a server bound to campaign A, launched
with an evidence window lawfully DISJOINT from A's out-of-sample period
but overlapping B's, could still run `run_smoke`/`run_semantic` over a
design registered under B -- showing B's out-of-sample behaviour to
whoever is authoring the strategy, before B's single sanctioned OOS look
was ever spent. Nothing downstream could detect it: no persisted metric
is falsified, and the write-once OOS lock protects the `oos_results`
ROW, not the information reaching the author.

`require_bound_design()` closes it by resolving the design's OWN
`strategy_designs.campaign_id` server-side and refusing when it is not
the bound campaign's row id. Server-side and NOT a new tool argument, on
purpose: the design row already carries its campaign, so asking the
caller to restate it would widen seven input contracts to re-supply a
fact the database already holds -- and a caller-supplied value is
exactly the thing a caller can get wrong.

WHAT `require_bound_design()` DELIBERATELY DOES NOT REFUSE, because
turning either into a refusal would be a regression rather than a
tightening:

- A `design_id` with NO `strategy_designs` row. There is no stored
  campaign to disagree with, and each of the seven tools already has its
  OWN not-found refusal (`DesignNotFoundError` /
  `ProjectFileNotFoundError` / `WorkspacePathError`, and
  `DesignNotDraftedError` for `freeze_and_mint`) that names the real
  problem: the design was never registered. Relabelling that as a
  binding failure would report the subtler problem and hide the more
  basic one -- the same masking defect `_require_arguments()` in the two
  adapter modules exists to prevent.
- A `design_id` that is not a `str`, OR a `str` that does not match the
  same safe-slug shape `rtb.flow.authoring`/`rtb.flow.verification` each
  enforce before ever touching a design's workspace (`_DESIGN_ID_PATTERN`,
  duplicated below in this module's own idiom -- see its own comment for
  why duplicated rather than imported). Neither can identify a row that
  would pass the delegated call's own shape check, and handing either to
  `sqlite3` risks a worse diagnostic standing in for the delegated call's
  own typed complaint about the argument's shape: an `InterfaceError` for
  a non-`str`, or -- for a `str` containing an unpaired UTF-16 surrogate,
  which `re.fullmatch` accepts but sqlite3's UTF-8 parameter binding
  cannot encode -- a `UnicodeEncodeError`. Falling through before ever
  calling `sqlite3` leaves that complaint exactly as it is today.

Consequence of the first bullet, stated rather than left implicit: an
ORPHANED workspace directory -- one `scaffold_project()` created before
a `draft()` that then failed -- stays readable by `list_project_files`/
`read_project_file`. That is not a hole in what this check claims: an
orphan carries no campaign at all, so it is not a design registered
under B, and the leak this check closes is about reaching B's REGISTERED
designs.

WHAT IS CARRIED, and what deliberately is NOT. Only the two IMMUTABLE
identity values -- the integer row id and the public text id. Not the
`Campaign` row itself. The launcher reads that row once, before
migrations, over a read-only connection; `campaigns` has no update
method for its identity or its windows anywhere in `rtb.storage.
campaigns` (spec `oos-write-once-lock`, "OOS Window Is Fixed
Per-Campaign at Creation"), so a snapshot of THOSE two fields cannot go
stale. `Campaign.state` very much CAN change (ACTIVE -> COMPLETED /
CAMPAIGN_REJECTED), and carrying the whole row would put a stale
`state` within reach of a handler that might read it. Restricting the
carrier to two scalars makes that structurally impossible rather than
merely discouraged. Live state checks stay where they already are:
`rtb.flow.minting.mint_generated_candidate()` re-reads the campaign's
state inside its own write transaction.

WHAT THIS DOES NOT CLAIM. This is an AGREEMENT check, not an
authorization check and not a window check. It proves the tool argument
names the campaign the server was launched against; it proves nothing
about whether that campaign is ACTIVE, within limits, or otherwise
mintable -- every one of those guards already lives downstream and is
untouched here."""

from __future__ import annotations

import re
import sqlite3
from dataclasses import dataclass

from rtb.storage.strategy_designs import StrategyDesignRepository

__all__ = ["BoundCampaign", "CampaignBindingError", "require_bound_design"]

# IDENTICAL shape to `rtb.flow.authoring._DESIGN_ID_PATTERN` / `rtb.flow.
# verification._DESIGN_ID_PATTERN` -- a safe path segment (lowercase
# alnum/`_`/`-`, 3-64 chars, starting with an alnum). Duplicated here
# rather than imported, mirroring this codebase's established per-module
# local-pattern convention (those two modules already duplicate the same
# regex between each other rather than share a private name across a
# module boundary); used ONLY to decide whether `design_id` is even
# shaped like something `sqlite3` can safely bind, never to enforce the
# shape itself -- that enforcement stays owned by the delegated call.
_DESIGN_ID_PATTERN = re.compile(r"^[a-z0-9][a-z0-9_-]{2,63}$")


class CampaignBindingError(RuntimeError):
    """A campaign-carrying tool argument does not name the campaign this
    server was launched with (`--campaign-id`). Deliberately NOT a
    subclass of `rtb.flow.errors.FlowError` or `rtb.campaign.errors.
    CampaignError`: this is a launcher/caller DISAGREEMENT detected at
    the MCP adapter boundary before any delegated call runs, not a
    domain-layer rejection, and the adapters catch it in their own
    explicit `except` clause so it can never ride an unrelated one."""


# The shared TAIL of every refusal below -- the consequence and the
# operator's actual fix, appended verbatim to whichever mismatch is
# being reported. One constant rather than three copies so the three
# checks (`campaign_id` as a row id, `campaign_id` as a public id, and a
# design's own stored campaign) cannot drift apart on the part that
# tells the operator what to DO about it.
_BINDING_CONSEQUENCE = (
    " This MCP server was launched with --campaign-id, and its --from-date/--to-date "
    "evidence window was validated against that campaign's out-of-sample period ONLY; "
    "authoring, iterating on, or minting a design that belongs to a different campaign "
    "would run the design-iteration loop against a window nothing has checked against "
    "that campaign's OOS. Relaunch 'python -m rtb.mcp' with --campaign-id (and an "
    "evidence window) for the campaign you intend to use."
)


@dataclass(frozen=True, slots=True)
class BoundCampaign:
    """The one campaign a `research` MCP server may author or mint into,
    as its two immutable identity values.

    Two fields rather than one because the two tools speak DIFFERENT
    keys for the same campaign, and neither is derivable from the other
    without another database read:

    - `register_strategy_design` -> `campaign_id` is the campaign's
      INTEGER row id (`rtb.storage.strategy_designs.
      StrategyDesignRepository.draft()`: "the campaign's INTEGER row id,
      not its public `campaign_id` text").
    - `freeze_and_mint` -> `campaign_id` is the campaign's PUBLIC TEXT
      id, which `rtb.flow.verification.freeze_and_mint()` resolves via
      `CampaignRepository.get()`.

    Carrying both, resolved from the SAME row at startup, is what makes
    the two checks below agreement checks rather than two independent
    guesses."""

    row_id: int
    public_id: str

    def require_row_id(self, supplied: object) -> None:
        """Refuse unless `supplied` is exactly this campaign's integer
        row id -- the key `register_strategy_design` speaks.

        `bool` is rejected explicitly even though it is an `int`
        subclass: `True == 1` in Python, so a caller sending `true` for
        `campaign_id` would otherwise silently bind to row id 1. The
        tool's own JSON schema says `integer`, so a non-int is a caller
        error, refused rather than coerced -- coercing `"7"` to `7`
        would mean this check accepting an argument shape the schema
        does not declare."""
        if isinstance(supplied, bool) or not isinstance(supplied, int):
            raise CampaignBindingError(
                f"campaign_id must be the campaign's INTEGER row id, got "
                f"{type(supplied).__name__} {supplied!r}; this server is bound to campaign "
                f"{self.public_id!r} (row id {self.row_id})"
            )
        if supplied != self.row_id:
            raise CampaignBindingError(self._mismatch_message(supplied))

    def require_public_id(self, supplied: object) -> None:
        """Refuse unless `supplied` is exactly this campaign's public
        text id -- the key `freeze_and_mint` speaks. A non-`str` is
        refused rather than stringified, for the same reason
        `require_row_id()` refuses rather than coerces."""
        if not isinstance(supplied, str):
            raise CampaignBindingError(
                f"campaign_id must be the campaign's public TEXT id, got "
                f"{type(supplied).__name__} {supplied!r}; this server is bound to campaign "
                f"{self.public_id!r} (row id {self.row_id})"
            )
        if supplied != self.public_id:
            raise CampaignBindingError(self._mismatch_message(supplied))

    def require_design_campaign(self, design_id: str, stored_row_id: object) -> None:
        """Refuse unless `stored_row_id` -- a `strategy_designs` row's
        own `campaign_id` column, resolved server-side by
        `require_bound_design()` -- is exactly this campaign's row id.

        No type guard here, unlike `require_row_id()` above. That guard
        exists because `campaign_id` is a CALLER-supplied JSON value and
        `True == 1` would bind a `true` argument to row id 1;
        `stored_row_id` comes out of an `INTEGER NOT NULL REFERENCES
        campaigns(id)` column that this process wrote through
        `StrategyDesignRepository.draft()`, so it is not a caller shape
        to be validated. A plain `!=` is therefore the whole check.

        Stated precisely rather than dressed up as a type guard it is
        not: `None` and a string both compare unequal to an `int` row id
        and so refuse, but `1.0 == 1` in Python, so a float 1.0 sitting
        in that column would PASS. That is acceptable here only because
        the value is not caller-reachable; it would not be if this
        method ever grew a caller-supplied argument."""
        if stored_row_id != self.row_id:
            raise CampaignBindingError(
                f"design_id {design_id!r} is registered under campaign row id "
                f"{stored_row_id!r}, not this server's bound campaign {self.public_id!r} "
                f"(row id {self.row_id}) -- refusing." + _BINDING_CONSEQUENCE
            )

    def _mismatch_message(self, supplied: object) -> str:
        """The ONE wording for "you named another campaign", so the two
        argument checks above cannot drift apart. States the consequence,
        not just the mismatch: the operator's real fix is a relaunch,
        since the evidence window this process was started with was
        validated against THIS campaign's out-of-sample period and
        nothing else."""
        return (
            f"campaign_id {supplied!r} does not name this server's bound campaign "
            f"{self.public_id!r} (row id {self.row_id}) -- refusing." + _BINDING_CONSEQUENCE
        )


def require_bound_design(
    conn: sqlite3.Connection, campaign: BoundCampaign, design_id: object
) -> None:
    """Resolve `design_id`'s own `strategy_designs.campaign_id`
    SERVER-SIDE and refuse unless it is `campaign`'s row id (change
    `mcp-bind-iteration-tools`) -- the check every `design_id`-keyed
    tool runs before it touches that design's workspace or spends a
    compile/backtest. See this module's docstring for the residual it
    closes and for the two fall-through cases below.

    Read-only and CHEAP: one indexed `SELECT` on the connection the tool
    was going to use anyway. Placed at the very top of each handler, so
    it precedes every filesystem call, every `realpath()`, every
    MetaEditor launch and every tester run in the delegated path -- the
    "refuse before the side effect" ordering these adapters already
    follow for their argument checks.

    Falls through silently (no refusal, no exception of its own) in two
    cases, each because refusing would REPLACE a better diagnostic with
    a worse one:

    - `design_id` is not a `str`, or is a `str` that does not match the
      safe-slug shape `_DESIGN_ID_PATTERN` (module-level comment, below
      the imports). Neither
      can name a row that would pass the delegated call's own shape
      check, and handing either to `sqlite3` risks a worse diagnostic
      standing in for the delegated call's own typed complaint: an
      `InterfaceError` for a non-`str`, or -- for a `str` holding an
      unpaired UTF-16 surrogate, which the regex would reject but
      `sqlite3`'s UTF-8 binding cannot even encode -- a
      `UnicodeEncodeError`.
    - No row exists for it. The delegated call already raises a
      not-found error that names the actual problem ("register_strategy_
      design must run first"); a binding refusal here would report a
      campaign disagreement that does not exist.

    A `sqlite3.DatabaseError` from the lookup is deliberately NOT caught
    -- both adapter modules already wrap every handler in
    `_map_database_error()`, so it lands in the same structured envelope
    as any other database failure rather than being silently swallowed
    into a pass."""
    if not isinstance(design_id, str) or not _DESIGN_ID_PATTERN.fullmatch(design_id):
        return
    record = StrategyDesignRepository(conn).get(design_id)
    if record is None:
        return
    campaign.require_design_campaign(design_id, record.campaign_id)
