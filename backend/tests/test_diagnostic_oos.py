from datetime import UTC, datetime, timedelta

import pytest

from rtb.orchestrator.tick_divergence_cli import require_disjoint_oos_inventory


def test_complete_inventory_checks_every_window_and_preserves_end_exclusion():
    start = datetime(2024, 1, 1, tzinfo=UTC)
    end = start + timedelta(days=1)
    later = end + timedelta(days=3)
    require_disjoint_oos_inventory(start, end, [(end, later), (later, later + timedelta(days=1))])
    with pytest.raises(ValueError, match="overlap"):
        require_disjoint_oos_inventory(start, end, [(later, later + timedelta(days=1)),
                                                    (start, end)])


@pytest.mark.parametrize("inventory", [[], [(None, None)], [("bad", "bad")]])
def test_missing_or_malformed_inventory_fails_closed(inventory):
    start = datetime(2024, 1, 1, tzinfo=UTC)
    with pytest.raises(ValueError):
        require_disjoint_oos_inventory(start, start + timedelta(days=1), inventory)
