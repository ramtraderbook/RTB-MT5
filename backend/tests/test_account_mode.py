"""Tests for account-mode detection (PR5, Phase 5, task 5.5).

Covers spec `account-mode-detection` scenarios: Darwinex Zero (hedging)
detected correctly, a netting broker detected correctly, an unknown
`margin_mode` raises instead of guessing, a previously recorded mode is
retrievable without re-running detection, and detection has no
deployment-gating side effect.
"""

from __future__ import annotations

from rtb.mt5client.account import (
    AccountMode,
    UnknownAccountMarginModeError,
    detect_account_mode,
    get_recorded_account_mode,
)
from rtb.mt5client.connection import MT5Connection
from rtb.mt5client.types import TerminalConnectionConfig


def _connected(fake_mt5) -> MT5Connection:
    conn = MT5Connection(api=fake_mt5, cfg=TerminalConnectionConfig(path=None, installed=True))
    conn.connect()
    return conn


class TestDetectAccountMode:
    """Spec scenario: Darwinex Zero detected as hedging / netting broker
    detected correctly."""

    def test_hedging_margin_mode_is_detected_as_hedging(self, fake_mt5) -> None:
        # ACCOUNT_MARGIN_MODE_RETAIL_HEDGING == 2 (Darwinex Zero is a
        # hedging broker).
        fake_mt5._account.margin_mode = 2
        conn = _connected(fake_mt5)

        mode = detect_account_mode(conn, terminal_id="darwinex_demo")

        assert mode is AccountMode.HEDGING

    def test_netting_margin_mode_is_detected_as_netting(self, fake_mt5) -> None:
        # ACCOUNT_MARGIN_MODE_RETAIL_NETTING == 0.
        fake_mt5._account.margin_mode = 0
        conn = _connected(fake_mt5)

        mode = detect_account_mode(conn, terminal_id="some_netting_terminal")

        assert mode is AccountMode.NETTING

    def test_exchange_margin_mode_is_detected_as_exchange(self, fake_mt5) -> None:
        # C2 regression: ACCOUNT_MARGIN_MODE_EXCHANGE == 1. Previously
        # omitted from the mapping, so exchange-margin accounts were
        # permanently unclassifiable and raised UnknownAccountMarginModeError.
        fake_mt5._account.margin_mode = 1
        conn = _connected(fake_mt5)

        mode = detect_account_mode(conn, terminal_id="exchange_terminal")

        assert mode is AccountMode.EXCHANGE

    def test_unknown_margin_mode_raises(self, fake_mt5) -> None:
        fake_mt5._account.margin_mode = 999
        conn = _connected(fake_mt5)

        try:
            detect_account_mode(conn, terminal_id="rogue_terminal")
        except UnknownAccountMarginModeError:
            pass
        else:
            raise AssertionError(
                "detect_account_mode must raise on an unrecognized margin_mode, "
                "never guess hedging or netting"
            )


class TestRecordedModeIsRetrievable:
    """Spec scenario: Recorded mode is retrievable — a previously detected
    mode is returned without re-running detection."""

    def test_recorded_mode_is_retrievable_without_rerunning_detection(self, fake_mt5) -> None:
        fake_mt5._account.margin_mode = 2
        conn = _connected(fake_mt5)
        detect_account_mode(conn, terminal_id="darwinex_real")

        # Change the underlying fake so a re-detection would return a
        # different value — proves the retrieval path does not re-run
        # detection.
        fake_mt5._account.margin_mode = 0

        recorded = get_recorded_account_mode("darwinex_real")
        assert recorded is AccountMode.HEDGING

    def test_unrecorded_terminal_returns_none(self) -> None:
        assert get_recorded_account_mode("never_detected_terminal") is None


class TestNoDeploymentGatingSideEffect:
    """Spec scenario: Netting detection has no side effect — detection is
    record-only, it must never block/gate/restrict anything."""

    def test_netting_detection_returns_a_plain_enum_with_no_gating_object(
        self, fake_mt5
    ) -> None:
        fake_mt5._account.margin_mode = 0
        conn = _connected(fake_mt5)

        result = detect_account_mode(conn, terminal_id="netting_terminal")

        # The return value is exactly the AccountMode enum member — no
        # wrapper object carrying a "blocked"/"allowed" gating flag.
        assert isinstance(result, AccountMode)
