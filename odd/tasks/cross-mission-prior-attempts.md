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

## Tasks

- T1 S1,S2 — implementation, tests and documentation; partial pending independent review and complete RED evidence.

## Log

L1: resuelve: Pendiente: si la misma estrategia se vuelve a correr en otra misión, el programa no la detecta como repetida porque solo revisa la base de esa misión. No lo corregí; está anotado en L15.

L2: Parent design decisions D1–D5 (agent-owned technical decisions under the user's 'resuelve').

L3: Parent revised D2 to require verified temporary DB/WAL snapshots and preserved registry rejection of duplicate explicit paths; see S2.

L4: Client stop tests observed RED (2 failures) then GREEN (2 passes). The initial cross-source integration RED showed a missing additive result field rather than a numeric zero. Snapshot, source, MCP and policy cases pass; not every added behavior case has independent RED evidence. Independent-verifier corrections: unverified stop reasons also name confirmed matches; malformed registry encoding and schema types return unverified evidence without changing registry bytes; public runner fixtures use an absent temporary registry; tool text distinguishes stop and allow. Regression RED: three failures for combined matches and malformed registries, plus two public runner fixture failures. GREEN: all five cases passed. Eight-file suite: 588 passed; changed Python files: ruff passed (after fixing one line-length finding). The runner does not pass `--prior-sources`; MCP uses its checkout default. Two declared historical databases are absent in this worktree, so stop-policy missions using that registry fail closed until source availability is resolved.

L5: Judgment Day round 1 addresses JD-A-001–004: the MCP CLI supplies the operational database path (default checkout `research.db`), unknown paths fail closed, registry bytes are parsed once with duplicate-key rejection, discovery errors fail closed, and WAL metadata errors are unverified. RED: duplicate-member and WAL-access cases failed (2); operational-path and discovery-error cases failed (3). GREEN: the focused cross-source suite passed 13 tests. The requested seven-file suite passed 559 tests with one upstream Starlette deprecation warning; Ruff passed on changed Python files. The prior-source registry validation mirrors the shared final-results rules without changing API semantics, so changes to the shared rules require corresponding review here.
