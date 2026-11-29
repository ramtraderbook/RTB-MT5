# Serve the EA catalogue without re-verifying unchanged evidence
Branch: `perf/strategy-library-verified-cache` (from the restored local view `b6ec72fc` + block repair `c6f4e349`); delivery: local commits, local API restart; no push/merge requested.
Checks: pinned Python 3.14/pytest + Ruff, byte-identical HTTP response vs. previous code, read-only timing of `GET /strategy-library?include_sources=true`.

## Specs

- S1. “vamos soluciona!!: Conclusión: para bajar el tiempo hay que dejar de recomprobar la misma evidencia y de reabrir los 152 orígenes en cada petición. Un caché tendría que invalidarse si cambia la evidencia o si aparece una actualización pendiente; si no, podría mostrar como calificada una versión que ya no lo está. Achicar el JSON ayuda poco, porque el servidor seguiría haciendo el mismo trabajo.”
- S2. Constraint from the previous feature (strategy-catalogue-summary L16, user: “no me gusta nada, regresa a la version anterior”): the `/strategies` page and the API response shape stay exactly as today. For unchanged inputs the response bytes must be identical to the uncached code; only the time changes.
- S3. Invalidation (from S1): a cached durable-evidence result or origin check is reused only while every file/directory it depended on is unchanged (presence, identity, size, modification time), including any new commit, head, intent or evidence file, and while the signer/authority configuration is unchanged. Any change, error or pending intent recomputes through the existing full verification; failures and refusals are never served from cache as success.

## Tasks

- [x] T0 — S2 | Parent: branch from the restored view and commit the block-position repair | `c6f4e349`.
- [x] T1 — S1, S3 | Worker A: process-local, bounded, thread-safe cache of successful durable version loads (`authority.py` / `source_resolution.py` / `preview.py` durable discovery), with RED/GREEN invalidation tests. | `406368a6`; unreadable-record fix `d07c2a93`.
- [x] T2 — S1, S3 | Worker B: per-origin cache of the open/schema validation (`catalogue_origins.py`, `require_library_tables`) keyed by database file and sidecar identity, with RED/GREEN invalidation tests. | `7c582dea` (incl. unreadable-schema reason parity).
- [ ] T3 — S1–S3 | Parent + independent verifier (Risk item 2: skips re-verification of signed evidence; item 4: concurrent API requests): integrate, byte-identical comparison, timings, focused suites, commit.
- [ ] T3b — S1 | Worker: profile the warm candidate and cut the remaining dominant cost under S2/S3.
- [ ] T4 — S1 | Parent: restart only API 8010 and measure the live page.

## Log

- L1 (user): “vamos soluciona!!: Conclusión: para bajar el tiempo hay que dejar de recomprobar la misma evidencia y de reabrir los 152 orígenes en cada petición. …” (full text in S1).
- L2: Baseline profile (read-only, TestClient + cProfile): 6.65 s / 6.87 s, 1,323,700 bytes, 224 groups, 221 version entries. Durable discovery 3.23–3.27 s (70 loads, 1,320 signature reads/verifications over 1,112 files; HMAC itself 36–39 ms; `authority.py:925 load` 2.9 s, `_latest` 2.0 s, `_read_blob_bytes` 0.9 s). Origin federation 2.44–2.68 s across 152 origin databases; `catalogue_origins.py:218 open_origin` 1.5–1.6 s, of which `require_library_tables` 1.2–1.3 s. Final-verdict links 0.27–0.35 s; Pydantic 22–30 ms. Live HTTP 7.7–9.1 s.
- L3: Independent verify (committed 406368a6): S2 met — base and candidate 1,323,700 bytes, identical SHA-256 44a6f5ee…, cold and warm; 4 concurrent warm identical; research.db hash unchanged. S1 partial — warm 6.15/7.39 s base vs 4.90/4.42 s candidate (−31%); cold ~9.3–9.6 s both; 4 concurrent warm 12.4–12.6 s each. S3 blocker: a DACL denying read on an unchanged head served a warm PASS where base refused; parent fixed by opening (not reading) each recorded file on a hit — RED on 406368a6, GREEN 12/12, `d07c2a93`. Corrupt-origin-header reason parity fixed in `7c582dea`. Accepted residual: a transient byte-range read lock on unchanged content. Slice: 498 authored lines in 4 commits (past ~400); delivery shape decided at publication.
- L4: Parent bench (in-process TestClient, research.db copied to temp, origins opened mode=ro): origin schema cache never hit because read-only opens update the WAL `-shm` index; excluded -shm (WAL/db changes still invalidate), worker RED/GREEN, `c6801d9c`. At c6801d9c: cold 5.9–9.4 s, warm 3.1–3.4 s (base warm ~6 s), 200, 1,323,700 bytes, sha256 44a6f5ee… identical to base. Worker declined deeper caches (per-origin projection, durable enumeration, final-results discovery): complete dependency/custody tracking could not be proven; worker cycle ended (twice also blocked by its filesystem boundary on the bench's -shm side effect). Independent delta verify of d07c2a93/c6801d9c: 85 tests passed, bytes identical, ACL revocation refuses; advisory accepted as documented cooperative residual: same-size WAL reuse with a deliberately restored mtime can hide a schema change (reproduced also with -shm in the key).

- L5: Local serving check: dev.py --status identified this checkout on 8010; /strategies on 5183 returned 200. Three sequential catalogue GETs: 6.195, 3.550, 3.075 s, all 200 and byte-identical to baseline. This measures HTTP data, not browser paint. Connections still open; only schema checks are reused.
