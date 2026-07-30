"""Tests for the terminal registry (PR3, Phase 3).

Covers spec `terminal-registry` scenarios: valid 4-terminal load,
non-installed path tolerated (`installed=False`), unknown mode
rejected, missing required field rejected, and credential fields
rejected.

`TestCredentialFieldsRejected` is the mandatory RED test (task 3.5): it
was written before the credential-rejection validator existed in
`rtb.registry.models.TerminalConfig` and failed at that point (no
error raised for a `password`/`login`/`server` field); it now passes
against the implementation in `models.py` (task 3.7).
"""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml
from pydantic import ValidationError

from rtb.registry.loader import (
    DuplicateRegistryKeyError,
    DuplicateTerminalIdError,
    DuplicateTerminalPathError,
    TerminalRegistry,
    load_registry,
)
from rtb.registry.models import Mode, TerminalConfig


def _write_config(tmp_path: Path, data: dict) -> Path:
    config_path = tmp_path / "terminals.yaml"
    config_path.write_text(yaml.safe_dump(data), encoding="utf-8")
    return config_path


def _valid_entries(*, extra_path: str | None = None) -> list[dict]:
    return [
        {
            "id": "research_01",
            "path": extra_path or "C:/MT5/research_01/terminal64.exe",
            "mode": "research",
        },
        {"id": "research_02", "path": "C:/MT5/research_02/terminal64.exe", "mode": "research"},
        {
            "id": "darwinex_demo",
            "path": "C:/MT5/darwinex_demo/terminal64.exe",
            "mode": "audit_readonly",
        },
        {
            "id": "darwinex_real",
            "path": "C:/MT5/darwinex_real/terminal64.exe",
            "mode": "audit_readonly",
        },
    ]


class TestLoadAllFourTerminals:
    """Spec scenario: Load all four terminals with correct modes."""

    def test_loads_four_terminals_with_correct_modes(self, tmp_path: Path) -> None:
        config_path = _write_config(tmp_path, {"terminals": _valid_entries()})

        registry = load_registry(config_path)

        assert len(registry) == 4
        assert registry.get("research_01").mode is Mode.RESEARCH
        assert registry.get("research_02").mode is Mode.RESEARCH
        assert registry.get("darwinex_demo").mode is Mode.AUDIT_READONLY
        assert registry.get("darwinex_real").mode is Mode.AUDIT_READONLY

    def test_real_config_terminals_yaml_loads(self) -> None:
        """The actual `config/terminals.yaml` shipped in the repo must load."""
        repo_config = Path(__file__).resolve().parents[2] / "config" / "terminals.yaml"

        registry = load_registry(repo_config)

        ids = {terminal.id for terminal in registry}
        assert ids == {"research_01", "research_02", "darwinex_demo", "darwinex_real"}


class TestNonInstalledPathTolerated:
    """Spec scenario: Path not present on disk still loads."""

    def test_missing_filesystem_path_loads_with_installed_false(self, tmp_path: Path) -> None:
        missing_path = "C:/definitely/not/a/real/path/terminal64.exe"
        entries = _valid_entries(extra_path=missing_path)
        config_path = _write_config(tmp_path, {"terminals": entries})

        registry = load_registry(config_path)

        research_01 = registry.get("research_01")
        assert research_01.path == missing_path
        assert research_01.installed is False

    def test_present_filesystem_path_loads_with_installed_true(self, tmp_path: Path) -> None:
        real_dir = tmp_path / "installed_terminal"
        real_dir.mkdir()
        entries = _valid_entries(extra_path=str(real_dir))
        config_path = _write_config(tmp_path, {"terminals": entries})

        registry = load_registry(config_path)

        assert registry.get("research_01").installed is True


class TestUnknownModeRejected:
    """Spec scenario: Unknown mode rejected."""

    def test_unrecognized_mode_raises_validation_error(self, tmp_path: Path) -> None:
        entries = _valid_entries()
        entries[0]["mode"] = "live"
        config_path = _write_config(tmp_path, {"terminals": entries})

        with pytest.raises(ValidationError):
            load_registry(config_path)


