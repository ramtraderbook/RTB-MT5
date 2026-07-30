"""The campaign a research-mode MCP server is BOUND to for its whole
lifetime (change `mcp-campaign-bound-window`), plus the refusal raised
when a per-call tool argument names a different one.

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

from dataclasses import dataclass

__all__ = ["BoundCampaign", "CampaignBindingError"]


class CampaignBindingError(RuntimeError):
    """A campaign-carrying tool argument does not name the campaign this
    server was launched with (`--campaign-id`). Deliberately NOT a
    subclass of `rtb.flow.errors.FlowError` or `rtb.campaign.errors.
    CampaignError`: this is a launcher/caller DISAGREEMENT detected at
    the MCP adapter boundary before any delegated call runs, not a
    domain-layer rejection, and the adapters catch it in their own
    explicit `except` clause so it can never ride an unrelated one."""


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

    def _mismatch_message(self, supplied: object) -> str:
        """The ONE wording for "you named another campaign", so the two
        checks above cannot drift apart. States the consequence, not
        just the mismatch: the operator's real fix is a relaunch, since
        the evidence window this process was started with was validated
        against THIS campaign's out-of-sample period and nothing
        else."""
        return (
            f"campaign_id {supplied!r} does not name this server's bound campaign "
            f"{self.public_id!r} (row id {self.row_id}) -- refusing. This MCP server was "
            "launched with --campaign-id, and its --from-date/--to-date evidence window "
            "was validated against that campaign's out-of-sample period ONLY; authoring or "
            "minting into a different campaign would run the design-iteration loop against "
            "a window nothing has checked against that campaign's OOS. Relaunch "
            "'python -m rtb.mcp' with --campaign-id (and an evidence window) for the "
            "campaign you intend to use."
        )
