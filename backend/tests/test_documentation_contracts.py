"""Lightweight contracts for safety-relevant documentation claims."""

from __future__ import annotations

from pathlib import Path

_REPOSITORY_ROOT = Path(__file__).resolve().parents[2]


def test_audit_history_limitation_distinguishes_reconstructed_from_unavailable() -> None:
    architecture = (_REPOSITORY_ROOT / "docs" / "ARCHITECTURE.md").read_text(
        encoding="utf-8"
    )
    architecture = " ".join(architecture.split())

    assert "Only history returned by MT5 can be reconstructed." in architecture
    assert (
        "Deals that MT5 no longer returns are unavailable, and their intermediate "
        "peaks are unknowable." in architecture
    )
