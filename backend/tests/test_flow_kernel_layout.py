"""Tests for the audited MQL5 kernel's placement and the trade-symbol
exclusion boundary (change `rtb-flow-generation-front`, Slice 1, task
3.3).

Covers design § "Testing Strategy", `test_flow_kernel_layout.py` row:
the five `.mqh` files exist under `backend/mql5/kernel/`; NO
`.mq5`/`.mqh` exists anywhere under `backend/src/rtb/`; each kernel
file contains `RTB_KERNEL_VERSION`.
"""

from __future__ import annotations

from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parents[2]
_REPO_RTB_SRC = _REPO_ROOT / "backend" / "src" / "rtb"
_KERNEL_DIR = _REPO_ROOT / "backend" / "mql5" / "kernel"

_EXPECTED_KERNEL_FILES = (
    "StrategyContext.mqh",
    "PositionOwnership.mqh",
    "RiskSizing.mqh",
    "TradeManagement.mqh",
    "SignalLogger.mqh",
)


class TestKernelFilesExistUnderMql5Kernel:
    def test_kernel_directory_exists(self) -> None:
        assert _KERNEL_DIR.is_dir(), f"{_KERNEL_DIR} must exist as a directory"

    def test_all_five_kernel_files_exist(self) -> None:
        for filename in _EXPECTED_KERNEL_FILES:
            path = _KERNEL_DIR / filename
            assert path.is_file(), f"expected kernel file {path} to exist"

    def test_kernel_directory_contains_no_extra_mqh_files(self) -> None:
        """Not strictly required by design, but keeps the kernel
        surface exactly the five audited files this slice defines --
        any additional `.mqh` would need its own audit/design entry."""
        found = {path.name for path in _KERNEL_DIR.glob("*.mqh")}
        assert found == set(_EXPECTED_KERNEL_FILES)


class TestNoMql5FileUnderRtbSource:
    def test_no_mq5_file_anywhere_under_src_rtb(self) -> None:
        offending = list(_REPO_RTB_SRC.rglob("*.mq5"))
        assert not offending, (
            f"found .mq5 file(s) under {_REPO_RTB_SRC}, which must never contain MQL5 "
            f"source: {offending}"
        )

    def test_no_mqh_file_anywhere_under_src_rtb(self) -> None:
        offending = list(_REPO_RTB_SRC.rglob("*.mqh"))
        assert not offending, (
            f"found .mqh file(s) under {_REPO_RTB_SRC}, which must never contain MQL5 "
            f"source: {offending}"
        )


class TestEachKernelFileDeclaresItsVersion:
    def test_every_kernel_file_contains_rtb_kernel_version(self) -> None:
        offending: list[str] = []
        for filename in _EXPECTED_KERNEL_FILES:
            path = _KERNEL_DIR / filename
            text = path.read_text(encoding="utf-8")
            if "RTB_KERNEL_VERSION" not in text:
                offending.append(filename)
        assert not offending, (
            f"kernel file(s) missing RTB_KERNEL_VERSION reference: {offending}"
        )

    def test_strategy_context_defines_the_version_macro(self) -> None:
        text = (_KERNEL_DIR / "StrategyContext.mqh").read_text(encoding="utf-8")
        assert '#define RTB_KERNEL_VERSION "1.14.0"' in text
