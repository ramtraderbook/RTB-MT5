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

from rtb.registry.loader import load_registry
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
