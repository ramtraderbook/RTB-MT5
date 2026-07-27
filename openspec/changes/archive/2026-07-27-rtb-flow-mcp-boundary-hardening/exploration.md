## Exploration: rtb-flow-mcp-boundary-hardening

### Current State
`main@5425ba4c` already maps recognized SQLite `DatabaseError` instances and verification tester infrastructure failures at the MCP boundary, and `dispatch()` rejects non-mapping argument containers. It still permits `StorageError` subclasses, including `TransactionLockError`, to escape authoring handlers because those are typed domain errors rather than SQLite exceptions. Handler calls may also expose `TypeError` or `AttributeError` when direct dispatch supplies wrongly typed nested/scalar values after passing the top-level Mapping guard. The verification adapter now maps `CompileLaunchError`, but its module documentation says the opposite.

The existing flow hardening is intentionally broader than this change: per-design-root symlink rejection, descriptor/identity-aware receipt publication, bounded EX5 hashing, context injection at server construction, and static forbidden-name checks already exist. Their remaining local-filesystem TOCTOU and regex limitations are explicitly outside this repair unless a demonstrated contract regression requires a targeted test.

### Affected Areas
- `backend/src/rtb/mcp/authoring.py` — normalize typed storage lock/domain failures and malformed direct-dispatch input failures.
- `backend/src/rtb/mcp/verification.py` — normalize malformed direct-dispatch input failures consistently with authoring and correct the `CompileLaunchError` documentation.
- `backend/tests/test_mcp_authoring.py` — prove `TransactionLockError`/`StorageError` and malformed nested/scalar input return the established envelope.
- `backend/tests/test_mcp_verification.py` — prove the same malformed-input contract for verification and preserve mapped `CompileLaunchError` behavior.
- `backend/tests/test_mcp_server.py` — retain the top-level Mapping-only/unknown-tool dispatch contract; add coverage only if needed to show nesting remains handler-owned.

### Approaches
1. **Narrow MCP-adapter normalization** — Add only the missing typed storage family and the two observed malformed-input exception shapes to the existing authoring/verification error mapping, then correct the stale docstring.
   - Pros: Repairs every verified client-boundary regression; preserves normal product verdicts, unknown SQLite sanitization, and closed dispatch; no schema or migration change.
   - Cons: Requires precise tests so the new catches do not become a broad defect sink.
   - Effort: Low

2. **Revalidate complete tool JSON Schemas in `dispatch()`** — Add per-tool recursive argument validation before handlers run.
   - Pros: Centralizes malformed-input rejection.
   - Cons: Duplicates MCP SDK validation, changes the established direct-dispatch contract, and expands scope substantially.
   - Effort: Medium

### Recommendation
Use Approach 1. Keep the top-level Mapping guard as-is; handlers own missing keys and the narrowly observed malformed value shapes. Map `StorageError` in authoring so `TransactionLockError` cannot cross the client boundary, and map only `TypeError`/`AttributeError` at the authoring and verification adapter boundary where malformed direct-dispatch values reach delegated code. Do not introduce `except Exception`, alter verdict-as-data behavior, modify the SQLite allowlist, or change migrations 001–015. Correct the verification docstring to state that `CompileLaunchError` is structured by the wrapper.

Do not extend this change to verification leaf-symlink policy, stronger generic filesystem TOCTOU guarantees, terminal/context identity binding, or static forbidden-name regex redesign. Existing root/receipt defenses remain in place; broader local-attacker hardening and parser-grade source analysis are separate threat-model work, not consequences of the verified MCP contract failures.

### Risks
- Catching malformed-input exceptions too broadly could hide programmer defects; tests must assert `AssertionError`, `RuntimeError`, and unlisted tester failures still propagate.
- A context-binding or filesystem redesign would exceed the MCP-boundary objective and the 400-line review budget without evidence of a reachable contract failure.
- The implementation should forecast as one focused work unit, comfortably below 400 changed lines; no chained PR is expected.

### Ready for Proposal
Yes — propose a single, code-and-focused-tests MCP-boundary repair: authoring storage-error normalization, narrow malformed-value envelopes in both adapter families, and the `CompileLaunchError` documentation correction. No migrations, capabilities, terminal-mode changes, or threat-model expansion are required.
