"""Terminal registry data models.

`Mode` is the fail-closed enum for a terminal's declared operating mode
(`research` | `audit_readonly`) — it drives the permissions factory
(PR4). An unrecognized mode string raises a pydantic `ValidationError`
at load time instead of silently defaulting to a "safe" mode (design's
"Fail closed" decision; spec `terminal-registry`, requirement "Registry
Rejects Invalid Schema or Mode").

`TerminalConfig` is the validated, in-memory representation of one
terminal entry. Only `id`, `path`, `mode`, and the loader-derived
`installed` flag are permitted — any credential-shaped field (`login`,
`password`, `server`, ...) is rejected at construction time (spec
`terminal-registry`, requirement "Config Schema Excludes Credentials").
`installed` reflects filesystem presence of `path` and is always set by
`registry/loader.py`; it is never trusted verbatim from the config file
(design's "Registry paths" decision).
"""

from __future__ import annotations

from enum import StrEnum

from pydantic import BaseModel, ConfigDict, model_validator

__all__ = ["Mode", "TerminalConfig"]

# Field names that indicate a credential accidentally pasted into
# `config/terminals.yaml`. Credentials MUST come from the environment or
# a secret store, never from a registry config file (spec
# `terminal-registry`, requirement "Config Schema Excludes Credentials").
_CREDENTIAL_FIELD_NAMES = frozenset(
    {
        "login",
        "password",
        "server",
        "secret",
        "token",
        "api_key",
        "apikey",
        "credential",
        "credentials",
    }
)


class Mode(StrEnum):
    """A terminal's declared operating mode."""

    RESEARCH = "research"
    AUDIT_READONLY = "audit_readonly"


class TerminalConfig(BaseModel):
    """One validated terminal entry.

    `extra="forbid"` rejects any field beyond `id`/`path`/`mode`/
    `installed` outright. The explicit credential check below fires
    first (`mode="before"`) and gives a clear, actionable error for the
    common mistake of pasting a `login`/`password`/`server` triple into
    `config/terminals.yaml`, instead of a generic "extra field" message.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    id: str
    path: str
    mode: Mode
    installed: bool

    @model_validator(mode="before")
    @classmethod
    def _reject_credential_fields(cls, data: object) -> object:
        if isinstance(data, dict):
            found = _CREDENTIAL_FIELD_NAMES & set(data.keys())
            if found:
                raise ValueError(
                    "Terminal config must not contain credential fields "
                    f"{sorted(found)}; credentials must come from the "
                    "environment/secret store, never config/terminals.yaml."
                )
        return data
