"""Terminal registry loader.

Parses and validates `config/terminals.yaml` (or an equivalent file)
into `TerminalConfig` objects. Schema and mode are validated strictly —
fail closed, see `registry/models.py`. The declared `path` is NOT
required to exist on this machine: a declared-but-not-installed
terminal still loads successfully, marked `installed=False`, rather
than failing the whole registry (design's "Registry paths" decision;
spec `terminal-registry`, requirement "Registry Tolerates Non-Installed
Terminal Paths").
"""

from __future__ import annotations

import os
from pathlib import Path

import yaml
from pydantic import BaseModel, ConfigDict

from rtb.registry.models import TerminalConfig

__all__ = [
    "DuplicateRegistryKeyError",
    "DuplicateTerminalIdError",
    "DuplicateTerminalPathError",
    "TerminalRegistry",
    "load_registry",
]


class DuplicateTerminalPathError(ValueError):
    """Two registry entries name the SAME physical terminal install.

    Change `audit-queue-hardening`. Only duplicate IDs were refused
    before, so one install could be registered twice under different
    ids -- and, worse, under different MODES. A `research` entry and an
    `audit_readonly` entry pointing at the same executable each pass
    their own mode check, so the same terminal would be compiled and
    backtested against by System A while System B connected to it for
    account reads.

    That defeats the physical separation the architecture rests on
    (`docs/ARCHITECTURE.md`: research terminals under `C:/MT5/Research-*`,
    demo/real under `C:/MT5/Darwinex-*`). The mode checks cannot catch
    it: each entry is individually well-formed, and the collision only
    exists between them.

    Compared on a CASEFOLDED, `normpath`-canonicalized path, because
    Windows paths are case-insensitive and `C:/MT5/Research-01/..` names
    the same file as `c:\mt5esearch-01\..`.
    """


class DuplicateTerminalIdError(ValueError):
    """Raised when two terminal entries share the same `id`.

    Fail-closed (mirrors the registry's other strict-validation
    decisions): silently last-writer-wins would let one entry shadow
    another with the SAME id — `get(id)` and iteration would disagree on
    which terminal that id refers to. Reject the ambiguity at load time
    instead of resolving it arbitrarily."""


class DuplicateRegistryKeyError(ValueError):
    """Raised when the SAME scalar mapping key appears twice in one YAML
    mapping node anywhere in the registry document (a duplicated
    top-level key, e.g. two `terminals:` blocks, or a duplicated key
    WITHIN one terminal entry, e.g. two `id:` lines under the same `-`
    list item) -- INCLUDING a duplicate hidden inside a YAML merge
    anchor's own mapping.

    Bugfix (`jd-fix-round-5`, FIX-3, hardening): plain `yaml.safe_load`
    resolves duplicate mapping keys last-writer-wins BEFORE this
    module's own validation ever runs -- the last value silently wins
    and every earlier one is dropped with no error. This is a distinct
    ambiguity from `DuplicateTerminalIdError` above, which only catches
    two DISTINCT list entries sharing an `id` value; a duplicate key
    inside a SINGLE mapping node (top-level or nested) never reaches
    that check at all, because pydantic only ever sees the one
    surviving value. Fail closed here instead, at parse time, via
    `_assert_unique_scalar_keys()` below.

    Bugfix (`jd-fix-round-6`, R2-1): a YAML merge key (`<<: *anchor`) is
    NOT treated as a duplicate here, even when repeated or combined with
    a genuine key. A genuinely complex/unhashable mapping key (e.g.
    `? [a, b]`) is also NOT raised as `DuplicateRegistryKeyError` -- it
    surfaces instead as PyYAML's own documented `yaml.YAMLError` (a
    `ConstructorError`).

    Bugfix (`jd-fix-round-7`, R2-6, a REAL hole the `jd-fix-round-6`
    R2-1 merge-key support opened): duplicate detection used to run
    inside a `construct_mapping()` override, but PyYAML's
    `flatten_mapping()` splices a merge anchor's raw key/value pairs
    into the host node WITHOUT routing the anchor's OWN mapping through
    `construct_mapping()`, so a literal duplicate key inside an inline
    merge anchor (`<<: &base {mode: research, mode: audit_readonly}`)
    silently collapsed last-writer-wins. Detection now runs over the
    COMPOSED node tree instead (`_assert_unique_scalar_keys()`), which
    visits every mapping node -- including merge-anchor value nodes --
    regardless of how PyYAML later resolves the merge."""


_MERGE_KEY_TAG = "tag:yaml.org,2002:merge"


