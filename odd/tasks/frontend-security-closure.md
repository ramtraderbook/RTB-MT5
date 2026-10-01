# Close frontend dependency risks and warnings

## Authority and boundaries

The operator authorizes updated npm audit evidence (all dependencies and production separately), public npm registry/official advisory queries, minimum compatible patches, seven source-level warning corrections, frontend verification and exactly one complete local backend suite. No force, major migration, broad upgrades, disabled rules, weakened tests, strategies, library development, MT5, campaigns, backtests or OOS. Consult only for incompatibility, unclear unmitigated risk or a failure requiring scope expansion. RDD remains disabled/unmanaged.

Branch: `fix/frontend-security-closure`, clean from live main `488323848612b2e1e9ab86e53541a59d751e4681`. Preserve the original checkout's unrelated dirty documents and private files. The operator explicitly accepted segmented backend verification and authorized selective commits, fast-forward integration into main and normal GCM push to `https://github.com/ramtraderbook/RTB-MT5.git`. Preserve the complete run's exit 1 and its coherent single-case diagnostic; do not claim a complete green run or repeat any suite.

## Tasks

- [x] T1 — Record fresh full and production npm audit results, advisory exposure and minimum compatible fixes; verify the seven warning locations.
- [x] T2 — Apply minimum compatible dependency patches and verify lockfile consistency without broad or forced upgrades.
- [x] T3 — Remove the seven warnings through minimal source/test changes, preserving assertion strength and lint rules.
- [x] T4 — Record post-change frontend gates and the operator-accepted segmented backend evidence: complete run exit 1, mixed-checkout diagnosis and coherent single-case exit 0. No further complete run is authorized or claimed.
- [x] T5 — Record limitations and before/after vulnerability counts; selectively commit, fast-forward integrate and publish after explicit segmented-evidence acceptance, then read back the live remote hash. Verified work-unit checkpoint: `82c6480002fef0d3fbc8138f43877a0a87bbcf59`.

## Routes and review workload

Delegated direct: one read-only mapper, command verifier for audit evidence, one bounded writer for compatible patches and three warning files, then independent verification. Parent owns Git delivery. Forecast: fewer than 150 authored lines plus generated lockfile changes; work-unit commits keep corrections and relevant evidence together. No SDD or native review is introduced.

## Known environment constraint

Linked worktrees have a `.git` file, while the unchanged optional session launchers require a `.git` directory. Do not weaken the lock or deselect tests. The complete backend run can use the canonical original checkout only after proving its backend/tests/scripts match the candidate. Frontend verification runs against the actual corrected candidate. The complete backend invocation uses canonical test files and candidate backend imports: package-sourced report assets therefore resolve to the candidate, while test-file-relative reads remain canonical. Those latter assets are unchanged by this feature. Only the unused `final-results/page.js` helper removal among the mapped warning changes is backend-served. Verify and record actual imports, roots and native exclusions before launch.

## Evidence

Fresh baseline on 2026-09-30: full `npm audit --json` exits 1 with 3 vulnerable packages (2 moderate, 1 high); production `npm audit --omit=dev --json` exits 0 with zero vulnerabilities. `npm ls --all --json` exits 0 and confirms locked/installed Vitest and mocker 4.1.10, Undici 7.29.0 through jsdom 29.1.1. Lint exits 0 with exactly seven warnings; this is a warning baseline, not behavioral test RED. Raw audit output, exits and timing are retained outside Git in `rtb-security-closure-20260930/gates`.

