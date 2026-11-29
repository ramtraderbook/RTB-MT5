# EA08 mainline compatibility and delivery
The authorized destination is main. Preserve the frozen EA08 RUN, mission evidence and unrelated work.

## Specs
S1. “Corregir la compatibilidad y después integrar” — “preservar el comportamiento STOP de main sin debilitar los controles LIMIT; verificar antes del merge. Sin nuevas campañas.”
S2. “comit, push merge, limpieza y demos cerrado el tema”.

## Tasks
- T1 [in progress] — S1 — Restore exact STOP volume and prove legacy observer erasure and tester LIMIT behavior on the integration candidate; inline + independent verification. Commit: pending.
- T2 [pending] — S2 — Verify local gates, push, fast-forward main and confirm the remote; remove only disposable checkout(s), preserve evidence. Route: parent; commit: pending.

## Log
L1. Operator: “comit, push merge, limpieza y demos cerrado el tema”.
L2. Follow-up choice: “Corregir la compatibilidad y después integrar”. Same 35 tests on f611d93f: 35 passed; on EA08: 30 failed / 5 passed. Research branch backed up at 394a8c7b; main unchanged. The scratch baseline checkout was removed after verification.
