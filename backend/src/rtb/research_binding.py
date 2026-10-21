"""Where the research server's campaign binding comes from, when the
command line does not carry it.

## The problem this exists for

`python -m rtb.mcp` takes its campaign and evidence window as REQUIRED
command-line flags, and an MCP stdio server is not started by an
operator -- it is spawned by the CLIENT (Claude Code, Grok, any other
agent), which reads `.mcp.json` ONCE when the session opens and then
holds that argument vector for the session's whole life.

Three consequences, all measured on this machine rather than reasoned:

- editing `.mcp.json` does nothing to a session already open;
- killing the server does not help either -- the client respawns it from
  the CACHED spec, so the new process comes back bound to the OLD
  campaign;
- with several agent sessions open, each is bound to whatever the file
  said at ITS start, so two sessions can disagree about which campaign
  is being researched.

The operator's only remedy was to edit `.mcp.json` and restart every
agent session. That is a lot of ceremony for "I am working on the next
strategy now".

## What this changes, and what it deliberately does not

The seven research flags may now be OMITTED from the command line and
supplied by `config/active-research.json` instead. Nothing else moves:

- the flags still WIN when present, so an explicit invocation is
  unchanged and every existing `.mcp.json` keeps working;
- the refusal is unchanged in force -- a research terminal with neither
  a flag nor a file entry still exits 2 naming what is missing. What
  changed is where the value may come from, never whether it is
  required;
- `audit_readonly` still REFUSES every one of them passed EXPLICITLY,
  which is the case that rule was written for. It does NOT refuse a
  file-supplied value, and this bullet claimed otherwise ("from either
  source") until the claim was checked: `rtb.mcp.__main__._bootstrap()`
  calls `_apply_active_binding_or_exit()` only `if cfg.mode is
  Mode.RESEARCH`, so an `audit_readonly` terminal never opens the file
  and a value sitting in it is IGNORED, never judged. The "either
  source" reading is the RETIRED first version, and it broke System B
  outright -- `POST /campaigns` writes this file on every campaign
  creation, so from the first campaign onward every `audit_readonly`
  start refused seven flags nobody passed. The bullet's own worry -- a
  stray file must not silently GRANT a research-only flag to a mode that
  forbids it -- is answered by the mode scoping, not by a refusal;
- the campaign's existence and the evidence window's disjointness from
  its out-of-sample period are still validated at startup, by the same
  code, against whatever was resolved. This module resolves; it does not
  approve.

Because the file is read at PROCESS START, a client that respawns the
server picks up the current binding without the operator touching
`.mcp.json` and without restarting the agent session.

## Why this is a LEAF

It imports nothing from `rtb`, and lives beside `rtb.serialization`,
`rtb.reports_root` and `rtb.identifiers` for the same reason they do:
three packages that may not import each other all need it. `rtb.mcp`
READS the binding at startup, `rtb.api` WRITES it when the operator
activates a campaign from the shell, and `scripts/dev.py` writes it from
the command line. Putting the rule in any one of them would make the
other two either import it or copy it, and `rtb.reports_root`'s own
docstring records what copying costs: the two readers disagreed within a
day.

`binding_for_campaign()` is the derivation those writers share. It takes
the campaign's fields as PRIMITIVES rather than a row, so this module
still imports nothing -- the caller reads the row however it already
can, and there is still one rule for what a campaign's binding is.

## Why a file and not "the most recent active campaign"

Deriving the binding from the database was considered and refused. This
codebase's whole discipline is declared-never-inferred, and "the newest
ACTIVE campaign" is an inference that silently picks one when two are
active -- exactly the class of guess that `condition_scales` and
`execution.max_continuous_exposure_bars` exist to avoid. The operator
says which campaign; nothing guesses.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

__all__ = [
    "ACTIVE_BINDING_FILENAME",
    "DEFAULT_MIN_TRADES",
    "ActiveBindingError",
    "CampaignBindingError",
    "binding_for_campaign",
    "default_binding_path",
    "load_active_binding",
    "merge_into",
    "write_binding",
]

ACTIVE_BINDING_FILENAME = "active-research.json"


def _strict_int(value: object) -> int:
    """`int`, but refusing what `argparse type=int` would refuse.

    Plain `int` accepts a float and TRUNCATES it: `int(30.7)` is 30 and
    raises nothing, while argparse `type=int` on the string `"30.7"`
    exits 2. A file that silently alters a value the flag would reject is
    not "reproducing what the parser would have done to it", which is
    what the table below claims to do.
    """
    if isinstance(value, bool) or isinstance(value, float):
        raise ValueError(f"expected a whole number, got {value!r}")
    return int(value)


_CONVERTERS: dict[str, object] = {
    "campaign_id": str,
    "symbol": str,
    "period": str,
    "from_date": date.fromisoformat,
    "to_date": date.fromisoformat,
    "min_trades": _strict_int,
    "staging_root": str,
}
"""The seven fields, EACH WITH THE CONVERTER ITS FLAG DECLARES.

