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
L5. Full offline backend suite, same session, separate locked venvs: candidate `9220ad22` 14,429 passed / 4 failed / 9 skipped; clean main `f611d93f` 14,308 passed / 4 failed / 9 skipped. The four failed node IDs are identical on both (two `test_doctor.py::test_doctor_professional_capture_persists_the_canonical_funnel` cases, `test_storage_schema_migration_097.py::test_upgrade_widens_only_the_candidates_check`, and the library preflight case in L4), so they are pre-existing on main, not introduced by EA08. They were not modified, skipped or waived. Live/real-terminal tests are deselected by default; the native XTIUSD LIMIT checks ran separately (L3).
