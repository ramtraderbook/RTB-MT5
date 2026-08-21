"""Single professional tester-profile acceptance contract."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Iterable

from rtb.tester.profile import InconclusiveExecutionProfileError, TesterExecutionProfile
from rtb.tester.tickdata import EvaluationDatasetManifestV2, parse_evaluation_dataset_manifest


def symbol_contract_sha256(
    *,
    name: str,
    digits: int,
    point: float,
    trade_contract_size: float,
    volume_min: float,
    volume_max: float,
    volume_step: float,
    trade_stops_level: int,
    trade_freeze_level: int,
) -> str:
    """Hash the canonical MT5 symbol-contract facts."""
    payload = json.dumps(
        {
            "name": name,
            "digits": digits,
            "point": point,
            "trade_contract_size": trade_contract_size,
            "volume_min": volume_min,
            "volume_max": volume_max,
            "volume_step": volume_step,
            "trade_stops_level": trade_stops_level,
            "trade_freeze_level": trade_freeze_level,
        },
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        allow_nan=False,
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def canonical_symbol_contract_sha256(profile: TesterExecutionProfile) -> str:
    return symbol_contract_sha256(
        name=profile.symbol,
        digits=profile.symbol_digits,
        point=profile.point,
        trade_contract_size=profile.contract_size,
        volume_min=profile.volume_min,
        volume_max=profile.volume_max,
        volume_step=profile.volume_step,
        trade_stops_level=profile.stops_level_points,
        trade_freeze_level=profile.freeze_level_points,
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