class TestMissingRequiredFieldRejected:
    """Spec scenario: Missing required field rejected."""

    def test_missing_id_raises_validation_error(self, tmp_path: Path) -> None:
        entries = _valid_entries()
        del entries[0]["id"]
        config_path = _write_config(tmp_path, {"terminals": entries})

        with pytest.raises(ValidationError):
            load_registry(config_path)

    def test_missing_mode_raises_validation_error(self, tmp_path: Path) -> None:
        entries = _valid_entries()
        del entries[0]["mode"]
        config_path = _write_config(tmp_path, {"terminals": entries})

        with pytest.raises(ValidationError):
            load_registry(config_path)


class TestDuplicateTerminalIdRejected:
    """C1: two entries sharing an `id` must fail closed, not silently
    last-writer-win. `get(id)` and iteration would otherwise disagree on
    which terminal that id refers to."""

    def test_duplicate_id_raises(self, tmp_path: Path) -> None:
        entries = _valid_entries()
        entries[1]["id"] = entries[0]["id"]  # research_02 now collides with research_01
        config_path = _write_config(tmp_path, {"terminals": entries})

        with pytest.raises(DuplicateTerminalIdError):
            load_registry(config_path)


class TestDuplicateYamlKeyRejected:
    """Bugfix (`jd-fix-round-5`, FIX-3, hardening): plain `yaml.safe_load`
    resolves duplicate mapping keys last-writer-wins BEFORE this
    module's own validation ever runs, so a duplicated top-level key or
    a duplicated key WITHIN one terminal entry loaded silently.
    `DuplicateTerminalIdError` only catches two DISTINCT list entries
    sharing an `id` VALUE -- neither of these is that; both are the
    SAME mapping key appearing twice in ONE mapping node, caught by
    `_assert_unique_scalar_keys()` over the composed node tree instead."""

    def _write_raw(self, tmp_path: Path, text: str) -> Path:
        config_path = tmp_path / "terminals.yaml"
        config_path.write_text(text, encoding="utf-8")
        return config_path

    def test_duplicate_top_level_key_raises(self, tmp_path: Path) -> None:
        config_path = self._write_raw(
            tmp_path,
            "terminals: []\nterminals: []\n",
        )

        with pytest.raises(DuplicateRegistryKeyError, match="terminals"):
            load_registry(config_path)

    def test_duplicate_key_within_one_terminal_entry_raises(self, tmp_path: Path) -> None:
        config_path = self._write_raw(
            tmp_path,
            "terminals:\n"
            "  - id: research_01\n"
            "    id: research_01_duplicate\n"
            "    path: C:/MT5/research_01/terminal64.exe\n"
            "    mode: research\n",
        )

        with pytest.raises(DuplicateRegistryKeyError, match="id"):
            load_registry(config_path)


