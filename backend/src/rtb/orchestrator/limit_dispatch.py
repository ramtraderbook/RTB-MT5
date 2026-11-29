"""Read-only verification of a selected, observer-baked LIMIT build.

This verifies the generation and staged artifact identities, not the readiness
of an operator job or permission to dispatch it. The driver must obtain the
candidate, design and staged evidence from its own authority before calling.
"""
from __future__ import annotations

import hashlib
import json

from rtb.flow.limit_requirements import bind_baked_limit_source
from rtb.flow.models import StrategyDesign
from rtb.storage.generation_attempts import GenerationAttemptRepository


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
