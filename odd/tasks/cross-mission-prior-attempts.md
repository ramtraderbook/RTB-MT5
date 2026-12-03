# Cross-mission prior attempts

## Specs

### S1 — User request

> resuelve: Pendiente: si la misma estrategia se vuelve a correr en otra misión, el programa no la detecta como repetida porque solo revisa la base de esa misión. No lo corregí; está anotado en L15.

### S2 — Parent design decisions

> D1 Sources: reuse the final-results source registry (declared sources + discovery_roots, same confinement and resolved-path dedup) as the set of OTHER databases; exclude the current workspace DB by resolved path. If the registry file is absent, behave exactly as today (single DB) and say so in the response (`cross_source: {"configured": false}`).
> D2 Read: open each source SQLite read-only (URI mode=ro, PRAGMA query_only=ON), run the existing production queries for the same fingerprint inside one read transaction; never migrate or write. A source that cannot be read or lacks the needed tables/columns is reported in `unverified_sources` (path + reason), never counted as zero.
> D3 Aggregation: keep existing `prior_attempts`/`family_memory` for the current DB unchanged (backward compatible); add an optional `cross_source` object: configured, sources_checked, matches (per source: path, prior_count, measured_count), total_measured_count, unverified_sources. Deduplicate by attempt identity where repository rows carry stable public ids (campaign/candidate/design ids) so the same campaign seen via two paths counts once; document the rule.
> D4 Unattended stop (mcp/unattended_client.py): stop when current measured_count>0 OR cross_source.total_measured_count>0 (policy "stop"), and ALSO stop (fail-closed, reason "prior_family_unverified") when cross_source.unverified_sources is non-empty; "allow" keeps current behaviour. Reason strings must name the matching source(s).
> D5 Placement: the multi-source reader lives outside api/ (e.g. rtb/flow or a storage leaf); the API must not gain imports of tester/mcp/permissions/reporting; keep test_permissions passing.

D2 revision: each source is copied to a session temp dir (tempfile, removed after) as DB + WAL (if present) with SHA256 hashed before and after copy, retry up to 3 times on change, otherwise report the source as unverified ("unstable snapshot"); then the snapshot is opened read-only (mode=ro, query_only) and queried. The original files are only read, never opened by SQLite. The registry's existing rejection of duplicate explicit paths stays; dedup applies to discovered-vs-declared overlap and to attempt identity.

### S3 — Judgment Day decisions

W1: report missing discovery roots and zero checked sources as unverified. W2: independent optional `prior_family_unverified_policy` (`None` means stop and is omitted from serialization), without weakening `prior_family_policy`; limit stop reasons to five sources plus a remainder count. W3: runner accepts confined `prior_sources` and `operational_db` and forwards the corresponding MCP flags. W4: name matching external sources when the current database is measured. W5: malformed explicit `cross_source` is unverified; omission remains compatible. W6: audit mode refuses explicit prior-source flags. W7: document both independent policies and runner paths. W8: reject symlinked or escaping WAL sidecars. W9: reject rollback journals. W10: require `repo_root` when `sources_path` is supplied. W11: sum measured counts per source, never deduplicate attempts across databases. W12: report snapshot query exceptions as unverified with their type. W13: test measurement committed only in live WAL. W14: avoid redundant reads only if snapshot correctness is preserved; otherwise retain and explain. JD-A-015: document dispatch-lock cost; no lock change.

## Tasks

- T1 S1,S2 — implementation, tests and documentation; partial pending independent review and complete RED evidence.

## Log

L1: resuelve: Pendiente: si la misma estrategia se vuelve a correr en otra misión, el programa no la detecta como repetida porque solo revisa la base de esa misión. No lo corregí; está anotado en L15.