class TestYamlMergeKeysAndComplexKeys:
    """Bugfix (`jd-fix-round-6`, R2-1 -- a REAL regression the original
    `jd-fix-round-5` FIX-3 introduced, empirically proven against the
    real loader): the first duplicate-key guard pre-constructed and
    pre-hashed EVERY key node before construction -- which broke a
    merge-key document plain `yaml.safe_load` supported before
    (`ConstructorError: could not determine a constructor for the tag
    'tag:yaml.org,2002:merge'`), and turned a complex/unhashable key
    into a bare, undocumented `TypeError` instead of PyYAML's own
    documented `ConstructorError`. Both are fixed: a legitimate merge
    document loads and resolves inherited fields, and a complex key
    surfaces as a `yaml.YAMLError`.

    Bugfix (`jd-fix-round-7`, R2-6 -- a REAL hole the R2-1 merge support
    opened, empirically proven): PyYAML's `flatten_mapping()` splices a
    merge anchor's raw key/value pairs into the host node WITHOUT routing
    the anchor's own mapping through the (former) `construct_mapping()`
    guard, so a literal duplicate key inside an inline merge anchor
    (`<<: &base {mode: a, mode: b}`) silently collapsed last-writer-wins.
    Fixed by moving duplicate detection to a recursive scan over the
    COMPOSED node tree (`_assert_unique_scalar_keys()`), which visits
    merge-anchor value nodes too."""

    def _write_raw(self, tmp_path: Path, text: str) -> Path:
        config_path = tmp_path / "terminals.yaml"
        config_path.write_text(text, encoding="utf-8")
        return config_path

    def test_merge_key_document_loads_and_resolves_inherited_fields(
        self, tmp_path: Path
    ) -> None:
        """A second terminal entry using `<<: *base` inherits `mode`
        from the first (anchored) entry, overriding `id` and `path` --
        proving merge keys are fully supported, not merely "does not
        crash".

        The second entry overrides `path` (change
        `audit-queue-hardening`). Inheriting it too would name ONE
        physical install under two ids, which the registry now refuses
        outright: a single terminal reachable through two entries can
        serve two ROLES at once. Merge-key support is still exactly what
        is under test -- `mode` is inherited and asserted below, and a
        loader that refused merge-key documents would still fail here."""
        config_path = self._write_raw(
            tmp_path,
            "terminals:\n"
            "  - &base\n"
            "    id: research_01\n"
            "    path: C:/MT5/research_01/terminal64.exe\n"
            "    mode: research\n"
            "  - <<: *base\n"
            "    id: research_02\n"
            "    path: C:/MT5/research_02/terminal64.exe\n",
        )

        registry = load_registry(config_path)

        assert len(registry) == 2
        merged = registry.get("research_02")
        base = registry.get("research_01")
        assert merged.mode == base.mode
        assert merged.path != base.path

    def test_complex_unhashable_key_raises_yaml_error_not_bare_type_error(
        self, tmp_path: Path
    ) -> None:
        """A genuinely unhashable mapping key (`? [a, b]`, a sequence
        key) must surface as PyYAML's own documented `yaml.YAMLError`
        (a `ConstructorError`) -- never a bare, undocumented
        `TypeError`, and never `DuplicateRegistryKeyError` (this is not
        a duplicate-key case at all)."""
        config_path = self._write_raw(
            tmp_path,
            "terminals:\n"
            "  - id: research_01\n"
            "    path: C:/MT5/research_01/terminal64.exe\n"
            "    mode: research\n"
            "    ? [a, b]\n"
            "    : complex_value\n",
        )

        with pytest.raises(yaml.YAMLError):
            load_registry(config_path)

    def test_duplicate_key_inside_inline_merge_anchor_raises(self, tmp_path: Path) -> None:
        """R2-6: a literal duplicate scalar key WITHIN an inline merge
        anchor's own mapping (`<<: &base {mode: research, mode:
        audit_readonly}`) must still raise `DuplicateRegistryKeyError`.
        Before the composed-node-tree scan, `flatten_mapping()` spliced
        the anchor's raw pairs into the host entry without ever
        dedup-checking the anchor itself, so this collapsed silently
        last-writer-wins (`mode` -> `audit_readonly`)."""
        config_path = self._write_raw(
            tmp_path,
            "terminals:\n"
            "  - <<: &base\n"
            "      id: research_01\n"
            "      mode: research\n"
            "      mode: audit_readonly\n"
            "    path: C:/MT5/research_01/terminal64.exe\n",
        )

        with pytest.raises(DuplicateRegistryKeyError, match="mode"):
            load_registry(config_path)

    def test_duplicate_top_level_key_hidden_in_root_merge_anchor_raises(
        self, tmp_path: Path
    ) -> None:
        """R2-6: a duplicate top-level key hidden inside a document-root
        merge anchor must also raise, not collapse silently -- the same
        escape path as the inline-entry case but at document scope."""
        config_path = self._write_raw(
            tmp_path,
            "<<: &root\n"
            "  terminals:\n"
            "    - {id: a, path: C:/MT5/a/terminal64.exe, mode: research}\n"
            "  terminals:\n"
            "    - {id: b, path: C:/MT5/b/terminal64.exe, mode: audit_readonly}\n",
        )

        with pytest.raises(DuplicateRegistryKeyError, match="terminals"):
            load_registry(config_path)