THIS PAIRING IS THE POINT, and a first version omitted it: argparse runs
`type=date.fromisoformat` on `--from-date` and `type=int` on
`--min-trades`, so a value taken from JSON without the same conversion
arrives as a `str` where the rest of the launcher holds a `date`. Measured
-- the server bound cleanly from the file and then died inside the
evidence-window check with `'<=' not supported between instances of 'str'
and 'datetime.date'`, three frames from anything mentioning this module.

A file is not a command line, and filling a namespace from one means
reproducing what the parser would have done to it.
"""

_FIELDS = tuple(_CONVERTERS)
"""The seven research values this file may supply.

Deliberately the SAME set as `_RESEARCH_REQUIRED_FLAGS` in
`rtb.mcp.__main__`, and a test pins the two against each other: a flag
added there and forgotten here would be required on the command line
with no way to declare it, which reads to the operator as the file
simply not working.
"""


class ActiveBindingError(Exception):
    """The binding file exists and cannot be used.

    An ERROR rather than a silent fallback to "no binding", because the
    two are different facts and the operator who wrote the file is
    entitled to hear that it was rejected. A MISSING file is not this --
    that is the ordinary state of a machine that supplies everything on
    the command line, and it returns an empty binding.
    """


@dataclass(frozen=True, slots=True)
class ActiveBinding:
    """What the file declared, with every field optional.

    OPTIONAL ONE BY ONE rather than all-or-nothing: an operator who wants
    to pin only the campaign and keep the window on the command line
    should be able to, and the merge is per-field anyway. What is
    REQUIRED is unchanged and enforced where it always was.
    """

    values: dict[str, object]
    path: Path

    def get(self, dest: str) -> object | None:
        return self.values.get(dest)


def default_binding_path(repo_root: Path) -> Path:
    return repo_root / "config" / ACTIVE_BINDING_FILENAME


def load_active_binding(path: Path) -> ActiveBinding:
    """Read `path`, or return an empty binding if it does not exist.

    REFUSES rather than ignores anything it cannot read as declared:
    unparsable JSON, a non-object document, an unknown key, a null value.
    An unknown key is the important one -- a typo'd `"campain_id"` would
    otherwise leave the server refusing to start with "requires
    --campaign-id" while the operator looks at a file that plainly names
    it.
    """
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return ActiveBinding(values={}, path=path)
    except OSError as error:
        raise ActiveBindingError(f"{path} could not be read: {error}") from error

    try:
        document = json.loads(text)
    except ValueError as error:
        raise ActiveBindingError(f"{path} is not valid JSON: {error}") from error
    if not isinstance(document, dict):
        raise ActiveBindingError(
            f"{path} must hold a JSON object mapping field names to values, "
            f"got {type(document).__name__}"
        )

    unknown = sorted(set(document) - set(_FIELDS))
    if unknown:
        raise ActiveBindingError(
            f"{path} declares unknown field(s) {', '.join(unknown)} -- "
            f"expected any of {', '.join(_FIELDS)}"
        )

    values: dict[str, object] = {}
    for field, value in document.items():
        if value is None:
            raise ActiveBindingError(
                f"{path} declares {field} as null. Omit the key entirely to "
                "leave it to the command line; null is not a value"
            )
        values[field] = value
    return ActiveBinding(values=values, path=path)


def merge_into(args: object, binding: ActiveBinding) -> tuple[str, ...]:
    """Fill every research field `args` left as `None` from `binding`.

    Returns the field names that were taken from the file, so the caller
    can say so on stderr -- a server bound from a file the operator
    forgot they wrote is exactly as confusing as one bound from a stale
    `.mcp.json`, and the whole point of this module is that the operator
    can always see what it bound to.

    THE COMMAND LINE WINS, always. An explicit flag is a statement about
    THIS invocation; the file is a standing default.
    """
    taken: list[str] = []
    for field in _FIELDS:
        if getattr(args, field, None) is not None:
            continue
        value = binding.get(field)
        if value is None:
            continue
        try:
            setattr(args, field, _CONVERTERS[field](value))
        except (TypeError, ValueError) as error:
            raise ActiveBindingError(
                f"{binding.path} declares {field}={value!r}, which the "
                f"--{field.replace('_', '-')} flag cannot accept: {error}"
            ) from error
        taken.append(field)
    return tuple(taken)


DEFAULT_MIN_TRADES = 1
"""The mechanical smoke liveness floor when nothing else declares one.

