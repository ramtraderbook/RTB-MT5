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

from rtb.registry.loader import DuplicateTerminalIdError, load_registry
from rtb.registry.models import Mode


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
