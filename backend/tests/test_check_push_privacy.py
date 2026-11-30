"""Exercise the push guard against actual Git ref updates."""

import os
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "check_push_privacy.py"
ZERO = "0" * 40


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    git(tmp_path, "init", "-q")
    git(tmp_path, "config", "user.name", "Test")
    git(tmp_path, "config", "user.email", "test@example.invalid")
    commit(tmp_path, "base")
    return tmp_path


def git(repo: Path, *args: str) -> str:
    return subprocess.run(
        ["git", *args], cwd=repo, check=True, capture_output=True, text=True
    ).stdout.strip()


def commit(repo: Path, content: str) -> str:
    (repo / "file.txt").write_text(content, encoding="utf-8")
    git(repo, "add", "file.txt")
    git(repo, "commit", "-qm", "test")
    return git(repo, "rev-parse", "HEAD")


def check(repo: Path, local: str, remote: str = ZERO) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(SCRIPT)], cwd=repo,
        input=f"refs/heads/topic {local} refs/heads/topic {remote}\n",
        capture_output=True, text=True, env=os.environ.copy(),
    )


def private_value() -> str:
    return "C:/" + "Users/" + "jdoe/private"


def test_detects_removed_private_value(repo: Path) -> None:
    base = git(repo, "rev-parse", "HEAD")
    bad = commit(repo, private_value())
    tip = commit(repo, "clean")
    result = check(repo, tip, base)
    assert result.returncode == 1
    assert f"{bad}:file.txt: personal home path" in result.stderr
    assert private_value() not in result.stderr


def test_checks_branch_other_than_head(repo: Path) -> None:
    base = git(repo, "rev-parse", "HEAD")
    git(repo, "checkout", "-qb", "topic")
    bad = commit(repo, private_value())
    git(repo, "checkout", "-q", "--detach", base)
    result = check(repo, bad, base)
    assert result.returncode == 1
    assert f"{bad}:file.txt: personal home path" in result.stderr


def test_clean_new_branch_passes(repo: Path) -> None:
    assert check(repo, git(repo, "rev-parse", "HEAD")).returncode == 0


def test_deletion_is_ignored(repo: Path) -> None:
    assert check(repo, ZERO, git(repo, "rev-parse", "HEAD")).returncode == 0


def test_utf16_binary_diff_is_scanned(repo: Path) -> None:
    base = git(repo, "rev-parse", "HEAD")
    (repo / "expert.mq5").write_bytes(private_value().encode("utf-16"))
    git(repo, "add", "expert.mq5")
    git(repo, "commit", "-qm", "utf16")
    tip = git(repo, "rev-parse", "HEAD")
    result = check(repo, tip, base)
    assert result.returncode == 1
    assert f"{tip}:expert.mq5: personal home path" in result.stderr
    assert private_value() not in result.stderr


def test_unknown_remote_commit_falls_back_and_scans(repo: Path) -> None:
    tip = commit(repo, private_value())
    result = check(repo, tip, "f" * 40)
    assert result.returncode == 1
    assert f"{tip}:file.txt: personal home path" in result.stderr
    assert "remote commit unavailable" in result.stderr
    assert "Traceback" not in result.stderr


@pytest.mark.parametrize("path", [
    "backend/tests/test_public_privacy.py",
    "backend/tests/test_check_push_privacy.py",
])
def test_rule_files_are_exempt(repo: Path, path: str) -> None:
    base = git(repo, "rev-parse", "HEAD")
    file = repo / path
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text(private_value(), encoding="utf-8")
    git(repo, "add", path)
    git(repo, "commit", "-qm", "rule fixture")
    result = check(repo, git(repo, "rev-parse", "HEAD"), base)
    assert result.returncode == 0, result.stderr


def test_rule_script_is_not_exempt(repo: Path) -> None:
    base = git(repo, "rev-parse", "HEAD")
    script = repo / "scripts" / "check_push_privacy.py"
    script.parent.mkdir(parents=True, exist_ok=True)
    script.write_text(private_value(), encoding="utf-8")
    git(repo, "add", "scripts/check_push_privacy.py")
    git(repo, "commit", "-qm", "script")
    result = check(repo, git(repo, "rev-parse", "HEAD"), base)
    assert result.returncode == 1


def test_added_line_starting_with_plus_signs_is_scanned(repo: Path) -> None:
    base = git(repo, "rev-parse", "HEAD")
    head = commit(repo, "++ " + private_value())
    result = check(repo, head, base)
    assert result.returncode == 1
    assert f"{head}:file.txt: personal home path" in result.stderr
    assert private_value() not in result.stderr
