# Public release readiness

Prepare the private RTB-MT5 repository to become public: audit and reorganize
documentation, prevent private/personal data exposure, inventory the EAs and
results that would become public, refresh CLAUDE.md and README, and prepare a 1.0 version.

## Specs

- S1 "Tenemos muchos doc. realiza una auditoria profunda a todos estos docs para saber si son documentos utiles o ya no. posiblemente son documentos de implementaciones que ya las hicimos.... todos los dos que ya no consideres utiles podemos mover a una carpeta ADR (ejemplo!! tu toma la mejor decision). mira que documentos consideras actualizar, unificar, borrar, organzar en carpetas.... no quiero tener tantos documentos que ya no utilizamos ni utilizaremos en el futura, ni documentos basuara/ruido que causen confusion..."
- S2 "Verificar profundamente que claude.md este actualizados el estado actual del programa."
- S3 "Actualizar README al estado actual del programa y si puedes poner imagenes del progrma pues mucho mejor...."
- S4 "tener todo listo para versionar el programa cuando lo hagamos publico (ejemplo 1.0)"
- S5 "revisar que todo este bien, todo los documentos organizdos y bien explicados y que no expongamos datos privados y personales. y saber el detalle de las EA y sus resultados que se expondran publicamente...."
- S7 Results: "Todos, saneados" — publish every research result, without broker, server, account or private path data.
- S8 EA source: "Todas" — every EA source is published. License: "AGPL-3.0". Git history publication: "dejemos este tema pra el final, para decidir al final".
- S6 Making the repository public is NOT part of this work; it stays the user's decision after recommendations ("luego vamos con tus recomendaciones").

## Tasks

- T1 [S1] Docs audit (read-only) — done (L3)
- T2 [S5] Privacy/secret audit of working tree and git history — done (L4)
- T3 [S5] EA and results exposure inventory — done, partial ledger (L5)
- T4 [S2] CLAUDE.md accuracy audit against code — done (L6)
- T5 [S5,S7] Sanitize tracked text outside docs/: remove the real MT5 login, workstation usernames, broker/server/account identity and private terminal paths from odd/**, openspec/**, strategies/**, backend/mql5/** docs, the test fixture and the config template — route: worker W1 — pending
- T6 [S1,S5,S8] Reorganize docs/ and design/: docs index, archive completed material under docs/archive/, sanitize docs/, fix references; add research/README.md EA ledger — route: worker W2 — pending
- T7 [S2] Lean CLAUDE.md rewrite; history moved to docs/archive — route: worker W3 (after T6) — pending
- T8 [S3,S4] README rewrite with screenshots; AGPL-3.0 LICENSE, CHANGELOG, 1.0.0 version, SECURITY/CONTRIBUTING — route: worker W4 (after T6) — pending
- T9 [S6] Final recommendations; git-history publication decision deferred by the user — pending

## Log

- L1 User request (verbatim): "Quiero que mi repositorio que eta privado pase a publico. pero antes necesitamos revisar que todo este bien, todo los documentos organizdos y bien explicados y que no expongamos datos privados y personales. y saber el detalle de las EA y sus resultados que se expondran publicamente.... para lo cual vamos a trabajar en lo siguiente y luego vamos con tus recomendaciones para alcanzar el objetivo propeusto... 1. Tenemos muchos doc. realiza una auditoria profunda a todos estos docs para saber si son documentos utiles o ya no. posiblemente son documentos de implementaciones que ya las hicimos.... todos los dos que ya no consideres utiles podemos mover a una carpeta ADR (ejemplo!! tu toma la mejor decision). mira que documentos consideras actualizar, unificar, borrar, organzar en carpetas.... no quiero tener tantos documentos que ya no utilizamos ni utilizaremos en el futura, ni documentos basuara/ruido que causen confusion... 2.Verificar profundamente que claude.md este actualizados el estado actual del programa. 3.Actualizar README al estado actual del programa y si puedes poner imagenes del progrma pues mucho mejor.... 4.tener todo listo para versionar el programa cuando lo hagamos publico (ejemplo 1.0)"
- L2 Initial facts: 2173 tracked files; markdown concentrated in openspec/changes (449), odd/tasks (205), openspec/specs (60), docs/ (~40 + diagrams/evidence/plans/improvement-handoff), strategies/ (per-strategy READMEs). Current branch perf/strategy-library-verified-cache carries unrelated uncommitted work that must not be touched.
- L3 Docs audit: keep core docs/ references; archive completed plans/handoffs/delivery/evidence, odd/tasks closures and openspec/changes (already archive-like); openspec/specs is canonical; tests cite some odd/tasks files, so moves must update those tests; no blanket deletion; Spanish/English mix.
- L4 Privacy audit (verify, read-only): BLOCKERS — a real 10-digit MT5 demo login with broker details in docs/ROADMAP.md:440,2486 and backend/tests/test_profile_capture.py:202 (tree + history); two personal non-noreply emails in author/committer headers and in nine attribution trailers (history). SHOULD-FIX — workstation username paths in config/research-eurusd-h1-bb-atr-is-001/profile-preparation.template.json:9 and design/final-results-redesign/capture-routed.cjs:13 (history also had .atl/skill-registry.md); config/terminals.yaml broker-identifying terminal names; broker labels in two test fixtures. No credential files, databases or .ex5 ever committed. Untracked local dirs (.worktrees, .playwright-mcp, .rtb-oos-visual-check, .agents, .claude/skills) not ignored. Recommendation: publish a sanitized snapshot with fresh history.
- L5 EA/results exposure: no tester HTML tracked. Results are exposed through 91 odd/tasks/run-*.md closures (metrics, verdicts, broker/server/account currency, terminal paths) and docs. Confirmed actual APPROVED_FOR_DEMO: USDJPY H1 Momentum Stoch (run-eurusd-sqx-1103-momentum-stoch.md:34) and XAUUSD H1 MACD-RSI v4 (run-xauusd-h1-macd-rsi-v4-library.md:30); one CANDIDATE_POSITIVE_INCONCLUSIVE (USDJPY H4 Double MACD). Source exports: 17 under strategies/, more under backend/mql5/strategies/. Ledger is a sample, not exhaustive.
- L6 CLAUDE.md audit: 3,832 lines; facts verified (6 roots, ports, pins, .pi pause); stale: package map misses strategy_library, mission, telemetry, causality, requests and several root modules; migration prose stops at 064 while tuple ends at 098; Phase status outdated; 330-file ruff count dated; large historical narrative and duplicated rules (intent confirmation x5). Proposed lean outline: purpose/safety, workflow and stops, toolchain/commands, package map, testing, links, limitations.
- L7 User decisions: history "dejemos este tema pra el final, para decidir al final"; results "Todos, saneados"; EA code "Todas"; license "AGPL-3.0".
- L8 Work happens in worktree .worktrees/public-release on branch docs/public-release-1.0 from main f611d93f. Broker name occurrences (Darwinex, ~175) remain in code/tests/config (terminal ids) and are a residual to decide with the history question; documentation text is sanitized.
