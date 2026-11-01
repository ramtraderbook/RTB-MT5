"""Export verified published library versions without modifying their databases."""
from __future__ import annotations

import argparse
import sqlite3
from pathlib import Path

from rtb.storage.errors import StorageError
from rtb.strategy_library.authority import DurableVersionAuthority
from rtb.strategy_library.catalogue import CatalogueOriginError, open_origin, project_catalogue
from rtb.strategy_library.export import ExportRefused, build_bundle, write_bundle
from rtb.strategy_library.preview import StrategyLibraryPreviewService, default_kernel_root

ROOT = Path(__file__).resolve().parents[1]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--db', type=Path, default=ROOT / 'research.db')
    parser.add_argument('--artifact-root', type=Path, default=ROOT / 'backend/var/strategy-library')
    parser.add_argument('--out', type=Path, default=ROOT / 'strategies')
    parser.add_argument('--version-id')
    parser.add_argument('--include-unqualified', action='store_true')
    parser.add_argument('--dry-run', action='store_true')
    args = parser.parse_args()
    counts = {'exported': 0, 'unchanged': 0, 'refused': 0}
    if not args.db.is_file():
        print('refused: database is not an existing file')
        return 1
    try:
        with sqlite3.connect(f'{args.db.resolve().as_uri()}?mode=ro', uri=True) as conn:
            conn.execute('PRAGMA query_only=ON')
            kernel = default_kernel_root()
            durable = DurableVersionAuthority(args.artifact_root)
            projection = project_catalogue(conn, artifact_root=args.artifact_root,
                                           kernel_root=kernel, durable_authority=durable)
            for unavailable in projection.unavailable:
                # An unreadable catalogue is not an export; it is reported, not counted.
                print(f'warning: origin {unavailable.origin_key}: {unavailable.reason}')
            seen: set[tuple[str, str]] = set()
            for group in projection.groups:
                for strategy in group.strategies:
                    for version in strategy['versions']:
                        vid = version['version_id']
                        sid = strategy['library_strategy_id']
                        if args.version_id and vid != args.version_id:
                            continue
                        if not args.include_unqualified and not version['qualified']:
                            continue
                        if (sid, vid) in seen:
                            continue
                        seen.add((sid, vid))
                        try:
                            if group.origin_key is None:
                                service = StrategyLibraryPreviewService(
                                    conn, artifact_root=args.artifact_root,
                                    kernel_root=kernel, durable_authority=durable)
                                bundle = build_bundle(service, sid, vid)
                            else:
                                with open_origin(
                                    artifact_root=args.artifact_root, kernel_root=kernel,
                                    origin_key=group.origin_key, detail=True,
                                ) as session:
                                    bundle = build_bundle(session.preview(), sid, vid)
                            outcome = write_bundle(
                                args.out / sid / vid, bundle, dry_run=args.dry_run)
                            counts[outcome] += 1
                            print(f'{outcome}: {sid}/{vid}')
                        except (ExportRefused, CatalogueOriginError, StorageError,
                                OSError, ValueError) as exc:
                            counts['refused'] += 1
                            print(f'refused: {sid}/{vid}: {exc}')
    except (sqlite3.Error, OSError, ValueError) as exc:
        print(f'refused: {exc}')
        return 1
    print('summary: ' + ', '.join(f'{key}={value}' for key, value in counts.items()))
    return 1 if counts['refused'] else 0


if __name__ == '__main__':
    raise SystemExit(main())