Matches the existing orchestrator smoke default: one trade is liveness
evidence, not a sufficient statistical sample or semantic verification.
Explicit caller values are preserved; existing binding files are not migrated.
Research and sample-size criteria remain independent of this technical default.
"""


class CampaignBindingError(Exception):
    """A campaign cannot be turned into a research binding."""


def binding_for_campaign(
    *,
    campaign_id: str,
    spec_json: str | None,
    train_start_utc: str | None,
    train_end_utc: str | None,
    oos_start_utc: str | None,
    staging_root: str,
    min_trades: int = DEFAULT_MIN_TRADES,
) -> dict[str, object]:
    """The binding a campaign implies, derived from what it declared.

    THE OPERATOR SHOULD NOT RETYPE WHAT THE CAMPAIGN ALREADY KNOWS. A
    first version of the command-line writer asked for `--symbol` and
    `--period` alongside the campaign id, which is asking the operator to
    repeat two values the campaign row carries -- and to get them right,
    since nothing checked them against it. Every campaign in this
    database declares both in `spec_json`.

    THE EVIDENCE WINDOW ENDS STRICTLY BEFORE `oos_start`, never merely at
    `train_end`, and a first version got exactly this wrong.

    It claimed the training period is "disjoint from the out-of-sample by
    construction". It is NOT. `CampaignRepository._validate_window`
    explicitly ALLOWS `train_end_utc == oos_start_utc` and calls it "this
    codebase own standard campaign shape" -- so for the ordinary
    adjacent campaign the derived `to_date` landed on the FIRST
    out-of-sample day, `_validate_evidence_window_or_exit` refused it,
    and `POST /campaigns` had already reported `activated: true`. The
    operator would have been told activation succeeded and then watched
    the next server start exit 2. Measured, not reasoned.

    The clamp is `min(train_end, oos_start - 1 day)`, which is the SAME
    rule `rtb.orchestrator.driver._in_sample_upper_bound()` already
    applies for the same reason -- its own docstring records that passing
    `train_end` straight through "bled one day into OOS territory" and
    wedged candidates permanently. Two places, deliberately not shared:
    that one takes a `Campaign` row and this module imports nothing from
    `rtb`. The rule is restated with its provenance rather than
    re-derived.

    REFUSES rather than guesses when the campaign does not declare what
    it must. A binding invented for a campaign that named no symbol would
    send the smoke and diagnostic adapters at whatever this function
    picked.
    """
    try:
        spec = json.loads(spec_json) if spec_json else {}
    except ValueError as error:
        raise CampaignBindingError(
            f"campaign {campaign_id} has an unreadable spec_json: {error}"
        ) from error
    if not isinstance(spec, dict):
        spec = {}

    symbol = spec.get("symbol")
    # `timeframe` is what the spec calls it; `period` is what the MCP
    # flag calls it. Both spellings are accepted rather than one being
    # declared correct, because the campaigns already on disk use
    # `timeframe` and renaming a write-once row is not possible.
    period = spec.get("timeframe") or spec.get("period")

    missing = [
        name
        for name, value in (
            ("symbol", symbol),
            ("timeframe", period),
            ("train_start_utc", train_start_utc),
            ("train_end_utc", train_end_utc),
            ("oos_start_utc", oos_start_utc),
        )
        if not value
    ]
    if missing:
        raise CampaignBindingError(
            f"campaign {campaign_id} declares no {', '.join(missing)}, so its "
            "research binding cannot be derived -- supply the value explicitly"
        )

    try:
        start = date.fromisoformat(str(train_start_utc)[:10])
        train_end = date.fromisoformat(str(train_end_utc)[:10])
        oos_start = date.fromisoformat(str(oos_start_utc)[:10])
    except ValueError as error:
        # SLICED AND THEN PARSED, and the parse is what matters. A bare
        # `[:10]` on a basic-format timestamp (`20200101T000000Z`, which
        # `_parse_utc_calendar_date` accepts, so such a campaign is
        # storable) yields `20200101T0` -- which the launcher's
        # `--from-date` refuses. Parsing here means such a value is
        # refused HERE, where the operator is looking, instead of being
        # written into a binding the next server start rejects.
        #
        # RESIDUAL, disclosed: a campaign stored with basic-format
        # boundaries therefore cannot be auto-activated at all. Refusing
        # is the fail-closed direction and nothing on this machine has
        # such a campaign, but "activation is unavailable for that shape"
        # is the honest statement rather than "every campaign
        # activates".
        raise CampaignBindingError(
            f"campaign {campaign_id} has an unparsable window boundary: {error}"
        ) from error

    last_evidence_day = min(train_end, oos_start - timedelta(days=1))
    if last_evidence_day < start:
        raise CampaignBindingError(
            f"campaign {campaign_id} leaves no evidence window before its "
            f"out-of-sample period starts on {oos_start.isoformat()}"
        )

    return {
        "campaign_id": campaign_id,
        "symbol": str(symbol),
        "period": str(period),
        "from_date": start.isoformat(),
        "to_date": last_evidence_day.isoformat(),
        "min_trades": int(min_trades),
        "staging_root": staging_root,
    }


def write_binding(path: Path, values: dict[str, object]) -> None:
    """Write `values` as the active binding, atomically.

    VIA A TEMPORARY FILE AND A REPLACE, because `rtb.mcp` reads this at
    process start and an agent client can respawn its server at any
    moment -- including the moment between a truncate and a write. A
    half-written file would refuse at startup as invalid JSON, which is
    at least loud, but the operator would be looking at a button they
    just pressed rather than at a server log.

    Validated by round-tripping it through BOTH halves of the read path
    -- `load_active_binding` AND the per-field converters `merge_into`
    applies. A first version checked only the first half, which
    validates keys and nulls and no VALUE: it would happily write
    `from_date: "20200101T0"` or `min_trades: "thirty"`, and the launcher
    would refuse them at the next start while the writer reported
    success. A writer that can produce a binding its own reader rejects
    is a writer nobody can trust.

    THE TEMPORARY NAME IS UNIQUE PER WRITE. A fixed `<name>.tmp` is
    shared by every concurrent writer -- and `POST /campaigns` is a
    synchronous FastAPI handler, so two requests really do run on two OS
    threads -- which lets one writer round-trip read another half-written
    bytes. It is removed on EVERY failure, so a failed activation leaves
    no litter beside the file the server reads.
    """
    parent_existed = path.parent.exists()
    path.parent.mkdir(parents=True, exist_ok=True)
    document = json.dumps(values, indent=2, sort_keys=True) + chr(10)
    temporary = path.with_name(f"{path.name}.{os.getpid()}.{uuid4().hex}.tmp")
    try:
        temporary.write_text(document, encoding="utf-8")
        merge_into(
            SimpleNamespace(**dict.fromkeys(_FIELDS)), load_active_binding(temporary)
        )
        temporary.replace(path)
    except BaseException:
        temporary.unlink(missing_ok=True)
        if not parent_existed:
            try:
                path.parent.rmdir()
            except OSError:
                pass
        raise
