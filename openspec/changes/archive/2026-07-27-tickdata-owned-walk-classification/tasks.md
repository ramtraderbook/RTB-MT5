# Tasks: Own the Walk's Entry Classification

## Review Workload Forecast

| Field | Value |
|-------|-------|
| Estimated changed lines | Production ~150, tests ~180, docs ~60, total ~390 |
| 400-line budget risk | Just under |
| Chained PRs recommended | No |
| Delivery strategy | single |
| Review authority | **Judgment Day** (blind dual review) |

Judgment Day despite being under 400 lines: this changes WHAT the
fingerprint covers and under which conditions it refuses — a
fidelity/completeness surface, which the standing rule puts in the
high-risk tier regardless of size. It is also the exact surface two
blind judges already found four defects in. The applying model is
excluded from the judging panel.

Single unit: F1 and F2 are one cause (§ Proposal, "The single cause")
and one rule closes both. Splitting would land a FIFO guard on top of a
classifier that still cannot tell a directory from a file.

---

## 1. The owned walk (`backend/src/rtb/tester/tickdata.py`)

- [x] 1.1 Replace the `os.walk(..., onerror=_raise_on_walk_error,
      followlinks=False)` traversal with the explicit `os.scandir()` LIFO
      stack walk in design.md § 2. Delete `_raise_on_walk_error` and the
      now-unused `os.walk` import path if nothing else uses it.
- [x] 1.2 Materialize the entry list INSIDE the `try` that wraps
      `os.scandir()` (design.md § 2) so a failure raised while the
      iterator ADVANCES is caught as well as one raised when the
      directory is opened. Comment that this is what `os.walk`'s
      `onerror` was covering and must not be lost in the move.
- [x] 1.3 Classify every entry from ONE `entry.stat(follow_symlinks=
      False)` inside a `try`, refusing on `OSError`. Apply the design.md
      § 1 rule in that order: reparse tag, `S_ISLNK`, `S_ISDIR`
      (descend), `S_ISREG` (candidate), else refuse.
- [x] 1.4 Use `getattr(st, "st_reparse_tag", 0)` rather than
      `Path.is_junction()`. Comment WHY (design.md § 1.1): `is_junction()`
      covers exactly one tag; a non-zero reparse tag covers the whole
      family, and the attribute does not exist off Windows.