def _assert_unique_scalar_keys(node: yaml.Node, _visited: set[int] | None = None) -> None:
    """Recursively verify that no mapping node in the COMPOSED YAML node
    tree has the same scalar key twice, raising `DuplicateRegistryKeyError`
    on the first collision.

    Runs on the node tree from `yaml.compose()` -- BEFORE construction --
    rather than inside a loader's `construct_mapping()`. That placement
    is deliberate (`jd-fix-round-7`, R2-6): PyYAML's `flatten_mapping()`
    resolves a `<<: *anchor` merge by splicing the anchor's raw
    (key, value) node pairs directly into the host mapping, so the
    anchor's OWN mapping is never handed to `construct_mapping()` and a
    duplicate key literally written inside an inline merge anchor would
    otherwise escape every check. Walking the composed node tree instead
    visits every `MappingNode` -- host mappings, nested list-item
    mappings, AND merge-anchor value nodes -- uniformly.

    Duplicate keys are compared by raw scalar text (`ScalarNode.value`),
    which is exactly right for a registry whose keys are all plain
    strings (`id`/`path`/`mode`/`terminals`). The structural merge key
    (`<<`) is never itself dedup-checked (a mapping may legitimately
    carry one), but its value node IS descended into. A non-scalar
    (complex/unhashable) key is left for `yaml.safe_load()` to reject
    with its own documented `ConstructorError`. `_visited` guards against
    re-scanning a shared anchor node (and against a self-referential
    anchor recursing forever)."""
    if _visited is None:
        _visited = set()
    if id(node) in _visited:
        return
    _visited.add(id(node))

    if isinstance(node, yaml.MappingNode):
        seen: set[str] = set()
        for key_node, value_node in node.value:
            if isinstance(key_node, yaml.ScalarNode) and key_node.tag != _MERGE_KEY_TAG:
                key = key_node.value
                if key in seen:
                    raise DuplicateRegistryKeyError(
                        f"duplicate key {key!r} at line {key_node.start_mark.line + 1} "
                        "in the registry document; yaml.safe_load would otherwise "
                        "resolve this last-writer-wins and silently drop the "
                        "earlier value -- refusing to guess which one was intended."
                    )
                seen.add(key)
            _assert_unique_scalar_keys(key_node, _visited)
            _assert_unique_scalar_keys(value_node, _visited)
    elif isinstance(node, yaml.SequenceNode):
        for item_node in node.value:
            _assert_unique_scalar_keys(item_node, _visited)


class _RegistryFile(BaseModel):
    """Schema shell for the parsed registry document.

    Validating through this pydantic model makes malformed shapes — a
    non-mapping document, a scalar `terminals` value, a scalar list
    entry, or a non-string `path` — raise a single documented type,
    `pydantic.ValidationError`, instead of leaking a raw
    `AttributeError`/`TypeError`/`ValueError` from ad-hoc dict access.

    `extra="forbid"` rejects any unknown top-level key (e.g. a
    misspelled `Terminals:`/`terminal:`), which would otherwise load as
    a silently-empty registry — fail closed instead."""

    model_config = ConfigDict(extra="forbid")

    terminals: list[TerminalConfig] = []


class TerminalRegistry:
    """An immutable, id-keyed collection of validated terminal entries."""

    def __init__(self, terminals: list[TerminalConfig]) -> None:
        self._terminals = tuple(terminals)
        seen: set[str] = set()
        duplicates: list[str] = []
        for terminal in self._terminals:
            if terminal.id in seen and terminal.id not in duplicates:
                duplicates.append(terminal.id)
            seen.add(terminal.id)
        if duplicates:
            raise DuplicateTerminalIdError(
                f"Duplicate terminal id(s) {sorted(duplicates)} in the registry; "
                "each terminal id must be unique — refusing to let one entry "
                "silently shadow another with the same id."
            )
        # Change `audit-queue-hardening`: the same check for PATHS. A
        # unique id is not enough -- two ids may name one install, and if
        # their modes differ the same physical terminal serves both
        # systems at once.
        by_path: dict[str, list[str]] = {}
        for terminal in self._terminals:
            key = os.path.normpath(terminal.path).replace("\\", "/").casefold()
            by_path.setdefault(key, []).append(terminal.id)
        collisions = {path: ids for path, ids in by_path.items() if len(ids) > 1}
        if collisions:
            detail = "; ".join(
                f"{path!r} is named by {sorted(ids)}" for path, ids in sorted(collisions.items())
            )
            raise DuplicateTerminalPathError(
                f"Duplicate terminal path(s) in the registry: {detail}. Each entry "
                "must name a DISTINCT install -- two entries pointing at one "
                "terminal would let it serve both roles at once (a research "
                "entry driven by System A and an audit_readonly entry read by "
                "System B are individually valid, so no mode check can catch "
                "the collision), defeating the physical separation between "
                "research and demo/real terminals."
            )

        self._by_id = {terminal.id: terminal for terminal in self._terminals}

    def __iter__(self):
        return iter(self._terminals)

    def __len__(self) -> int:
        return len(self._terminals)

    def get(self, terminal_id: str) -> TerminalConfig:
        """Look up one terminal by id. Raises `KeyError` if unknown."""
        return self._by_id[terminal_id]

    @property
    def terminals(self) -> tuple[TerminalConfig, ...]:
        return self._terminals


