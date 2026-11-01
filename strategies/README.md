# Portable strategy exports

This folder holds verified exports of published strategy-library versions, so an EA
travels with the repository instead of living only in the machine-local library
store (`backend/var/`, which git ignores).

## Layout

Each version lives at `strategies/<library_strategy_id>/<version_id>/`:

- `MQL5/Experts/<Name>.mq5` — the version's retained source, byte-exact.
- `MQL5/Include/RTB/*.mqh` — the RTB kernel headers the version was published
  against, byte-exact to their pinned digests.
- `README.md` — version, manifest, source and kernel identities, and supported inputs.

The Strategy library page shows this folder for every version, plus a
`Download EA (.zip)` link with the same content while the API is running.

## Taking an EA to MetaTrader 5

1. Copy the version's `MQL5/` folder into the terminal data folder
   (MetaTrader: File → Open Data Folder), merging with the existing `MQL5/`.
2. Open `MQL5/Experts/<Name>.mq5` in MetaEditor and compile it.

A library version is technical qualification only. It is not market approval, demo
approval or live-trading authority.

## Filling the folder

```powershell
./.venv/Scripts/python.exe scripts/export_strategy_library.py --dry-run
./.venv/Scripts/python.exe scripts/export_strategy_library.py
```

By default every technically qualified version is exported. Options: `--version-id`,
`--include-unqualified`, `--db` (opened read-only), `--artifact-root`, `--out`.

- Every file is verified against its pinned digest. A version published against an
  earlier kernel gets those exact header bytes from the repository's git history;
  if no current or historical bytes match, the version is refused, never filled
  with a newer kernel.
- Existing identical files are left unchanged; a differing existing file is
  refused, never overwritten.
- Unreadable catalogue origins are reported as warnings.

The operator reviews and commits the generated files explicitly.
