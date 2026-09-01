"""Sanctioned HTTP mutation policy for the operator API."""

SANCTIONED_MUTATION_ROUTES = frozenset(
    {
        ("/audits/run", "POST"),
        ("/campaigns", "POST"),
        ("/campaigns/{campaign_id}/bind", "POST"),
        ("/candidates/{candidate_id}/drive", "POST"),
        ("/candidates/{candidate_id}/tick-divergences/{incident_id}/decision", "POST"),
        ("/candidates/{candidate_id}/screening/decision", "POST"),
        ("/candidates/{candidate_id}/staged-executions", "POST"),
        ("/approved-packages/{approved_package_id}/export", "POST"),
        ("/campaigns/{campaign_id}/research-requests", "POST"),
        ("/research-requests/{request_id}/advance", "POST"),
        ("/operator-jobs/{job_id}/recover", "POST"),
    }
)
SANCTIONED_READ_ONLY_POST_ROUTES = frozenset(
    {("/execution-profiles/compatibility", "POST")}
)
FORBIDDEN_MUTATION_METHODS = frozenset({"PUT", "PATCH", "DELETE"})

__all__ = [
    "FORBIDDEN_MUTATION_METHODS",
    "SANCTIONED_MUTATION_ROUTES",
    "SANCTIONED_READ_ONLY_POST_ROUTES",
]
