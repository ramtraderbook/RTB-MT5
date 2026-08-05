"""Export an APPROVED_FOR_DEMO candidate as a ready-to-run MQL5 bundle.

The last mile of System A. Everything before this leaves the approved
Expert scattered across three places that disagree with each other, which
is exactly how an operator ends up paper-trading the wrong thing:

  * the generation workspace holds the source and the binary, but its
    `params.json` was written at MINT time and still carries the design's
    DEFAULTS -- the optimization ran afterwards and chose different
    values;
  * the approved parameters live only in `approved_packages.
    manifest_json` inside the database;
  * the `.mq5` includes the audited kernel by relative path, so the
    Expert alone does not compile anywhere else.

`export_approved_package()` resolves all three into one directory the
operator can copy into a terminal.

Read-only with respect to the database and to the workspace: it opens no
terminal, runs no backtest, and writes nothing outside its destination.
"""

from rtb.approved.export import (
    ApprovedExportError,
    ExportOutcome,
    default_approved_root,
    export_approved_package,
)

__all__ = [
    "ApprovedExportError",
    "ExportOutcome",
    "default_approved_root",
    "export_approved_package",
]
