"""Read-only verification of a selected, observer-baked LIMIT build.

This verifies the generation and staged artifact identities, not the readiness
of an operator job or permission to dispatch it. The driver must obtain the
candidate, design and staged evidence from its own authority before calling.
"""
from __future__ import annotations

import hashlib
import json
import sqlite3
import uuid
from dataclasses import replace
from pathlib import Path

from rtb.flow.limit_requirements import TESTER_LIMIT_CAPABILITY, bind_baked_limit_source
from rtb.flow.models import StrategyDesign
from rtb.orchestrator.errors import InputBindingError
from rtb.orchestrator.models import CandidateArtifacts, TesterDeps
from rtb.storage.campaigns import Candidate, ExecutionProfileRepository
from rtb.storage.generation_attempts import GenerationAttemptRepository
from rtb.storage.strategy_designs import StrategyDesignRepository
from rtb.tester.guard import ApprovedTarget
from rtb.tester.pending_registry import PendingRegistryAuthority, PendingRegistryRefusal

_LIMIT_PROOF_KEYS = frozenset({
    "require_limit_completion", "expected_limit_ex5_sha256", "before_limit_launch",
})
_MAX_BAKED_LIMIT_BYTES = 8 * 1024 * 1024


def verify_selected_limit_build(
    repository: GenerationAttemptRepository,
    design: StrategyDesign,
    *,
    candidate_key: str,
    design_id: str,
    candidate_ex5_sha256: str,
    staged_source: bytes,
    staged_ex5_sha256: str,
) -> str:
    """Bind the retained normalized authorship and exact staged binary digest."""
    selected = repository.selected(candidate_key)
    attempt = selected.attempt
    seed = selected.seed
    if attempt is None or seed is None or attempt.design_id != design_id:
        raise ValueError("LIMIT generation authority does not bind the candidate's design")
    if type(staged_source) is not bytes or staged_source != seed.source_text.encode("utf-8"):
        raise ValueError("LIMIT staged source differs from the selected generation")
    expected = repository.code_sha256_for_seed(selected.attempt_id)
    if expected != candidate_ex5_sha256 or expected != staged_ex5_sha256:
        raise ValueError("LIMIT staged EX5 differs from selected code authority")

    plan = json.loads(seed.plan_json)
    if not isinstance(plan, dict) or (
        plan.get("generation_input_sha256") != attempt.generation_input_sha256
        or not isinstance(authored := plan.get("authored_source"), str)
    ):
        raise ValueError("LIMIT generation plan has no retained authored-source binding")
    authored_bytes = authored.encode("utf-8")
    if hashlib.sha256(authored_bytes).hexdigest() != plan.get("authored_source_sha256"):
        raise ValueError("LIMIT generation plan's authored-source digest does not match")
    bind_baked_limit_source(
        design, authored_bytes, staged_source,
        generation_input_sha256=attempt.generation_input_sha256,
    )
    return expected


def _plain_staged_file(path: Path, terminal: Path) -> Path:
    absolute = path.absolute()
    experts = terminal / "MQL5" / "Experts"
    if not absolute.is_relative_to(experts) or absolute == experts:
        raise ValueError("LIMIT artifacts must be staged in the approved terminal's Experts tree")
    if absolute.resolve(strict=True) != absolute or not absolute.is_file():
        raise ValueError("LIMIT staged artifact is not a plain file")
    if absolute.stat().st_nlink != 1:
        raise ValueError("LIMIT staged artifact must not be hard-linked")
    return absolute


