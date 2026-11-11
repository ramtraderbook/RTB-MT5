# Tester log retention

Branch `feat/tester-log-retention` (worktree `../RTB-MT5-log-retention`). The program prunes
its research terminal's old MT5 tester journals by itself at the start of every drive, on any
machine, deterministically. Merge into main only while no RUN is active.

## Specs

- S1. General, not machine-specific: the terminal directory comes from the existing registry
  entry the drive already resolves (`--registry`/`--terminal-id`), never a hard-coded path.
  Nothing has to be installed or scheduled on a new machine.
- S2. Fixed, deterministic rule (no configuration, no heuristics): a file is a candidate only if
  it is a regular file (not a symlink/junction/reparse point) whose NAME matches
  `^(\d{8})(-[A-Za-z0-9._-]+)?\.log$`, whose 8 digits parse as a real calendar date, and that
  lives DIRECTLY in one of: `<terminal_dir>/Tester/logs/`,
  `<terminal_dir>/Tester/Agent-*/logs/`, `<terminal_dir>/Tester/Agent-*/logs/archive/`.
  It is deleted iff its name date is strictly earlier than `local_today - 2 days` (host-local
  date, matching MT5's rotation). Today, the two previous days and any future-dated name are
  always kept; so is the most recently modified `*.log` in each directory (watchdog
  `_log_tails` selects by mtime). Every directory from the terminal down must be a plain
  directory resolving in place (no junction/link anywhere). Everything else (other names, subdirectories, `Bases`, `MQL5`, reports,
  databases) is never touched. The program only ever reads today and +/-1 day
  (`flow/adapters.py:_smoke_log_snapshot`, `orchestrator/producers.py:_professional_journal_path`,
  `operator_jobs/watchdog.py:_log_tails`), so this deletes nothing it uses.
- S3. Never harms or slows a RUN: best-effort, every OSError per file is caught and recorded,
  the drive continues identically; it never raises into the drive, never changes the
  orchestrator's single-JSON stdout document, exit code, evidence or verdicts. Output only via
  logging (stderr), one summary line when something was deleted or failed, nothing otherwise.
  Only research-mode terminals under the existing research prefix are pruned, and only
  when QUIET: no other rtb.orchestrator process is alive, no terminal64.exe inside the terminal directory is running and no journal
  was written in the last 120 s; failed inventory or unreadable journals skip pruning
  (RotatingJournal rereads every day since its attempt began). On Windows deletion goes
  through a non-reparse handle whose final path must match the scanned directory.
- S4. Deterministic and auditable: candidates processed in sorted path order; the result
  reports deleted paths, bytes freed and failures.
- S5. Documented in CLAUDE.md as program behavior, plus a short note that `%TEMP%` scratch
  directories left by AI/agent sessions are outside the program and must be reviewed by hand.

## Tasks

- T1 (S1-S4) leaf module + hook at drive start + tests — route: inline (worker refused deletion tests) — commit: this branch
- T2 (S5) CLAUDE.md docs — route: inline — commit: this branch
- T3 verify (high risk: file deletion) — route: independent verifier — rounds: FAIL, FAIL, PASS (a3984ed2)

## Log

- L1 (user, 2026-11-11): "La solución uno me gusta, pero va a ser algo específico para esta computadora. Y si instala el proyecto en otra computadora, ¿qué va a pasar?... La solución debería ser general para el programa."
- L2 (user): "Sí, acepto. Trabaja en un work thread rama separado... no dañar el programa, no corromper, no hacer algo que ... haga que el run sea más lento, más complicado, que genere confusión, que sea ambiguo, que sea subjetivo. Todo debe estar determinista, ... de la misma manera. Siempre."
- L3: archive files observed named like `20261105-pre-donchian-mid-h1-091523.log`; orchestrator `main()` contract: EXACTLY one JSON document on stdout.
- L4: 197 tests passed (retention, orchestrator launcher/dry-compose/cli, permissions layering); ruff clean.
- L5: verifier round 1 FAIL (ancestor junction escape; watchdog newest-by-mtime evidence; silent dir failures). Fixed with regressions; 17 retention tests pass.
- L6: verifier round 2 FAIL (link-following mtime mismatch vs watchdog; silent mtime errors; timestamp-tie flaky tests). Fixed: follow-links stat, unreadable mtime blocks that directory and is recorded, explicit fixture mtimes; 19 tests pass x3.
- L7 (user): "lanzamos dia del juicio?" Judgment Day round 1: JD-A-001 (ancestor swap after scan) and
  JD-A-002 (concurrent drive can delete a live multi-day RotatingJournal day) CRITICAL; B-001..B-004
  informational. Fix: handle-based Windows deletion (jd-fix-agent) + quiet-terminal gate (parent;
  fix agent's blanket suspension rejected as defeating S1). 211 tests pass.
- L8: re-judge round 1: JD-A-001 verified by A and B; JD-A-002 verified by B, corroborated by A
  (post-exit dataset probes can exceed 120 s while the attempt's RotatingJournal is still live).
  Round 2 fix: skip when any other rtb.orchestrator process is alive. Live probe on this machine
  during an active RUN returned 'another rtb.orchestrator drive is running'.
- L9: structural guard test_rtb_orchestrator_never_imports_subprocess caught a subprocess import; inventory moved to existing rtb.process_inventory.list_processes(). 240 tests pass.
- L10: Judgment Day ESCALATED (JD-A-002: A corroborated twice; remaining synthetic case: live drive
  with undisclosed CommandLine). User: "si, dale soluciona lo que queda abierto..." Closure: any other
  python process with an empty command line counts as busy. RED 3 failed -> GREEN 39 passed; live
  machine: 34 python processes, 0 without command line.
- L11: closure verifier PASS with residual: process with empty path AND command line undetectable
  (16 live rows). Added read-only rtb.process_inventory.list_process_names() (ProcessInfo untouched);
  a python image name with unknown command line, or absent from the command snapshot, is busy.
  Live: the 16 hidden rows are all system processes (Defender, csrss, svchost, System...).
