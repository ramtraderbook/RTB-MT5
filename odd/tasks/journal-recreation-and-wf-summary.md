# Agent-log recreation tolerance and walk-forward rejection detail
Program maintenance on branch fix/journal-recreation-and-wf-summary. Two independent fixes found during the tdi-ha-stoch RUNs (odd/tasks/run-eurusd-tdi-ha-stoch.md L7, T9).
No verdict, threshold or decisive-evidence semantics change.

## Specs

S1. Point 1 (user-approved recommendation): "Hacer que el programa siga la recreación del log del MetaTester por tamaño, igual que ya sigue el cambio de día. Hoy esa recreación corta el drive con `owned journal was truncated`, y fueron 3 paradas en misiones M30." Scope: the Model1 exploratory owned runner (orchestrator/producers.py exploratory dispatch), whose journal is hashed but never parsed. It must seal successfully when MetaTester recreates the same-name Agent log mid-run, using the same `replace` journal semantics the professional Model4 runner already uses. The default `append` mode of `seal_post_run_artifacts` keeps refusing a truncated or rewritten journal.
S2. Point 2 (user-approved recommendation): "Que el resumen del runner muestre la condición exacta que hizo fallar el walk-forward. Hoy dice \"detail unavailable\"". The closure Reason for `walkforward:rejected` must list each failed walk-forward condition with observed value and frozen limit (profitable_fold_fraction >= min, folds total net > 0, max_fold_profit_share <= max), read from the persisted walk_forward_results row and the pinned campaign walk_forward config only (display, no recomputation of the verdict). Missing or malformed evidence keeps the current fallback text.
S3. User constraint (verbatim): "soluciona los 2 puntos".

## Tasks

T1 | S2 | inline | done | 11533f4e. _walk_forward_detail() + hook; 3 tests (RED observed 2 failing, fallback kept); test_pipeline_summary 30 passed; --summary-only on real missions now prints e.g. "walk-forward failed: max_fold_profit_share: observed 0.6680; limit <= 0.65 (walkforward:rejected)"; MC detail unchanged.
T2 | S1 | inline | done | producers.py exploratory runner journal_mode="replace"; wiring test RED (KeyError) then GREEN; runner-level recreation test (append still raises truncated, replace seals) passes. exploratory runner replace journal mode + tests; append refusal pinned. Focused suites 770 passed, 3 deselected.
T3 | S1,S2 | verify | done | Independent verify: S1 met (journal hashed only, legacy append origins unchanged, replay hashes identical, no other Model1 owned append runner: driver smoke/IS/sensitivity/WF use SubprocessRunner). S2 blocker: empty fold list rendered total 0.00 instead of fallback; fixed (empty/non-list folds -> None) + verifier regression tests (empty folds, zero total with equal limits, append truncation/rewrite vs replace). Rerun 286 passed; ruff clean; real --summary-only USDJPY H4 Reason shows max_fold_profit_share 0.6680 <= 0.65.

## Log

L1. User request (verbatim): "soluciona los 2 puntos" (after the explanation of points 1 and 2 on 2026-11-10).
L2. Exploration: exploratory M1 runner producers.py:819-823 uses default append, no reader; its journal is only hashed into the receipt (producers.py:836-843, tester/exploratory.py:190-249). Professional runner already uses RotatingJournal replace (producers.py:162-176, 914-940). Walk-forward gate writes only `walkforward:rejected` (campaign/walk_forward_gate.py:573) and persists profitable_fold_fraction/max_fold_profit_share/fold_metrics (649-670).
L3. Verifier finding (S2): `fold_metrics_json="[]"` produced "total_net_profit: observed 0.00" instead of the fallback; corrected before delivery.
L4. Human (verbatim): "si. pero realizamos la suite o dis dle juio? que recomiendas?" -> recommended full suite, no Judgment Day. Full backend suite 2026-11-10: 14009 passed, 9 skipped, 15 deselected (1:42:41), exit 0 (backend/var/full-suite-20261110-journal-wf.txt). Merged to main and pushed.