class TestMalformedShapeRaisesValidationError:
    """C3: malformed document shapes must raise the single documented
    error type (`pydantic.ValidationError`), not a raw
    `ValueError`/`TypeError`/`AttributeError` leaking from ad-hoc dict
    access."""

    def _write_raw(self, tmp_path: Path, text: str) -> Path:
        config_path = tmp_path / "terminals.yaml"
        config_path.write_text(text, encoding="utf-8")
        return config_path

    def test_non_mapping_document_raises_validation_error(self, tmp_path: Path) -> None:
        config_path = self._write_raw(tmp_path, "- just\n- a\n- list\n")
        with pytest.raises(ValidationError):
            load_registry(config_path)

    def test_scalar_list_entry_raises_validation_error(self, tmp_path: Path) -> None:
        config_path = _write_config(tmp_path, {"terminals": ["just_a_scalar_string"]})
        with pytest.raises(ValidationError):
            load_registry(config_path)

    def test_non_string_path_raises_validation_error(self, tmp_path: Path) -> None:
        entries = _valid_entries()
        entries[0]["path"] = 12345  # path must be a string
        config_path = _write_config(tmp_path, {"terminals": entries})
        with pytest.raises(ValidationError):
            load_registry(config_path)

    @pytest.mark.parametrize("scalar", ["false", "0", '""'])
    def test_present_falsy_scalar_terminals_raises_validation_error(
        self, tmp_path: Path, scalar: str
    ) -> None:
        """R2-1: a present-but-FALSY scalar `terminals` value must raise,
        not be silently coerced into a valid empty registry via
        `... or []`."""
        config_path = self._write_raw(tmp_path, f"terminals: {scalar}\n")
        with pytest.raises(ValidationError):
            load_registry(config_path)

    def test_empty_mapping_document_loads_empty_registry(self, tmp_path: Path) -> None:
        """An empty mapping (terminals key absent) still loads an empty
        registry — only a PRESENT falsy scalar is rejected."""
        config_path = self._write_raw(tmp_path, "{}\n")
        registry = load_registry(config_path)
        assert len(registry) == 0

    def test_null_terminals_loads_empty_registry(self, tmp_path: Path) -> None:
        config_path = self._write_raw(tmp_path, "terminals:\n")
        registry = load_registry(config_path)
        assert len(registry) == 0

    def test_unknown_top_level_key_raises_validation_error(self, tmp_path: Path) -> None:
        """R2-2: a misspelled top-level key (`Terminals:`) must raise,
        not load as a silently-empty registry."""
        config_path = _write_config(
            tmp_path, {"Terminals": _valid_entries()}  # capital T typo
        )
        with pytest.raises(ValidationError):
            load_registry(config_path)


class TestCredentialFieldsRejected:
    """Mandatory RED test (task 3.5): any credential field in a terminal
    config entry MUST be rejected with a clear error — never silently
    accepted or ignored."""

    @pytest.mark.parametrize("field_name", ["password", "login", "server", "secret", "token"])
    def test_credential_field_raises_validation_error(
        self, tmp_path: Path, field_name: str
    ) -> None:
        entries = _valid_entries()
        entries[0][field_name] = "should-never-be-here"
        config_path = _write_config(tmp_path, {"terminals": entries})

        with pytest.raises(ValidationError, match="credential"):
            load_registry(config_path)

    def test_credential_field_error_names_the_offending_field(self, tmp_path: Path) -> None:
        entries = _valid_entries()
        entries[0]["password"] = "hunter2"
        config_path = _write_config(tmp_path, {"terminals": entries})

        with pytest.raises(ValidationError, match="password"):
            load_registry(config_path)


