"""Privacy guard for a public repository.

Every tracked text file is scanned for machine-specific data that must not be
published: personal Windows home paths, auto-generated Windows host names and
MT5 account logins. Use placeholders such as ``<USER_HOME>`` or ``<HOST>``.
"""

from __future__ import annotations

import re
import subprocess
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]

_RULES = {
    "personal home path": re.compile(
        r"(?i)(?:\b[a-z]:[\\/]+|(?<![\w.])/[a-z]/)users[\\/]+"
        r"(?!<|\{|%|\$|\.\.\.|(?:public|private|secret|operator|example|user|username|x)\b)"
        r"[a-z0-9_~-]+"
    ),
    "windows host name": re.compile(r"\bWIN-[A-Z0-9]{11}\b"),
    # 123456 and 12345678 are the documented placeholder logins.
    "mt5 account login": re.compile(
        r"(?i)\b(?:mt5[_ -]?)?login\b[\"']?\s*[:=]\s*[\"']?(?!(?:123456|12345678)\b)\d{5,}"
    ),
}
_TEXT_SUFFIXES = {
    ".md", ".py", ".ts", ".tsx", ".js", ".mjs", ".json", ".jsonl", ".yaml", ".yml",
    ".toml", ".txt", ".html", ".css", ".mq5", ".mqh", ".in", ".set", ".ini", ".cfg",
}


def _tracked_text_files() -> list[Path]:
    listed = subprocess.run(
        ["git", "ls-files", "-z"], cwd=REPO, capture_output=True, check=True
    ).stdout.decode("utf-8").split("\0")
    return [REPO / name for name in listed if Path(name).suffix.lower() in _TEXT_SUFFIXES]


def _decode(raw: bytes) -> str:
    if raw.startswith((b"\xff\xfe", b"\xfe\xff")):
        return raw.decode("utf-16", errors="replace")
    return raw.decode("utf-8", errors="replace")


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
    this_file = Path(__file__).resolve()
    findings: list[str] = []
    for path in _tracked_text_files():
        if path.resolve() == this_file or not path.is_file():
            continue
        text = _decode(path.read_bytes())
        for rule, pattern in _RULES.items():
            for match in pattern.finditer(text):
                line = text.count("\n", 0, match.start()) + 1
                # The matched value is deliberately not reported.
                findings.append(f"{path.relative_to(REPO).as_posix()}:{line}: {rule}")
    assert findings == [], "private data in tracked files:\n" + "\n".join(findings)
