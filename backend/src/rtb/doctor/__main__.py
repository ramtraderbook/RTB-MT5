from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import cast

from rtb.doctor.professional_capture import (
    ProfessionalCampaignRequest,
    capture_professional_campaign,
    prepare_professional_profile,
)
from rtb.doctor.service import diagnose
from rtb.orchestrator.bootstrap import load_pipeline_config_file, resolve_pipeline_jobs_root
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
    parser.add_argument(
        "--capture-professional",
        type=Path,
        help="campaign declaration JSON; requires --capture profile declarations",
    )
    parser.add_argument(
        "--prepare-professional-profile",
        type=Path,
        help=(
            "profile evaluation declaration JSON; captures a selectable profile "
            "without a campaign"
        ),
    )
    parser.add_argument("--terminal-id")
    parser.add_argument(
        "--screening", action="store_true",
        help="opt into the pre-Model4 screening checkpoint for professional capture",
    )
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()
    profile_id = None
    professional_capture = None
    professional_preparation = None
    if args.capture_professional and args.prepare_professional_profile:
        parser.error(
            "--capture-professional and --prepare-professional-profile are mutually exclusive"
        )
    if args.capture_professional:
        if not args.capture or not args.terminal_id:
            parser.error("--capture-professional requires --capture and --terminal-id")
        campaign_payload = json.loads(args.capture_professional.read_text(encoding="utf-8"))
        if args.screening:
            campaign_payload["screening_opt_in"] = True
        request = ProfessionalCampaignRequest(**campaign_payload)
        declarations = json.loads(args.capture.read_text(encoding="utf-8"))
        terminal = load_registry(args.registry).get(args.terminal_id)
        resolve_pipeline_jobs_root(args.pipeline)
        configs = load_pipeline_config_file(args.pipeline)
        conn = db.connect(args.database)
        try:
            captured = capture_professional_campaign(
                conn,
                terminal,
                request,
                declarations,
                configs,
                launcher=OwnedProcessLauncher(),
            )
            profile_id = captured.profile_id
            professional_capture = captured
        finally:
            conn.close()
    elif args.prepare_professional_profile:
        if not args.capture or not args.terminal_id:
            parser.error("--prepare-professional-profile requires --capture and --terminal-id")
        preparation_payload = json.loads(
            args.prepare_professional_profile.read_text(encoding="utf-8")
        )
        request = ProfessionalCampaignRequest(**preparation_payload)
        declarations = json.loads(args.capture.read_text(encoding="utf-8"))
        terminal = load_registry(args.registry).get(args.terminal_id)
        resolve_pipeline_jobs_root(args.pipeline)
        configs = load_pipeline_config_file(args.pipeline)
        conn = db.connect(args.database)
        try:
            professional_preparation = prepare_professional_profile(
                conn,
                terminal,
                request,
                declarations,
                configs,
                launcher=OwnedProcessLauncher(),
            )
            profile_id = professional_preparation.profile_id
        finally:
            conn.close()
    elif args.capture:
        if not args.terminal_id:
            parser.error("--capture requires --terminal-id")
        conn = db.connect(args.database)
        try:
            declarations = json.loads(args.capture.read_text(encoding="utf-8"))
            terminal = load_registry(args.registry).get(args.terminal_id)
            profile_id = capture_profile(
                conn, terminal, declarations, launcher=OwnedProcessLauncher()
            )
        finally:
            conn.close()
    result = diagnose(registry_path=args.registry, database=args.database, pipeline=args.pipeline)
    result["profile_id"] = profile_id
    if professional_capture is not None:
        result["campaign_id"] = professional_capture.public_campaign_id
        result["campaign_row_id"] = professional_capture.campaign_id
        result["real_tick_admission_policy"] = professional_capture.real_tick_admission_policy
        result["real_tick_coverage"] = professional_capture.real_tick_coverage
    elif professional_preparation is not None:
        result["profile_preparation"] = "completed"
        result["real_tick_admission_policy"] = professional_preparation.real_tick_admission_policy
        result["real_tick_coverage"] = professional_preparation.real_tick_coverage
    blockers = cast(list[str], result["blockers"])
    if args.json:
        output = json.dumps(result, sort_keys=True)
    elif professional_preparation is not None:
        readiness = "READY" if result["ready"] else "BLOCKED: " + "; ".join(blockers)
        output = "PROFILE PREPARED; CAMPAIGN READINESS " + readiness
    else:
        output = "READY" if result["ready"] else "BLOCKED: " + "; ".join(blockers)
    print(output)
    return 0 if professional_preparation is not None or result["ready"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
