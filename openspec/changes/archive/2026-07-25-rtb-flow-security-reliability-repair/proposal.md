# Proposal — Repair RTB Flow security and reliability findings

> Change: `rtb-flow-security-reliability-repair`
> Status: proposal finalized
> Delivery constraint: one branch/PR, within the 400 review-line budget

## Decision

Repair only the confirmed RTB Flow findings: make compile evidence unforgeable through permitted authoring writes, normalize expected database/tester failures at MCP boundaries, reject symlinked design roots, normalize the residual minting integrity-error branch where its cause is known, and add low-cost malformed direct-dispatch handling.

This is a security/reliability repair. It adds no product feature, trade capability, migration, or live-terminal requirement.

## Intent

RTB Flow already confines authoring writes to a DRAFTED design's `Experts/` subtree and requires compile evidence before minting. The current source/binary check is nevertheless forgeable through that same permitted write surface: the `.ex5`, authored `.mq5`, and `.ex5.srcsha256` sidecar all live below `Experts/`, while `write_project_file` permits arbitrary files there. A caller can therefore replace the source or binary and write a matching sidecar without performing a trusted compile.

The flow also has inconsistent failure behavior at the MCP boundary. Expected tester infrastructure failures and some SQLite guard failures can escape as raw exceptions, even though neighboring RTB Flow failures use the established structured error envelope. In addition, an in-tree symlink can stand in for an entire design root, and direct calls to `dispatch` can supply malformed argument containers that bypass the MCP SDK's normal schema path.

The repair closes these gaps without changing the user workflow: author, compile, verify, and mint remains the same; unsafe or stale work now fails closed with actionable structured errors.

## Proposal question round — resolved assumptions

Automatic mode was authorized. The recommended assumptions are locked:

1. A caller with arbitrary **permitted authoring writes** must not be able to forge the source↔binary binding.
2. Expected DB/tester infrastructure failures return the existing structured MCP error envelope; programming defects continue to fail loudly.
3. A design root that is itself a symlink is rejected even when it resolves inside the configured workspace.
4. Existing DRAFTED workspaces must compile again; there is no migration or automatic conversion of legacy sidecars.
5. Direct dispatch receives only low-cost invalid-argument handling, not a duplicate full JSON-schema validator.

## Scope

### 1. Trusted source↔binary compile receipt

Replace the writable, source-only sidecar as minting authority with compile evidence that permitted authoring writes cannot forge.

- After a successful `compile_project`, compute both the authored source SHA-256 and the produced `.ex5` SHA-256.
- Persist a deterministic compile receipt in verification-owned metadata outside the authoring-writable `Experts/` subtree. The receipt binds the design/strategy identity, source digest, and binary digest.
- Write/replace the receipt only from the trusted compile path, after successful artifact verification.
- At `freeze_and_mint`, require the trusted receipt and recompute both current digests. Any missing receipt or source/binary mismatch raises the existing stale-artifact failure family and mints nothing.
- Do not accept the existing `Experts/*.ex5.srcsha256` file as authority. Existing DRAFTED workspaces therefore require a fresh compile.
- Keep final `code_sha256` derived from the verified `.ex5` bytes and retain existing bounded streaming/hash checks.

This protects against all authoring-tool-permitted mutations, including replacing the `.mq5`, replacing the `.ex5`, or creating a forged legacy sidecar. It does not claim protection from an independent local process with unrestricted filesystem access to verification-owned metadata.

### 2. MCP error normalization

Use the existing MCP envelope:

```json
{"status":"error","error":"<TypedError>","message":"..."}
```

for expected operational failures reachable from RTB Flow handlers.

- Verification handlers normalize typed tester infrastructure failures (including compile-launch and backtest/process families) instead of leaking them raw.
- Authoring and verification handlers normalize expected SQLite operational/constraint failures that can arise from their delegated DB workflows.
- `freeze_and_mint` continues to normalize `FlowError`, `CampaignError`, and `StorageError` through the same envelope.
- Known DB trigger/race outcomes should be translated to the most specific existing domain/storage/campaign error before reaching the adapter when practical.
- Broad `Exception` catches are forbidden. Assertion failures, impossible-state defects, and other programming errors remain visible and fail loudly.

Candidate compile failures and verification verdicts remain result data where already designed; this repair does not reclassify product-level findings as infrastructure errors.

### 3. Reject symlinked design roots

Strengthen the shared authoring and verification design-root resolution rules:

- Reject when the lexical `workspace_root/<design_id>` entry itself is a symlink, even if its target resolves inside `workspace_root`.
- Preserve the existing safe-slug and resolved containment checks as independent defenses.
- Apply the rule consistently to registration/re-entry, list, read, write, compile, static, smoke, semantic, and freeze paths that resolve a design root.
- Keep ordinary workspace-root deployment through a configured parent junction/symlink unchanged; the finding concerns the per-design root itself.

### 4. Residual minting `sqlite3.IntegrityError`

Tighten the minting CAS branch without hiding unknown defects:

- Preserve the existing live campaign re-read that translates concurrent campaign closure to `CampaignClosedError`.
- Translate any other **recognized, expected trigger-backed mint refusal** to the appropriate existing typed campaign/storage/minting error.
- If the integrity failure cannot be attributed to a supported guard/race condition, re-raise it unchanged. Do not label every integrity error as an OOS or campaign failure.
- Preserve the single atomic mint transaction and the guarantee that every failure creates no candidate/finalized design partial state.