def _with_derived_installed(entry: object) -> object:
    """Derive each entry's `installed` flag from filesystem presence of
    its declared `path`.

    Malformed entries (non-mapping, or a non-string `path`) are returned
    unchanged so `_RegistryFile` rejects them with a uniform
    `pydantic.ValidationError` rather than this helper raising a raw
    `AttributeError`/`TypeError` first. `installed` is always derived
    here, never trusted from the file itself."""
    if not isinstance(entry, dict):
        return entry
    entry = dict(entry)  # avoid mutating the parsed YAML structure in place
    declared_path = entry.get("path")
    entry["installed"] = (
        isinstance(declared_path, str)
        and bool(declared_path)
        and Path(declared_path).exists()
    )
    return entry


def load_registry(path: str | Path) -> TerminalRegistry:
    """Load and validate the terminal registry config at `path`.

    Raises `pydantic.ValidationError` for any schema violation: an
    unknown `mode`, a missing required field, a rejected credential
    field, or a malformed shape (a non-mapping document, a scalar
    `terminals` value, a scalar list entry, or a non-string `path`).
    Raises `DuplicateTerminalIdError` if two entries share an `id`.
    Raises `DuplicateRegistryKeyError` (`jd-fix-round-5`, FIX-3) if the
    SAME scalar key appears twice in one YAML mapping node -- a
    duplicated top-level key, a duplicated key within one terminal entry
    (e.g. two `id:` lines under the same list item), or a duplicate key
    hidden inside a YAML merge anchor (`jd-fix-round-7`, R2-6) -- caught
    over the composed node tree, before last-writer-wins collapse would
    otherwise hide it from every check below. A YAML merge key
    (`<<: *anchor`) is fully supported and never treated as a duplicate,
    exactly like plain `yaml.safe_load` (`jd-fix-round-6`, R2-1). A
    genuinely complex/unhashable mapping key (e.g. `? [a, b]`) surfaces
    as PyYAML's own `yaml.YAMLError` (a `ConstructorError`), not
    `DuplicateRegistryKeyError` and not this function's
    `pydantic.ValidationError`. Never treats a declared terminal's own
    `path` being absent from this machine's filesystem as a load-time
    error — that presence is recorded as each entry's `installed` flag
    instead.
    """
    text = Path(path).read_text(encoding="utf-8")
    # Duplicate-key detection runs over the COMPOSED node tree (before
    # construction) so it sees duplicates inside merge anchors too -- see
    # `_assert_unique_scalar_keys()`. `compose()` and `safe_load()` parse
    # the same text; a parse-level error surfaces identically from either.
    composed = yaml.compose(text, Loader=yaml.SafeLoader)
    if composed is not None:
        _assert_unique_scalar_keys(composed)
    parsed = yaml.safe_load(text)
    if parsed is None:
        parsed = {}

    if not isinstance(parsed, dict):
        # Non-mapping top-level document: hand it straight to the model
        # so pydantic raises the documented ValidationError uniformly,
        # rather than a raw AttributeError from `.get`.
        payload: object = parsed
    else:
        # Only default to [] when `terminals` is ABSENT or explicitly
        # null. A present-but-falsy scalar (`terminals: false`, `0`, `""`)
        # must pass THROUGH to pydantic and raise, not be silently coerced
        # into a valid empty registry. The full parsed mapping is carried
        # through so `extra="forbid"` can reject unknown top-level keys.
        raw_entries = parsed.get("terminals")
        if raw_entries is None:
            raw_entries = []
        if isinstance(raw_entries, list):
            raw_entries = [_with_derived_installed(entry) for entry in raw_entries]
        payload = dict(parsed)
        payload["terminals"] = raw_entries

    registry_file = _RegistryFile.model_validate(payload)
    return TerminalRegistry(list(registry_file.terminals))