Minimum compatible fixes: Vitest and `@vitest/mocker` 4.1.11, Undici 7.29.1. Public npm metadata confirms Node 24.14.1 compatibility and existing constraints (`vitest ^4.1.10`, jsdom's `undici ^7.25.0`) admit these versions without a jsdom or manifest upgrade. Target only these resolutions and mandatory same-version Vitest companions; reject unrelated churn or major migrations.

Eleven unique official advisories were fetched successfully: [Vitest/mocker arbitrary file read](https://github.com/advisories/GHSA-82fw-gwwq-j7x9) requires redirect-mock registration (unauthenticated standalone HMR versus token-authenticated browser RPC); this project uses neither standalone mocker nor browser mode. Undici advisories [3wwx](https://github.com/advisories/GHSA-3wwx-pv8p-q78v), [rfgv](https://github.com/advisories/GHSA-rfgv-xxqx-mfg5) and [rx4f](https://github.com/advisories/GHSA-rx4f-c7p8-82vq) concern malicious WebSocket responses/close handling; jsdom directly constructs Undici WebSocket, so external or compromised dev/CI endpoints remain relevant. [pmjh](https://github.com/advisories/GHSA-pmjh-fq2x-6v4x), [r53p](https://github.com/advisories/GHSA-r53p-7pc4-xj5r), [3xpg](https://github.com/advisories/GHSA-3xpg-4rpp-hhhm), [2jfj](https://github.com/advisories/GHSA-2jfj-6hjv-fm6j), [2gqq](https://github.com/advisories/GHSA-2gqq-gqf2-x968), [w293](https://github.com/advisories/GHSA-w293-vg96-wgc3) and [8436](https://github.com/advisories/GHSA-8436-99hf-9mmv) require specific retry, decompression, cache/dump interceptor or BalancedPool TLS conditions, not demonstrated in inspected application code. All listed Undici findings are fixed in 7.29.1. Development dependency status is not a reason to dismiss the risks; tests have no blanket network isolation. Audit package counts are not advisory or browser-bundle counts.

Warnings: four unsafe optional dereferences in `CandidateDetailPage.test.tsx`, a mid-file BOM and unused import in `refinement.test.mjs`, and an unused helper in `page.js`. Preserve request-body/header equality assertions. No rules, configuration or tests will be disabled. This baseline preceded the backend attempt; its current result is recorded below.

## Applied correction and writer checks

The first targeted `npm update` selected Undici 7.30.0 and three unnecessary transitive minor updates. That uncommitted resolution was rejected. A separately diagnosed two-phase npm install temporarily constrained the direct Vitest version and four transitive versions, then restored the original manifest byte-for-byte and reconciled its original metadata. No override policy or manifest change remains. The final generated lock changes exactly nine existing nodes: the eight Vitest-family packages to 4.1.11 and Undici to 7.29.1. No package was added or removed; jsdom, React, Vite and the unrelated transitive versions remain unchanged.

Two explicit missing-POST guards now cover the four unsafe request dereferences. Exact request URL, body and header assertions remain. The mid-file BOM, unused import and unused page helper were removed; no lint rules or test configurations changed. Final tracked delta: four files, 59 additions and 59 deletions (47/47 are generated lock changes).

Writer verification against the corrected candidate: `npm ci --ignore-scripts`, full and production audits, installed-tree `npm ls`, zero-warning lint, 761 tests in 55 files, and build all exited 0. Both audits report zero vulnerabilities. Original manifest SHA-256 remains `9fec216a16bbbdf6c281fbd0305a09cd559b44b7633aaac9915d28c2df63673d`. Logs are in `gates/writer-2/` outside Git.

RDD remains off. Read-only assessment was unavailable because the new own ODD file is untracked; verification therefore follows the fail-closed independent-verifier plan, not a fabricated low-risk classification or review approval. Independent full/production audits and zero-warning lint subsequently passed, with source/assertion and lock-scope readback confirmed.

## Historical backend invocation incident

The single authorized attempt exited naturally with code 2 during collection: 12 errors, 14 native tests deselected, 6 warnings, zero test execution. Every error was `ModuleNotFoundError: No module named 'backend'`. The outside-Git runner imported the candidate correctly but omitted the canonical checkout root from `sys.path`; script-mode Python used the runner directory instead. This is an invocation mistake, not evidence of a project regression. A separate read-only diagnosis confirmed the eight direct missing namespace imports and four transitive errors. No tests were retried and no project source was changed to address it.

At invocation preflight, both checkout HEADs were `488323848612b2e1e9ab86e53541a59d751e4681`, with no backend/script differences from that commit. The intended corrected command is direct pinned `python -m pytest -q` with the candidate-source path override and per-process `PYTHONPATH` including the canonical root. Existing native exclusions remain unchanged. The original logs and exit record are retained in `gates/final/`.

The operator explicitly authorized one corrected complete invocation after this failed collection attempt. Preflight must verify effective imports, canonical test root, candidate asset paths and pinned environment before launch. Use a separate `gates/final-corrected/` admission marker, stdout/stderr and real exit record; leave `gates/final/` untouched. A tool timeout never authorizes another launch. No program or test exclusions may be changed, and identical frontend checks are not repeated. If the corrected run passes, conditional selective delivery may continue; if it fails, diagnose only its failing cases and report without another automatic complete run. No complete backend pass or publication is claimed.

## Corrected complete run — failed result, accepted segmented evidence

The corrected direct CLI invocation completed naturally with exit 1: **9195 passed, 1 failed, 14 deselected, 1634 warnings in 2424 seconds**. Supervisor elapsed time was 2441.67 seconds. This was the sole full run launched under the corrected authorization; no timeout caused a relaunch. Git preflight ambiguity and CRLF/LF source checks were resolved before admission, without editing project files. Imports and package asset roots were verified; native raw kernel hashes and all original evidence remained preserved.

The sole failure is `backend/tests/test_tracking.py::TestRepoRootAnchoring::test_default_root_is_the_real_repo_backend_var_mlruns`: the canonical test file derives the canonical checkout path, while the intentionally imported candidate tracking module derives the candidate checkout path. Evidence is retained in `gates/final-corrected-approved/`, including the natural exit record and unchanged preservation comparison. The full-suite gate remains failed. The sole failed case was independently executed once with the candidate test and module both sourced from the candidate checkout: **1 passed in 1.70 seconds, exit 0**, with no warnings reported. Fresh import verification confirmed Python 3.14.4 and both file locations. Both expected and actual paths were the candidate checkout's `backend/var/mlruns`. The authorized before/after statuses and file hashes matched; logs and exact arguments are retained in `gates/tracking-diagnostic/`. This confirms a mixed-checkout verification-environment mismatch, not a required program correction. The targeted pass does not supersede the complete run's exit 1. The operator subsequently accepted this segmented evidence and explicitly authorized selective publication without another complete run. The complete run's exit 1 remains part of the delivery record.

## Accepted publication checkpoint

Work-unit commit: `82c6480002fef0d3fbc8138f43877a0a87bbcf59` — `fix(frontend): patch dependency risks and clear lint warnings`. Exactly the four checked frontend files and this feature's evidence document were committed. Main was integrated with `git merge --ff-only`; the normal atomic push used the existing `manager` credential helper and unchanged authorized origin. Fresh live readback confirmed both remote main and `fix/frontend-security-closure` at this commit.

The four source raw hashes matched the complete-run and diagnostic preservation snapshots before staging. The source Git blobs were independently qualified:

| Path | Qualified Git blob |
| --- | --- |
| `frontend/package-lock.json` | `713bab4f277c84fe2b226aa29ee11a7ccf9dbe25` |
| `frontend/src/pages/CandidateDetailPage.test.tsx` | `fab65fb18eef0fcb33f49e6562c43ba53811bb34` |
| `frontend/report/final-results/refinement.test.mjs` | `b54dc0f547a1064a062dce51d7a68e7f6df846e9` |
| `frontend/report/final-results/page.js` | `575e8c50f41480fea00d71409a5d709889b65c36` |

Full dependency audit: **3 to 0 vulnerable packages**; production audit remains zero. Frontend lint: **7 to 0 warnings**. Frontend tests: **761 passed in 55 files**; build passed. The complete backend record remains **9195 passed, 1 failed, exit 1**, with **14 native exclusions and 1634 warnings**; its coherent single-case diagnostic is **1 passed, exit 0**, without a program change. No complete green backend run is claimed or scheduled. RDD remains disabled/unmanaged; no native MT5, campaign or OOS operation was performed.

The original checkout retains its feature branch, unrelated document changes and private/untracked files; none was included in publication. This closure document records the already-read-back work-unit checkpoint rather than attempting a self-referential final commit hash. A documentation-only closure commit and its final remote readback follow without repeating any suite.
