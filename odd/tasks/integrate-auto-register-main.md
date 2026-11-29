# Integrate the verified feature range into main

Integrate the existing feature branch into `main` under the operator's explicit authorization. GitHub is a private source-code backup; local gates are the acceptance authority. Preserve the original dirty worktree and exclude unclear, incomplete, personal and operational files.

## Authority and scope

- Destination: `https://github.com/ramtraderbook/RTB-MT5.git`.
- Branches: `feat/auto-register-final-results` and `main`, never `master`.
- Authentication: existing Git Credential Manager identity of the repository owner only.
- No force, history rewrite, branch deletion, indiscriminate staging, cleanup or discard.
- No MT5, campaigns, backtests, OOS, trading, or repeated native verification of identical files. RDD remains disabled/unmanaged.
- Fresh base: `5b573f052c6cdd6ab190567f09de51a9b552c41c`; feature: `ab7d02079b9961889d22d55137350436f8a769d7`.

## Tasks

- [x] T1 — Confirm live refs and publication policy. Feature is 21 ahead / 0 behind; main is an ancestor. GCM confirms push/admin permissions and `protected=false`. Both policy endpoints explicitly refuse unavailable private-repository features: `Upgrade to GitHub Pro or make this repository public to enable this feature.` No credential or protection change is needed.
- [x] T2 — Review the complete committed range, dependencies and secrets; complete required pure local integration gates and the authorized identity correction. Evidence and limits are recorded below. Existing native evidence is credited only for identical raw bytes.
- [x] T3 — Classify local pending documents and ODDs. Leave the dirty deferred register and Model1 planning revisions intact: the former adds links to an untracked, unfinished optimizer plan; approval of the latter's new scope was not independently reconciled. Leave the foreign Doctor record, unfinished optimizer tasks, three operational Turtle records, personal settings, generated frontend results, `HEAD/`, `NUL`, and database backup/hash pairs local. Only this integration record has clear provenance for a new documentation work unit.
- [x] T4 — Publish the authorized feature tip and fast-forward main. Normal GCM atomic publication succeeded for both branches, without rewriting history or bypassing protections.
- [x] T5 — Read back both live remote tips and synchronize exact tracking refs. Preserve excluded local files; disclose historical failed checks, targeted replacements and outstanding warnings.

## Initial evidence

The committed range contains 158 changed files, 184,054 additions and 383 deletions. Full content review and integration gates are pending; these figures are not acceptance evidence. Two loose remote refs were freshly synchronized without force or pruning. The original index is empty and main is not checked out elsewhere.

The earlier API 403 stop was caused by unavailable hosting-plan features, not missing access. The exact account plan label was not returned by GitHub; the feature restriction is explicit. Direct fast-forward is permitted by the operator's standing authorization, subject to the remaining local gates.

## Review and correction evidence

- Full range inventory: 21 original commits and 158 paths; 205 historical committed blobs (15,764,808 bytes) screened by sanitized credential/private-key heuristics, with zero candidates. This is bounded screening, not proof of secret absence. No dependency files changed; tip entries are regular `100644` text blobs. Large self-contained Archify diagrams are technical documentation, not operational test artifacts.
- Read-only semantic reviewers covered changed authoring/MCP/flow/native guards and storage/API/orchestrator/frontend boundaries. Large library modules were sampled at critical guards, not certified line-by-line. No confirmed candidate-caused blocker was reported; the required executable local gates remain the acceptance authority.
- The full-range whitespace check initially failed on three files. Commit `77ff531ba1edec4b850d1d50630081203fd6da70` (`chore: remove integration EOF whitespace errors`), parent `ab7d02079b9961889d22d55137350436f8a769d7`, removes exactly five empty EOF lines from `preview.py` and two library tests. Every earlier byte is unchanged in both stored LF and existing worktree CRLF forms. Full-range whitespace check then passed. This is not a Ruff formatter adoption or a behavioral correction.
- Original host `uv` is 0.12.17. Validation uses pinned 0.12.5 through an ephemeral tool cache without replacing the global tool, changing the Python 3.14 pin, or rewriting the lock. Integration test results are pending at this snapshot.
- The new integration task file was created intentionally by the parent; its appearance during the read-only inventory was not foreign concurrent work. The original unrelated dirty files remain excluded.

## Historical integration gate failure and authorized correction

The completed isolated backend suite reports **11 failed, 9183 passed, 14 deselected, 1634 warnings in 2486.13 seconds**. The agent runner timed out at 30 minutes while pytest continued; the terminal pytest summary was recovered afterward. The outer runner exit code was not recovered. No passing gate is claimed.

Read-only diagnosis classifies the failures:

