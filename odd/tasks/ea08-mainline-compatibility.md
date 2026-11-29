# EA08 mainline compatibility and delivery
The authorized destination is main. Preserve the frozen EA08 RUN, mission evidence and unrelated work.

## Specs
S1. “Corregir la compatibilidad y después integrar” — “preservar el comportamiento STOP de main sin debilitar los controles LIMIT; verificar antes del merge. Sin nuevas campañas.”
S2. “comit, push merge, limpieza y demos cerrado el tema”.

## Tasks
- T1 [verified] — S1 — Restore exact STOP volume and prove legacy observer erasure and tester LIMIT behavior on the integration candidate; inline + independent verification. Commit: ad7f3a26.
- T2 [in progress] — S2 — Verify local gates, push, fast-forward main and confirm the remote; remove only disposable checkout(s), preserve evidence. Route: parent; commit: pending.

## Log
L1. Operator: “comit, push merge, limpieza y demos cerrado el tema”.
L2. Follow-up choice: “Corregir la compatibilidad y después integrar”. Same 35 tests on f611d93f: 35 passed; on EA08: 30 failed / 5 passed. Research branch backed up at 394a8c7b; main unchanged. The scratch baseline checkout was removed after verification.
L3. STOP identity restored in ad7f3a26. The shared-volume RED, the native-query diagnostic RED, 130 focused green tests, clean Ruff and diff checks, and two native XTIUSD fixture passes (final candidate, no campaign) cover the correction. Independent verifier: 19 offline tests plus positive and negative contrasts; all 39 hunks rewind to the exact original kernel and both original observation pins stand. The diagnostic-only extra chart query is gone. The research version and original rejected/unmeasured results were not rewritten.
L4. Separate pre-existing library check, not a STOP/LIMIT regression: `test_guidance_bad_run_fields_refuse_before_any_transport` had 11 passes and one failure on both the clean main baseline `f611d93f` and the committed candidate `ad7f3a26`, in separate locked environments. For `requested_inputs={}` the test expects a `config` refusal; the actual subset check accepts the empty subset, and this fixture is refused at `materialize`. Neither the test nor the client preflight changed in this branch. No assertion was skipped or modified to hide it.