def verify_limit_dispatch_admission(
    conn: sqlite3.Connection,
    approved: ApprovedTarget,
    candidate: Candidate,
    artifacts: CandidateArtifacts,
) -> tuple[str, Path, PendingRegistryAuthority] | None:
    """Read-only check of the exact staged build and custody before drive writes."""
    if (artifacts.verified_limit_ex5_sha256 is not None
            or _LIMIT_PROOF_KEYS.intersection(artifacts.backtest_kwargs)):
        raise InputBindingError("LIMIT proof fields are program-owned")
    record = StrategyDesignRepository(conn).get_by_candidate(candidate.id)
    if record is None:
        return None
    try:
        document = json.loads(record.design_json)
        if not isinstance(document, dict):
            raise ValueError("invalid retained design")
        capabilities = document.get("required_capabilities", ())
        if not isinstance(capabilities, (tuple, list)):
            raise ValueError("invalid retained capabilities")
    except (TypeError, ValueError) as exc:
        raise InputBindingError("cannot resolve retained execution capabilities") from exc
    if not any(isinstance(cap, dict) and cap.get("name") == TESTER_LIMIT_CAPABILITY
               for cap in capabilities):
        return None
    try:
        design = StrategyDesign.model_validate(document)
        if (record.campaign_id != candidate.campaign_id or record.design_id != artifacts.design_id
                or design.market.symbol != artifacts.symbol
                or design.market.timeframe != artifacts.period
                or record.code_sha256 is None or record.code_sha256 != artifacts.code_sha256):
            raise ValueError("LIMIT candidate, market and staged design authority disagree")
        profiles = ExecutionProfileRepository(conn)
        profile_id = profiles.project_for_campaign(candidate.campaign_id).profile_id
        if profile_id is None:
            raise ValueError("LIMIT dispatch requires a captured professional profile")
        profile = profiles.runtime_projection(profile_id).runtime_profile
        if profile is None:
            raise ValueError("LIMIT dispatch requires a usable professional profile")
        profile.require_professional_decisive()
        if profile.terminal_id != approved.terminal_id or profile.symbol != artifacts.symbol:
            raise ValueError("LIMIT terminal or symbol differs from the captured profile")
        authority = PendingRegistryAuthority.from_profile(profile)
        if authority is None:
            raise ValueError("LIMIT dispatch requires captured pending custody")
        authority.recheck()
        terminal = Path(approved.path).parent.resolve(strict=True)
        if (artifacts.mq5_path is None or artifacts.mq5_path.suffix.lower() != ".mq5"
                or artifacts.ex5_path.suffix.lower() != ".ex5"
                or artifacts.mq5_path.with_suffix(".ex5") != artifacts.ex5_path):
            raise ValueError("LIMIT staged source and EX5 must be siblings")
        source = _plain_staged_file(artifacts.mq5_path, terminal)
        ex5 = _plain_staged_file(artifacts.ex5_path, terminal)
        with source.open("rb") as stream:
            staged_source = stream.read(_MAX_BAKED_LIMIT_BYTES + 1)
        if len(staged_source) > _MAX_BAKED_LIMIT_BYTES:
            raise ValueError("LIMIT staged source exceeds the read bound")
        with ex5.open("rb") as stream:
            staged_ex5_sha256 = hashlib.file_digest(stream, "sha256").hexdigest()
        pin = verify_selected_limit_build(
            GenerationAttemptRepository(conn), design, candidate_key=candidate.candidate_id,
            design_id=record.design_id, candidate_ex5_sha256=record.code_sha256,
            staged_source=staged_source, staged_ex5_sha256=staged_ex5_sha256,
        )
    except (OSError, PendingRegistryRefusal, TypeError, ValueError) as exc:
        raise InputBindingError(f"LIMIT dispatch refused before campaign binding: {exc}") from exc
    return pin, ex5, authority


def install_limit_dispatch(
    conn: sqlite3.Connection,
    approved: ApprovedTarget,
    candidate: Candidate,
    artifacts: CandidateArtifacts,
    deps: TesterDeps,
) -> tuple[CandidateArtifacts, TesterDeps]:
    """Bind all generic dispatches and transport the verified pin to owned producers."""
    verified = verify_limit_dispatch_admission(conn, approved, candidate, artifacts)
    if verified is None:
        return artifacts, deps
    pin, ex5, authority = verified

    def required_backtest(target, path, **kwargs):
        if _LIMIT_PROOF_KEYS.intersection(kwargs) or "pending_registry_authority" in kwargs:
            raise InputBindingError("LIMIT proof fields and pending custody are program-owned")
        if target is not approved or Path(path).absolute() != ex5:
            raise InputBindingError("LIMIT dispatch differs from the verified target or EX5 path")
        if (work := kwargs.get("cwd")) is not None:
            directory = Path(work)
            # A generic stage label is not a one-use dispatch identity.
            kwargs["cwd"] = directory.with_name(f"{directory.name}-limit-{uuid.uuid4().hex}")
        return deps.run_backtest_fn(
            target, path, **kwargs, pending_registry_authority=authority,
            require_limit_completion=True, expected_limit_ex5_sha256=pin,
        )

    return (replace(artifacts, verified_limit_ex5_sha256=pin),
            replace(deps, run_backtest_fn=required_backtest))