class TestDuplicateTerminalPathIsRefused:
    """Change `audit-queue-hardening`.

    A unique `id` was the only uniqueness the registry enforced, so one
    physical install could be registered twice. The dangerous shape is
    two entries with DIFFERENT modes: each passes its own mode check in
    isolation, so no mode check anywhere can catch the collision, and
    the same terminal ends up driven by System A while System B reads
    accounts from it -- defeating the physical research/demo separation
    the architecture rests on.
    """

    def test_two_entries_naming_one_install_are_refused(self) -> None:
        with pytest.raises(DuplicateTerminalPathError, match="research_01"):
            TerminalRegistry(
                [
                    TerminalConfig(
                        id="research_01",
                        path="C:/MT5/Research-01/terminal64.exe",
                        mode=Mode.RESEARCH,
                        installed=True,
                    ),
                    TerminalConfig(
                        id="research_01_again",
                        path="C:/MT5/Research-01/terminal64.exe",
                        mode=Mode.RESEARCH,
                        installed=True,
                    ),
                ]
            )

    def test_the_cross_mode_collision_is_refused(self) -> None:
        """The one that matters: each entry is individually valid, and
        only their coexistence is the fault."""
        with pytest.raises(DuplicateTerminalPathError):
            TerminalRegistry(
                [
                    TerminalConfig(
                        id="research_01",
                        path="C:/MT5/Research-01/terminal64.exe",
                        mode=Mode.RESEARCH,
                        installed=True,
                    ),
                    TerminalConfig(
                        id="audit_of_the_same_box",
                        path="C:/MT5/Research-01/terminal64.exe",
                        mode=Mode.AUDIT_READONLY,
                        installed=True,
                    ),
                ]
            )

    def test_case_and_separator_variants_are_the_same_install(self) -> None:
        """Windows paths are case-insensitive and accept either
        separator, so a collision must not be evadable by spelling."""
        with pytest.raises(DuplicateTerminalPathError):
            TerminalRegistry(
                [
                    TerminalConfig(
                        id="research_01",
                        path="C:/MT5/Research-01/terminal64.exe",
                        mode=Mode.RESEARCH,
                        installed=True,
                    ),
                    TerminalConfig(
                        id="research_01_spelled_differently",
                        path=r"c:\MT5\research-01\terminal64.exe",
                        mode=Mode.RESEARCH,
                        installed=True,
                    ),
                ]
            )

    def test_distinct_installs_are_still_accepted(self) -> None:
        """The discrimination half. A check that refused every registry
        would pass the tests above while being a total outage -- and the
        shipped `config/terminals.yaml` has four distinct entries."""
        registry = TerminalRegistry(
            [
                TerminalConfig(
                    id="research_01",
                    path="C:/MT5/Research-01/terminal64.exe",
                    mode=Mode.RESEARCH,
                    installed=True,
                ),
                TerminalConfig(
                    id="research_02",
                    path="C:/MT5/Research-02/terminal64.exe",
                    mode=Mode.RESEARCH,
                    installed=True,
                ),
                TerminalConfig(
                    id="darwinex_demo",
                    path="C:/MT5/Darwinex-Demo/terminal64.exe",
                    mode=Mode.AUDIT_READONLY,
                    installed=True,
                ),
            ]
        )
        assert len(registry) == 3

    def test_the_shipped_registry_still_loads(self, tmp_path: Path) -> None:
        """The check must not refuse the real deployment it ships with."""
        from pathlib import Path as _Path

        shipped = _Path(__file__).resolve().parents[2] / "config" / "terminals.yaml"
        assert load_registry(shipped) is not None
