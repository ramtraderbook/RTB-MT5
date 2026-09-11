"""Single professional tester-profile acceptance contract."""

from __future__ import annotations

from collections.abc import Iterable

from rtb.storage.profile_authority import (
    canonical_symbol_contract_sha256 as _canonical_symbol_contract_sha256,
)
from rtb.storage.profile_authority import symbol_contract_sha256
from rtb.tester.profile import InconclusiveExecutionProfileError, TesterExecutionProfile
from rtb.tester.tickdata import EvaluationDatasetManifestV2, parse_evaluation_dataset_manifest


def canonical_symbol_contract_sha256(profile: TesterExecutionProfile) -> str:
    """Hash the persisted symbol facts through the storage-safe authority."""
    return _canonical_symbol_contract_sha256(
        {
            "symbol": profile.symbol,
            "symbol_digits": profile.symbol_digits,
            "point": profile.point,
            "contract_size": profile.contract_size,
            "volume_min": profile.volume_min,
            "volume_max": profile.volume_max,
            "volume_step": profile.volume_step,
            "stops_level_points": profile.stops_level_points,
            "freeze_level_points": profile.freeze_level_points,
        }
    )


def require_professional_profile(
    profile: TesterExecutionProfile,
    *,
    terminal_id: str | None = None,
    terminal_build: int | None = None,
    symbol: str | None = None,
    period: str | None = None,
    windows: Iterable[tuple[str, str]] | None = None,
) -> EvaluationDatasetManifestV2:
    """Return the manifest only when every applicable authority agrees."""
    profile.require_professional_decisive()
    manifest = parse_evaluation_dataset_manifest(profile.dataset_snapshot_json, decisive=True)
    if manifest.symbol_contract_sha256 != canonical_symbol_contract_sha256(profile):
        raise InconclusiveExecutionProfileError(
            "evaluation dataset symbol contract differs from the tester profile"
        )
    expected = (
        ("terminal", terminal_id, manifest.terminal_id),
        ("terminal build", terminal_build, manifest.terminal_build),
        ("symbol", symbol.casefold() if symbol is not None else None, manifest.symbol),
        ("period", period, manifest.period),
    )
    for label, wanted, actual in expected:
        if wanted is not None and wanted != actual:
            raise InconclusiveExecutionProfileError(
                f"evaluation dataset {label} differs from required campaign scope"
            )
    if windows is not None:
        wanted_windows = set(windows)
        actual_windows = {(item.start_utc, item.end_utc) for item in manifest.windows}
        if actual_windows != wanted_windows:
            raise InconclusiveExecutionProfileError(
                "evaluation dataset windows differ from required campaign scope"
            )
    return manifest


__all__ = [
    "canonical_symbol_contract_sha256",
    "require_professional_profile",
    "symbol_contract_sha256",
]
