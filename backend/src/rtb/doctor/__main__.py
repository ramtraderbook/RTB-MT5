from __future__ import annotations

import argparse
import json
from pathlib import Path

from rtb.doctor.service import diagnose
from rtb.owned_process import OwnedProcessLauncher
from rtb.registry import load_registry
from rtb.storage import db
from rtb.tester.profile_probe import capture_profile


def main() -> int:
    parser = argparse.ArgumentParser(description="Diagnose professional RTB readiness")
    parser.add_argument("--registry", type=Path, default=Path("config/terminals.yaml"))
    parser.add_argument("--database", type=Path, default=Path("config/.doctor-db-not-configured"))
    parser.add_argument("--pipeline", type=Path, default=Path("config/pipeline.yaml"))
    parser.add_argument("--capture", type=Path)
    parser.add_argument("--terminal-id")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()
    profile_id = None
    if args.capture:
        if not args.terminal_id:
            parser.error("--capture requires --terminal-id")
        conn = db.connect(args.database)
        try:
            declarations = json.loads(args.capture.read_text(encoding="utf-8"))
            terminal = load_registry(args.registry).get(args.terminal_id)
            profile_id = capture_profile(conn, terminal, declarations,
                                         launcher=OwnedProcessLauncher())
        finally:
            conn.close()
    result = diagnose(registry_path=args.registry, database=args.database, pipeline=args.pipeline)
    result["profile_id"] = profile_id
    print(json.dumps(result, sort_keys=True) if args.json else
          ("READY" if result["ready"] else "BLOCKED: " + "; ".join(result["blockers"])))
    return 0 if result["ready"] else 1
if __name__ == "__main__":
    raise SystemExit(main())
