"""Where an approved demo package lives -- one rule for exporter and web.

A leaf: it imports nothing from ``rtb``. ``rtb.api`` may not import
``rtb.approved`` (whose composition root reaches ``rtb.tester``), so the
final-results page reads the bundle location from here, and a test pins this
module against ``rtb.approved.export`` so the two can never disagree.
"""

from __future__ import annotations

from pathlib import Path

APPROVED_DIRECTORY_NAME = "approved"
"""Equal to ``rtb.approved.export.APPROVED_DIRECTORY_NAME`` (pinned by a test)."""

PRESETS_DIRECTORY_NAME = "Presets"
"""The bundle folder holding the MT5 ``.set`` preset with the approved inputs."""

_STAGING_DIRNAME = ".staging"


def approved_root(repo_root: Path) -> Path:
    """``backend/var/approved`` under the repository root."""
    return Path(repo_root).resolve() / "backend" / "var" / APPROVED_DIRECTORY_NAME


def demo_package(
    repo_root: Path, candidate_id: str, *, source_db: Path
) -> dict[str, object] | None:
    """The demo package of one approved candidate, exported or not.

    Returns where it is (or will be), whether it was exported (its
    ``MANIFEST.json`` exists), the preset file, and the exact export command
    for the database the result came from. ``None`` for an identifier that
    could not be a single safe folder name. Reads the filesystem only.
    """
    if not _safe_segment(candidate_id):
        return None
    root = Path(repo_root).resolve()
    directory = approved_root(root) / candidate_id
    exported = (directory / "MANIFEST.json").is_file()
    preset = None
    presets = directory / PRESETS_DIRECTORY_NAME
    if exported and presets.is_dir():
        names = sorted(item.name for item in presets.glob("*.set") if item.is_file())
        if names:
            preset = f"{PRESETS_DIRECTORY_NAME}/{names[0]}"
    return {
        "exported": exported,
        "directory": _relative(directory, root),
        "absolute_directory": str(directory),
        "preset_file": preset,
        "export_command": _export_command(root, candidate_id, Path(source_db)),
    }


def _export_command(root: Path, candidate_id: str, source_db: Path) -> str:
    database = source_db.resolve()
    command = (
        f"python -m rtb.approved --candidate-id {_quote(candidate_id)} "
        f"--db {_quote(_relative(database, root))}"
    )
    generation = database.parent / "generation"
    if database.parent != root and generation.is_dir():
        command += f" --generation-root {_quote(_relative(generation, root))}"
    return command


def _quote(argument: str) -> str:
    """Double-quote an argument that a shell would split or interpret.

    Double quotes keep a path with spaces as ONE argument in PowerShell, cmd
    and POSIX shells alike; a plain path is left as typed.
    """
    if argument and all(char.isalnum() or char in "-_./:\\" for char in argument):
        return argument
    return '"' + argument.replace('"', '\\"') + '"'


def _safe_segment(value: object) -> bool:
    return (
        isinstance(value, str)
        and bool(value)
        and value not in {".", "..", _STAGING_DIRNAME}
        and not any(char in value for char in '/\\:*?"<>|')
        and all(32 <= ord(char) < 127 for char in value)
    )


def _relative(path: Path, root: Path) -> str:
    try:
        return path.relative_to(root).as_posix()
    except ValueError:
        return str(path)