L2: Parent design decisions D1–D5 (agent-owned technical decisions under the user's 'resuelve').

L3: Parent revised D2 to require verified temporary DB/WAL snapshots and preserved registry rejection of duplicate explicit paths; see S2.

L4: Client stop tests observed RED (2 failures) then GREEN (2 passes). The initial cross-source integration RED showed a missing additive result field rather than a numeric zero. Snapshot, source, MCP and policy cases pass; not every added behavior case has independent RED evidence. Independent-verifier corrections: unverified stop reasons also name confirmed matches; malformed registry encoding and schema types return unverified evidence without changing registry bytes; public runner fixtures use an absent temporary registry; tool text distinguishes stop and allow. Regression RED: three failures for combined matches and malformed registries, plus two public runner fixture failures. GREEN: all five cases passed. Eight-file suite: 588 passed; changed Python files: ruff passed (after fixing one line-length finding). The runner does not pass `--prior-sources`; MCP uses its checkout default. Two declared historical databases are absent in this worktree, so stop-policy missions using that registry fail closed until source availability is resolved.

L5: Judgment Day round 1 addresses JD-A-001–004: the MCP CLI supplies the operational database path (default checkout `research.db`), unknown paths fail closed, registry bytes are parsed once with duplicate-key rejection, discovery errors fail closed, and WAL metadata errors are unverified. RED: duplicate-member and WAL-access cases failed (2); operational-path and discovery-error cases failed (3). GREEN: the focused cross-source suite passed 13 tests. The requested seven-file suite passed 559 tests with one upstream Starlette deprecation warning; Ruff passed on changed Python files. The prior-source registry validation mirrors the shared final-results rules without changing API semantics, so changes to the shared rules require corresponding review here.

L6: si correji y luego cuando consideres fusiona y sincroniza

L7: W1/W2 RED: missing root and new authorization rejected; GREEN: cross-source 14 and client/model 128 tests. W3 RED: runner rejected new paths; GREEN: forwarding and real-reader runner tests passed. W4 RED: measured current source stop omitted external path; GREEN: path reported. W5 RED: five malformed payloads were accepted or misclassified; GREEN: client suite passed. W6 RED: audit flags were not rejected; GREEN: two audit launch tests passed. W7 documentation updated. W8–W12 RED: five focused tests failed for WAL confinement, journal, missing root authority, cross-source identity deduplication and query exceptions; GREEN: 18 cross-source tests. W13 live-WAL measurement test passed; it verifies an already-supported behavior, so no meaningful RED was observed. W14 retained the full post-copy hash: unchanged size and mtime do not prove bytes did not change, so the proposed shortcut is unsafe. On 50 synthetic 1 MiB files, existing three-hash sequence took 0.750 s; an unsafe stat-only prototype took 0.425 s. Ten-file suite: 621 passed with one upstream deprecation warning; changed Python files passed Ruff. No merge or synchronization performed.

L8: Verifier corrections: RED 10 failures for bounded source stops, contradictory or malformed evidence, null runner paths, empty CLI paths, dangling WAL and snapshot setup exception types. GREEN: four-file focused suite 321 passed, followed by 234 client/cross-source/MCP authoring tests after additional cases. The public authoring-description test was added after the copy change, without an observed RED. W6, W10, W11 and W13 probes ran in the ten-file suite: 640 passed, one upstream deprecation warning. Ruff passed after two line-length corrections. A mistyped preliminary pytest path produced exit 4 before the correctly named suite passed. No commit was made.

L9: RED: six verifier regression cases failed for old null path defaults, aggregate source cap, current-measured draft match and sources_checked validation. GREEN: focused client and runner checks passed; the ten-file suite passed 653 tests with one upstream warning and Ruff passed. A temporary baseline differential compared explicit null for all 56 baseline compact, compact-path and full configuration keys: no differences. Its first setup attempt failed because it tried to create a kernel from an already-null path; creating the fixture before null injection corrected the harness. Permanent coverage pins the six pre-existing compact path defaults without reading Git history. No commit was made.

L10: Independent verifier reported PASS for W1–W3 and W5–W14, including live acceptance of 670 sources, zero unverified in 16.3 seconds, and 328 byte-identical authorization replays. W4 RED: one confirmed match was hidden by five unverified sources; GREEN: client suite passed 152 tests after listing matches first within the combined five-source cap. Existing cap tests needed no changes. The ten-file suite passed 654 tests with one upstream warning; Ruff passed on changed Python files. No commit was made.
