"""Check added lines in the commits selected by Git pre-push updates."""

from __future__ import annotations

import re
import subprocess
import sys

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


# Only the two test modules carry deliberate private-looking fixtures.
_EXEMPT_PATHS = {
    "backend/tests/test_public_privacy.py",
    "backend/tests/test_check_push_privacy.py",
}


def _decode(raw: bytes) -> str:
    if raw.startswith((b"\xff\xfe", b"\xfe\xff")):
        return raw.decode("utf-16", errors="replace")
    return raw.decode("utf-8", errors="replace")


def git(*args: str) -> bytes:
    return subprocess.run(["git", *args], check=True, stdout=subprocess.PIPE).stdout


def main() -> int:
    commits: set[str] = set()
    for line in sys.stdin:
        _local_ref, local_sha, _remote_ref, remote_sha = line.split()
        if set(local_sha) == {"0"}:
            continue
        exclude = ["--remotes"]
        if set(remote_sha) != {"0"}:
            exists = subprocess.run(
                ["git", "cat-file", "-e", f"{remote_sha}^{{commit}}"],
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            )
            if exists.returncode == 0:
                exclude = [remote_sha]
            else:
                print("pre-push: remote commit unavailable locally; excluding known remote refs.",
                      file=sys.stderr)
        commits.update(git("rev-list", local_sha, "--not", *exclude).decode().splitlines())

    findings: list[str] = []
    for commit in sorted(commits):
        paths = git(
            "diff-tree", "--root", "--no-commit-id", "--name-only",
            "--no-renames", "--diff-filter=AM", "-m", "-r", "-z", commit,
        ).split(b"\0")
        for raw_path in paths:
            if not raw_path:
                continue
            path = raw_path.decode("utf-8", errors="surrogateescape")
            if path in _EXEMPT_PATHS:
                continue
            diff = git(
                "show", "--format=", "--unified=0", "--no-color",
                "--no-renames", "-m", commit, "--", path,
            ).decode("utf-8", errors="replace")
            if "Binary files " in diff:
                text = _decode(git("show", f"{commit}:{path}"))
                lines = [] if "\0" in text else text.splitlines()
            else:
                # File headers (`+++ b/<path>`) come before the first hunk; inside
                # a hunk every `+` line is added content, even one starting `++`.
                lines = []
                in_hunk = False
                for line in diff.splitlines():
                    if line.startswith("@@"):
                        in_hunk = True
                    elif line.startswith("diff "):
                        in_hunk = False
                    elif in_hunk and line.startswith("+"):
                        lines.append(line[1:])
            for line in lines:
                for rule, pattern in _RULES.items():
                    if pattern.search(line):
                        findings.append(f"{commit}:{path}: {rule}")
    if findings:
        print("\n".join(findings), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
