# Releases

## Release record

| Version | Date | Tag | Notes |
|---|---|---|---|
| 1.0.0 | 2026-11-30 | `v1.0.0` | First public release; see [CHANGELOG](../CHANGELOG.md). |

Version 1.0.0 published this same repository with its full development history; no history
rewrite was needed. Before publication, a secret scan of all history and a privacy review of
issue and pull request texts found nothing serious. Known limitation: the `FRC-05` browser
check against real registered sources needs an isolated API with those sources and was not
run for 1.0.0; the controlled `F3` checks passed.

## Checklist for the next release

- [ ] Update `CHANGELOG.md`: move entries under the new version and date it.
- [ ] Bump the version in `pyproject.toml`, `backend/src/rtb/__init__.py`, `uv.lock` and
      `frontend/package.json`.
- [ ] Run the local gates from the [README](../README.md#testing-and-local-quality-gates), including the
      final-results browser suites described in
      [frontend/report/README.md](../frontend/report/README.md).
- [ ] Privacy: `backend/tests/test_public_privacy.py` must pass. Commits use the GitHub
      `noreply` email. Review new docs, fixtures and screenshots for account, broker-account
      or machine data that the test cannot recognize.
- [ ] Optional secret scan of new history, for example `gitleaks git . --log-opts="--all"`.
- [ ] Create an annotated tag `vX.Y.Z` on `main`, push it, and publish a GitHub release whose
      notes come from the changelog entry.
