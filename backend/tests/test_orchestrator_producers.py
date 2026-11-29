from pathlib import Path

from rtb.orchestrator.models import CandidateArtifacts


def test_candidate_artifacts_carries_optional_verified_limit_binary_pin():
    ordinary = CandidateArtifacts(Path('ordinary.ex5'), 'EURUSD', 'H1', 'a' * 64)
    assert ordinary.verified_limit_ex5_sha256 is None
    verified = CandidateArtifacts(
        Path('verified.ex5'), 'EURUSD', 'H1', 'a' * 64,
        verified_limit_ex5_sha256='b' * 64,
    )
    assert verified.verified_limit_ex5_sha256 == 'b' * 64