- [x] 1.5 The refusal set is a positive allowlist — accept `S_ISDIR` or
      `S_ISREG`, refuse everything else, including kinds nobody
      anticipated. Comment the reasoning from design.md § 1.2 and name
      the in-repo precedents (`_ALLOWED_TESTER_INI_KEYS`,
      `TerminalConfig`'s `extra="forbid"`).
- [x] 1.6 Refusals apply anywhere under `bases/`, not only under a
      symbol-matching parent (design.md § 1.3). Each refusal message
      names the offending path and which rule fired.
- [x] 1.7 Use an explicit stack, never recursion (design.md § 2) — a
      typed refusal must not be traded for a `RecursionError` on a
      broker-controlled tree depth.
- [x] 1.8 Change NOTHING else: selection by parent-name casefold, the
      casefolded identity, the walk-root check, the zero-match refusal,
      the size caps, `_hash_streamed()`, sorting, the canonical JSON and
      the digest all stay exactly as they are.

## 2. Honesty pass (design.md § 3)

- [x] 2.1 Rewrite `snapshot_tick_dataset()`'s RESIDUAL note: the
      `DT_UNKNOWN` sliver is CLOSED and the note must say what now holds,
      not keep disclosing a gap that no longer exists. A stale disclosure
      misinforms exactly as much as an overclaim.
- [x] 2.2 Update the refusal list in that same docstring, the module
      docstring, and `TickDataUnavailableError`'s docstring in
      `backend/src/rtb/tester/errors.py` to state the allowlist rule.
- [x] 2.3 Restate the hardlink residual accurately: it cannot hide bytes
      from the fingerprint, because the bytes at the path where the entry
      was found are hashed regardless. It is a provenance caveat, not an
      under-coverage channel.
- [x] 2.4 Record the lstat-then-open TOCTOU residual from design.md § 4,
      and where it is already absorbed.
- [x] 2.5 Update `openspec/changes/campaign-tick-data-pinning/design.md`
      § 2.4 — its "Second disclosed residual" paragraph is now false.
      Replace it with a pointer to this change rather than deleting the
      history.

## 3. Tests (`backend/tests/test_tester_tickdata.py`)

- [x] 3.1 A non-regular file (FIFO) whose parent names the symbol
      refuses, and is never opened. On Windows `os.mkfifo` does not
      exist — build this by monkeypatching the module's own `os.scandir`
      to yield a fake `DirEntry` whose `stat(follow_symlinks=False)`
      returns an `st_mode` of `S_IFIFO`. State in the docstring why it is
      faked rather than skipped: a `pytest.skip` here would make the
      guard untested on the only platform that matters.
- [x] 3.2 An entry whose `lstat` raises `OSError` refuses — with a real
      matching file present elsewhere, so the pre-fix code would have
      SUCCEEDED. This is the F2 regression vector.
- [x] 3.3 A directory reported WITHOUT type information whose `lstat`
      says `S_IFDIR` is descended into and its cache files DO appear in
      the fingerprint (the positive half of F2 — closing it must not
      turn a real directory into a refusal).
- [x] 3.4 A non-zero `st_reparse_tag` refuses even when the tag is
      neither a symlink nor a mount point.
- [x] 3.5 A directory listing that fails PART-WAY (the iterator raises on
      its second `next()`) refuses — the drain-inside-the-try contract.
      NOTE: unlike 3.1/3.2, this test PASSES against the pre-change code
      too (`os.walk()`'s own `onerror` callback already covered a
      mid-listing failure — design.md § 2 says this coverage is "kept
      rather than lost in the move", not newly added). Preserved-
      behaviour test guarding the rewrite, not a regression vector for a
      defect that existed before this change.
- [x] 3.6 Behaviour preservation: an ordinary tree of directories and
      regular files produces the SAME matched set, canonical JSON and
      digest as before. The existing determinism, layout, symbol-matching
      and fail-closed tests MUST pass UNMODIFIED — if any needs editing,
      stop and report it rather than editing it.
      **Resolved by coordinator decision, not by silent edit.** One
      pre-existing test,
      `TestUnreadableSubtreeRefusesInsteadOfSilentlyOmitting::test_permission_error_during_walk_refuses_not_silently_omits`,
      was coupled to the OLD `os.walk` mechanism (it monkeypatched
      `tickdata.os.walk`'s `onerror` callback directly) rather than to
      the CONTRACT it guards (a directory that cannot be listed refuses
      instead of being silently omitted). Since `os.walk` is deleted from
      the module, that monkeypatch went inert. Per explicit coordinator
      instruction this was RE-POINTED, not retired: it now monkeypatches
      `tickdata.os.scandir` (reusing the `_make_intercepting_scandir()` /
      `_FakeScandirCM` harness already built for
      `TestPositiveAllowlistClassification`), renamed to
      `test_permission_error_during_scandir_open_refuses_not_silently_omits`,
      and its docstring updated to state it pins the scandir-OPEN
      failure path, distinct from the new
      `test_directory_listing_failing_partway_refuses` (task 3.5), which
      pins the separate mid-ITERATION failure path — neither supersedes
      the other. No other pre-existing test needed touching. Control-
      proved: with the fake forced to NOT raise, the test fails
      ("DID NOT RAISE TickDataUnavailableError"); restored, it passes.

## 4. Delivery gate

- [x] 4.1 `./.venv/Scripts/python.exe -m pytest --ignore=backend/tests/test_mcp_server.py -q`
      — 3513 passed, 7 deselected. GREEN.
- [x] 4.2 `ruff check .` clean. Do NOT run `ruff format`. — "All checks
      passed!"
- [x] 4.3 `pytest backend/tests/test_tester_tickdata.py -q -rs` — 32
      passed. NO test is SKIPPED on this host.
- [x] 4.4 Control-prove 3.1, 3.2 and 3.5 against the pre-change code: 3.1
      and 3.2 fail pre-change ("DID NOT RAISE TickDataUnavailableError")
      and pass post-change — genuine regression vectors. 3.5 passes on
      BOTH pre-change and post-change (see the note under 3.5 above);
      reported as such rather than forced to look like a third
      regression vector. The re-pointed 3.6 test was separately
      control-proved (fake forced not to raise -> fails; restored ->
      passes).

## 5. Judgment Day round 1 — confirmed fixes

Two blind judges reviewed this change; no CRITICAL. Fixes applied to the
confirmed findings only, one bounded correction round.

- [x] 5.1 **FIX 1** (both judges, false-refusal regression). Refusing on
      ANY non-zero `st_reparse_tag` refused Windows storage FILTERS that
      never redirect (`IO_REPARSE_TAG_DEDUP` — Windows Server Data
      Deduplication, a shipping Windows Server 2022 volume feature —
      WOF/system compression, cloud placeholders), turning a working MT5
      install into an unconditional refusal. Replaced with
      `_REPARSE_TAG_NAME_SURROGATE_MASK = 0x20000000`
      (`IsReparseTagNameSurrogate`): refuse only a tag that stands in for
      ANOTHER named path. design.md § 1.1 corrected (reasoning kept, not
      deleted — states what it got wrong). Tests: accept case
      (`test_non_name_surrogate_reparse_tag_is_accepted_and_hashed`,
      dedup tag `0x80000013`) and refuse case
      (`test_name_surrogate_reparse_tag_still_refuses`, mount-point tag
      `0xA0000003`). Both control-proved against pre-fix logic.
- [x] 5.2 **FIX 2** (both judges, root/loop classification drift). The
      walk ROOT (`bases_dir`) still used the swallowing
      `Path.is_dir()`/`.is_symlink()`/`.is_junction()` helpers the
      docstring claimed were gone, while the loop one directory deeper
      already used the module's own owned lstat rule. Factored the
      shared classification into `_refuse_if_name_surrogate_or_symlink()`,
      called by both the root (via one `os.lstat(bases_dir)`) and the
      loop (via `entry.stat(follow_symlinks=False)`), so the two can
      never drift apart again. `errors.py`'s `TickDataUnavailableError`
      docstring updated. Tests:
      `test_bases_dir_with_name_surrogate_reparse_tag_raises_unavailable`
      and `test_bases_dir_lstat_oserror_raises_unavailable`. Both
      control-proved against pre-fix logic.
- [x] 5.3 **FIX 3** (single judge, understated residual). The
      "Residual that DOES remain" paragraph in
      `snapshot_tick_dataset()`'s docstring said the lstat-then-open race
      was fully absorbed by `_hash_streamed()`'s `OSError` handler.
      Incomplete: that only covers a file VANISHING or becoming
      UNREADABLE. A SWAP (the classified regular file replaced by a
      symlink or a different file) is NOT detected — neither the
      stat-before-read loop's `path.stat()` nor `_hash_streamed()`'s
      `path.open("rb")` refuses it; both follow the link. Text corrected
      to state both halves.
- [x] 5.4 **FIX 4** (single judge, incomplete termination argument). "No
      cycle guard is needed: every link is refused..." does not cover a
      POSIX bind mount (a linkless, tag-less directory cycle that
      `S_ISDIR` classifies as an ordinary directory and pushes).
      Corrected in `tickdata.py` (~line 540) and design.md § 2 to state
      the real termination argument: the lengthening path eventually
      fails `os.scandir()` with `ENAMETOOLONG`, a typed refusal — not a
      regression, since the prior `os.walk()`-based code hit the same
      wall.
- [x] 5.5 **FIX 5** (single judge, test-helper fidelity). `_FakeDirEntry`
      accepted a `follow_symlinks` argument on `is_dir()`/`is_file()`/
      `is_symlink()` and ignored it — diverging from the real
      `os.DirEntry` contract, and dead code (no test in this module ever
      called them). Deleted rather than fixed, per "a fake that models
      less is safer than one that models wrong"; docstring rewritten to
      state the fake now exposes only `.path` and
      `.stat(follow_symlinks=...)`, the surface the production loop
      actually reads.
- [x] 5.6 **Coordinator-directed correction, same round.** The fix-agent
      initially treated
      `test_nonzero_reparse_tag_refuses_even_when_neither_symlink_nor_junction`
      as a pre-existing test outside its editing authority and stopped
      to report it (it asserted the now-refuted "any non-zero tag
      refuses" premise, using `IO_REPARSE_TAG_CLOUD` = `0x9000001A` — a
      tag that does NOT carry the name-surrogate bit and is therefore now
      correctly ACCEPTED, not refused). Coordinator confirmed via
      `git show origin/main:backend/tests/test_tester_tickdata.py` that
      neither the test nor its class exist on `main` — it was written by
      THIS change's own previous round, so correcting it was in scope.
      Repurposed (not deleted) as
      `test_unknown_tag_carrying_the_name_surrogate_bit_still_refuses`,
      now pinning the property design.md § 1.1 leans on hardest: an
      UNKNOWN reparse tag (`0xA0000FFF`, not any real documented Windows
      tag) that DOES carry `_REPARSE_TAG_NAME_SURROGATE_MASK` still
      refuses — the entire justification for checking a bit rather than
      an enumerated tag list. Docstring keeps the old assertion's
      provenance (record of the rule this change got wrong) and states
      explicitly that `0x9000001A` is now correctly accepted, so a future
      reader does not "restore" the old assertion. Control-proved: with
      the tag literal temporarily changed to `0x80000FFF` (bit clear),
      the test fails ("DID NOT RAISE TickDataUnavailableError"); restored
      to `0xA0000FFF`, it passes.
- [x] 5.7 Full delivery gate re-run after 5.1-5.6:
      `pytest --ignore=backend/tests/test_mcp_server.py -q` — 3517
      passed, 7 deselected, fully GREEN (no failures remaining).
      `ruff check .` — "All checks passed!".
      `pytest backend/tests/test_tester_tickdata.py -q -rs` — 36 passed,
      zero skips.