### 5. Defensive direct dispatch handling

Add a small guard at `RtbMcpServer.dispatch` for callers that invoke it directly rather than through MCP schema validation:

- `None` remains equivalent to an empty argument object.
- A non-mapping/non-dict argument container returns a structured invalid-arguments result without invoking a handler.
- Handler-level missing-key behavior remains the existing structured `MissingArgumentError`.
- Registered tool lookup remains closed; unknown tool names still raise `ToolNotFoundError` to preserve structural non-registration semantics.
- Do not implement a second JSON Schema engine or duplicate per-tool type/range validation.

## Non-goals

- No trade/order-mutation capabilities, methods, tools, or enum members.
- No schema or migration changes; migrations 001–015 and `PRAGMA user_version` remain unchanged.
- No live MT5 or MetaEditor end-to-end execution.
- No new product features or changes to the author→verify→mint lifecycle.
- No candidate-state changes, capability-grant changes, or audit-readonly expansion.
- No repair of refuted or unconfirmed review findings.
- No defense against a fully privileged local filesystem attacker outside the permitted authoring surface.
- No broad MCP exception swallowing and no duplicate schema-validation framework in `dispatch`.

## Affected areas

| Area | Expected change |
| --- | --- |
| `rtb.flow.verification` | Trusted source+binary compile receipt; receipt validation at freeze; design-root symlink refusal; expected failure typing |
| `rtb.flow.authoring` | Per-design-root symlink refusal shared by list/read/write/registration paths |
| `rtb.flow.minting` | Normalize the recognized residual SQLite integrity branch while preserving unknown-error propagation and atomicity |
| `rtb.flow.errors` / existing typed hierarchies | Reuse existing errors where accurate; add only a narrowly named type if no existing type expresses the confirmed condition |
| `rtb.mcp.verification` and `rtb.mcp.authoring` | Map expected tester/SQLite operational failures to the established structured envelope |
| `rtb.mcp.server` | Low-cost malformed argument-container handling; closed dispatch and tool-not-found semantics unchanged |
| RTB Flow/MCP tests | Adversarial receipt forgery, symlink-root, operational-error envelope, mint rollback, and malformed direct-dispatch coverage |

No permission, migration, terminal registry, audited kernel, MQL5 template, or candidate lifecycle files should need semantic changes.

## Security and reliability invariants

- Permitted authoring writes cannot create trusted compile evidence.
- Minting succeeds only when the current `.mq5` and current `.ex5` both match one trusted successful compile receipt.
- A failed binding, path, verification, infrastructure, or DB guard check mints nothing and leaves the design DRAFTED unless an existing campaign-limit rule intentionally changes campaign state.
- A per-design symlink is never treated as a valid workspace root.
- MCP clients receive stable structured results for expected operational failures.
- Unknown defects are not disguised as user/input/infrastructure errors.
- Tool registration remains capability-derived and trade mutation remains structurally absent.

## Risks and mitigations

| Risk | Mitigation |
| --- | --- |
| Existing DRAFTED workspaces fail mint after deployment | Intentional fail-closed compatibility break; error instructs the operator to run `compile_project` again. No durable DB data is rewritten. |
| Receipt becomes stale after any source or binary edit | This is desired; both digests are recomputed at freeze and a fresh compile restores the binding. |
| Receipt storage is accidentally exposed to authoring writes | Keep it outside `Experts/`; add an adversarial test that writes/replaces every relevant permitted artifact and proves mint rejection. |
| Over-broad error catches hide defects | Catch explicit typed tester/SQLite operational families only; preserve unknown `IntegrityError` and programming-error propagation. |
| Symlink rule rejects an existing unusual workspace layout | Restrict rejection to the per-design root entry itself; parent workspace deployment behavior remains unchanged. |
| Repair exceeds the 400-line review budget | Prefer shared small helpers and focused regression tests; avoid refactors, schema work, and duplicated validation machinery. |

## Rollback

Rollback is code-only:

1. Revert the repair changes and their tests.
2. No database downgrade or data migration is required.
3. Trusted receipt metadata is non-authoritative scratch and may be ignored or removed after rollback.
4. Existing DRAFTED/GENERATED rows remain valid because no persisted schema or lifecycle value changes.

Security note: rollback reopens the confirmed forgery/error/path gaps and is suitable only as an emergency operational rollback, not a final resolution.

## Success criteria

- An authoring caller can replace `.mq5`, `.ex5`, and create/modify the legacy `.srcsha256` file, but cannot mint without a fresh trusted compile of the exact current source and binary.
- Replacing either source or binary after compile causes structured stale-artifact failure and no DB mutation.
- A fresh compile makes an existing DRAFTED workspace eligible for normal verification/minting without migration.
- Authoring and verification operations reject a design root symlink whose target remains inside the workspace, with no file or DB mutation.
- Expected tester infrastructure and DB guard failures at all RTB Flow MCP handlers return the existing structured error envelope.
- The recognized residual minting integrity branch returns a typed error and rolls back fully; an unrecognized integrity/programming defect still propagates.
- Direct `dispatch` with a malformed argument container returns structured invalid-arguments output without invoking the selected handler; unknown tools still raise `ToolNotFoundError`.
- Existing capability-derived registration, audit-readonly tool set, whole-tree no-trade source scan, migration goldens, and ordinary RTB Flow unit tests remain green.
- Verification uses fakes/unit tests only; no live MT5 E2E is added or run.