- Five candidate-introduced ordinary-drive refusals: `driver._reused_target_magic()` checks the reporting design label before establishing library reuse. `CandidateArtifacts.design_id` is documented as optional/reporting-only, and the reuse seam promises unchanged ordinary authored behavior. This conflict must be resolved before publication; do not hide it by rewriting expectations.
- Three routing-only tests use `conn=object()`, which lacks the SQL interface required by the new pending-reuse guard. One telemetry test's input double lacks the already-required `workspace_root`. Their fixtures need narrowly justified updates without disabling real production authority checks.
- Two launcher tests encounter the unchanged base implementation's assumption that `.git` is a directory. A linked worktree has a `.git` file. This is an observed environment-triggered limitation, not evidence requiring a production lock bypass.

Migration, Ruff and frontend gates have not been certified. No whole-suite retry, native rerun, process signalling or source repair was performed during diagnosis. The operator explicitly authorized correcting the ordinary-drive identity-contract regression while preserving strict library-reuse controls. Implement only that bounded correction and faithful test-double updates; observe targeted RED/GREEN and the remaining local integration gates before publishing. Do not rewrite the ordinary-reporting assertions merely to hide the regression, bypass the session lock, or rerun completed native proof.

## Verified correction and local acceptance

Commit `278c848c5edc931f7e8c57656bf246fcb8e785e1` (`fix(orchestrator): preserve ordinary reporting-only design labels`), parent `77ff531ba1edec4b850d1d50630081203fd6da70`, contains exactly four files, 148 additions and 26 deletions. The real reuse authority now resolves the persisted candidate/design identity before comparing the optional reporting label. Proven absence of reuse preserves ordinary behavior; reused candidates still require the strict native identity, candidate-bound link, pending-marker refusal and immutable source/input/magic checks. Ordinary reporting assertions were not rewritten. Routing doubles now use a migrated in-memory SQLite connection, closed afterward; the telemetry double carries the already-required workspace field.

| Check | Observed result |
|---|---|
| New ordinary regression controls before the fix | 2 failed at the erroneous label guard; 13 existing identity cases passed |
| Six affected backend modules after the fix | 168 passed, 2 warnings |
| Clean-database migration gate | 6 passed |
| Ruff check and full-range whitespace | Passed; no formatter adoption |
| Pinned uv 0.12.5 and lock check | Passed; global uv and lock unchanged |
| Frontend locked install | `npm ci --ignore-scripts` passed |
| Frontend Vitest | 761 tests in 55 files passed, including final-results tests |
| Frontend lint and build | Passed; 7 lint warnings |
| Canonical-root isolated launcher controls | 2 passed, 32 deselected |

The full backend suite was not rerun: its historical 9183 passing results are not represented as a fresh whole-suite pass. The nine corrected cases were covered by targeted verification; the two launcher cases passed in the supported canonical-root environment. Launcher/test source differs between checkouts only by LF/CRLF conversion, with identical Git blobs and Python ASTs. This source-equivalence check does not reinterpret native raw-byte attestation or bypass the existing session lock. Both actual kernel header copies retain the qualified raw hashes.

The locked frontend dependencies report 3 vulnerabilities (2 moderate, 1 high); no dependency remediation was folded into this delivery. Starlette/httpx and pytest collection warnings remain disclosed. Native compilation, probes, smoke, semantics, backtests and campaign execution were not repeated. RDD remains off: the read-only assessment rated the four-file correction high risk because of the driver process boundary, and independent command verification plus structural readback were completed; no native review approval or receipt is claimed.

## Delivery record

The original feature worktree was fast-forwarded locally to `278c848c5edc931f7e8c57656bf246fcb8e785e1`, updating only the seven authorized correction/EOF paths. The two dirty documents, personal settings, native kernel headers, own integration record and all 252 untracked entries were preserved; the index was empty. Remote main and feature were freshly reconfirmed at the initial hashes before this local fast-forward.

The parent then switched the clean isolated worktree to `main`, fast-forwarded from `5b573f052c6cdd6ab190567f09de51a9b552c41c` to `278c848c5edc931f7e8c57656bf246fcb8e785e1`, and published both branches with one normal GCM-authenticated `git push --atomic`. Both updates succeeded; no force, rebase, amendment, merge commit, credential change or protection bypass was used. The integration preserves all 21 original commits plus the two bounded correction commits.

Fresh remote `ls-remote` independently returned `278c848c5edc931f7e8c57656bf246fcb8e785e1` for both `main` and `feat/auto-register-final-results`. An exact-ref fetch synchronized both `origin` tracking refs without force or pruning. This is the verified source-delivery checkpoint, not a prediction of the commit containing this closure document. The closure document is a separate selective documentation work unit; its final remote tip is read after publication and reported outside this frozen snapshot.

The original checkout remains on the feature branch with its two excluded dirty planning documents and private artifacts. Publishing this own integration record does not authorize publishing those files, repair the unknown original broker rejection cause, or convert technical authoring evidence into economic approval.
