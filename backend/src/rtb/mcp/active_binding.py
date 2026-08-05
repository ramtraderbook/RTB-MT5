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
- `audit_readonly` still REFUSES every one of them, from either source.
  A file that happens to sit on disk must not silently grant a
  research-only flag to a terminal whose mode forbids it;
- the campaign's existence and the evidence window's disjointness from
  its out-of-sample period are still validated at startup, by the same
  code, against whatever was resolved. This module resolves; it does not
  approve.

Because the file is read at PROCESS START, a client that respawns the
server picks up the current binding without the operator touching
`.mcp.json` and without restarting the agent session.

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
from dataclasses import dataclass
from datetime import date
from pathlib import Path

__all__ = [
    "ACTIVE_BINDING_FILENAME",
    "ActiveBindingError",
    "default_binding_path",
    "load_active_binding",
]

ACTIVE_BINDING_FILENAME = "active-research.json"

_CONVERTERS: dict[str, object] = {
    "campaign_id": str,
    "symbol": str,
    "period": str,
    "from_date": date.fromisoformat,
    "to_date": date.fromisoformat,
    "min_trades": int,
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
