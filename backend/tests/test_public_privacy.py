"""Privacy guard for a public repository.

Every tracked text file is scanned for machine-specific data that must not be
published: personal Windows home paths, auto-generated Windows host names and
MT5 account logins. Use placeholders such as ``<USER_HOME>`` or ``<HOST>``.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]

sys.path.insert(0, str(REPO / "scripts"))
from check_push_privacy import _RULES, scan_tree  # noqa: E402


@pytest.mark.parametrize("text", [
    "C:\\Users\\jdoe\\repo", "/c/Users/jdoe/repo", "C:/Users/ADMINI~1/tmp",
    "host WIN-ABCDEFGH123 ", '"login": 98765432', "mt5_login=7654321",
])
def test_rules_detect_private_values(text: str) -> None:
    assert any(pattern.search(text) for pattern in _RULES.values())


@pytest.mark.parametrize("text", [
    "C:\\Users\\<USER_HOME>", "C:/Users/Public/x", "C:\\Users\\...", "C:/Users/private",
    "login=123456", "WIN-SHORT", "<HOST>",
])
def test_rules_accept_placeholders(text: str) -> None:
    assert not any(pattern.search(text) for pattern in _RULES.values())


def test_tracked_text_contains_no_machine_specific_private_data() -> None:
    findings = scan_tree(REPO)
    assert findings == [], "private data in tracked files:\n" + "\n".join(findings)
