# Prevent Unattended Runner Output Collision

## Objective

Make `scripts/run_unattended_mission.py` fail closed before creating mission authority, launching stdio/MT5, or writing artifacts when the invoking process redirects stdout or stderr onto either runner-owned output path. Preserve normal redirection to unrelated files and the existing atomic evidence publication contract.

## Evidence

- The USDJPY mission completed and submitted its native terminal result, but final evidence publication failed with Windows `Access denied` because shell stdout was redirected to the configured `evidence_path` while `write_evidence()` attempted `os.replace()` onto that open file.
- The same invocation redirected stderr to the configured `stderr_path`, creating a second competing writer.
- Recovered evidence is preserved separately; this change prevents recurrence and never alters the rejected campaign.

## Work units

### 1. Specify and test the fail-fast boundary

- [x] Prove a portable-enough same-file identity check for open stdout/stderr handles and configured paths on supported Windows/Python 3.14, with a safe fallback for non-file streams. Measured on the target NTFS host: `os.fstat(fd)` and `os.stat(path)` agree on non-zero `(st_dev, st_ino)` for an open redirected regular file and its hard-link alias; current harness stdout/stderr are non-regular `(0, 0)` streams.
- [x] Add tests that reproduce stdout→evidence, stderr→stderr, and cross-stream/output aliasing before any `_run`, stdio, or evidence write.
- [x] Preserve ordinary stdout/stderr capture and redirection to unrelated paths.

RED observed (guard absent), 14 failed / 3 passed on the new selection; GREEN after
implementation, 17 passed. Aliases covered in-process against real fd 1/2 (`os.dup2`)
for all four combinations, a hard-link alias, and a symlink alias; all four
combinations are also driven through a real subprocess with shell-style
redirection. Preservation is pinned by redirecting either stream onto an unrelated
file (which must still receive later writes) and by a pipe on fd 1.

### 2. Implement the output ownership guard

- [x] Validate output stream ownership immediately after config loading and before `_run()`.
- [x] Produce a clear `ConfigError` naming the colliding stream/path and instructing callers to let the runner own configured output files.
- [x] Keep the existing atomic evidence writer unchanged unless tests prove a narrower correction is necessary.

`_refuse_output_collisions(config)` is called in `main()` directly after
`load_config()` and before `asyncio.run(_run(config))`. It compares regular-file
`(st_dev, st_ino)` identities for raw fds 1/2 against `evidence_path` and
`stderr_path`, treats missing targets, non-regular streams/fds, and either field
zero as unavailable (never as a match), and additionally refuses
`evidence_path == stderr_path` (by normalized path or by shared inode).
`write_evidence()` is unchanged.

### 3. Verify and deliver

- [x] Run focused runner tests, affected checks, Ruff, and diff validation.
- [x] Obtain independent read-only verification of behavior and regression coverage. Independent result: 53 focused runner tests passed; 66 runner/stdio/clean-startup tests passed; Ruff and diff-check passed; import probes resolved both `rtb` and the runner inside this sibling worktree. After a wording correction, the verifier reran 53 focused tests and Ruff clean. The full non-live suite passed 8,408 tests with 16 deselected and 1,634 warnings in 30:02 after excluding one linked-worktree-only parametrized test; both excluded launcher cases pass in the primary checkout (2 passed in 3.32s). No product failure remains.
- [x] Commit and push `fix/unattended-runner-output-collision`. Implementation work unit: `13777771` (`fix(runner): refuse output stream collisions`), published to `origin/fix/unattended-runner-output-collision`.

## Constraints

- No campaign, MT5, database, or mission execution.
- No mutation of prior pilot evidence or global binding.
- No unrelated final-results changes from the parent worktree.
- Behavior and tests ship together in one cohesive implementation commit; a follow-up tracker-only commit records the immutable implementation SHA after publication.

## Known environmental failure

`test_isolated_launchers_import_their_sibling_boundary_from_any_cwd` requires the checkout's `.git` to be a directory. A linked Git worktree exposes `.git` as a file pointing at the common directory, so both parametrizations refuse before their intended assertion. The exact test passes from the primary checkout (2/2); the sibling full suite excluding only that node passed 8,408 tests. This predates and does not touch the runner-output guard.
