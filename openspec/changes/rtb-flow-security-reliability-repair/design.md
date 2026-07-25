# Design — fail-closed RTB Flow repair

## Decision summary

Implement the repair only in the existing `backend/src/rtb/flow` and `backend/src/rtb/mcp` surfaces and focused tests. A successful verification compile will atomically publish one verification-owned JSON receipt at `<design-root>/.rtb-verification/compile-receipt.json`. Mint will trust only that receipt, recompute both artifact hashes, and never consult `Experts/*.ex5.srcsha256`.

The same small lexical-root symlink guard will run before authoring, verification, or generation resolves or writes a per-design root. MCP adapters will catch only enumerated operational exception families. Minting will translate only identified database refusal conditions; unknown `sqlite3.IntegrityError` instances will be re-raised unchanged. Direct dispatch will accept `Mapping`, reject every other non-`None` container before handler invocation, and preserve closed tool lookup.

This is feasible within 400 implementation changed lines by using small helpers and extending existing test modules rather than refactoring adapters or schemas. Target budget: about 100–130 production lines and 180–230 focused test lines (about 280–360 total; documentation excluded from the implementation review budget).

## Trusted compile receipt

### Location and ownership

For design `design_id` and its immutable `strategy_id`, use:

```text
<workspace_root>/<design_id>/.rtb-verification/compile-receipt.json
```

`.rtb-verification/` is a direct child of the resolved design root and a sibling of `Experts/`; `write_project_file` remains confined to `Experts/`, so permitted authoring writes cannot create or replace the receipt. Whole-workspace list/read may expose it for forensics; read access does not confer authority. This does not defend against a separate process with unrestricted local filesystem access.

The UTF-8 file is deterministic compact JSON (sorted keys, no insignificant whitespace, one trailing newline):

```json
{"design_id":"design-123","ex5_sha256":"<64 lowercase hex>","schema_version":1,"source_sha256":"<64 lowercase hex>","strategy_id":"strategy-123"}
```

No timestamp, path, compiler version, or legacy-sidecar field is included. Identity plus both byte digests is the complete authorization contract. `schema_version` must equal integer `1`; field names/types must match exactly. Missing, malformed, extra-field, wrong-version, wrong-identity, or digest mismatch is `StaleCompiledArtifactError`.

### Compile publication and invalidation

`verify_compile` performs this order:

1. Load the DRAFTED design, resolve the guarded design root, require source, and verify the kernel as today.
2. Remove any existing trusted receipt **before** invoking `compile_fn`. A failed or interrupted recompile therefore cannot leave old evidence authoritative. Failure to remove an existing receipt is an operational failure; compilation does not proceed.
3. Invoke `compile_fn`. Preserve ordinary `CompileError` as the existing `ok_false` verdict; propagate `CompileLaunchError` to the MCP operational mapping.
4. Require the returned path to identify the expected `Experts/<strategy_id>.ex5` artifact and require that artifact to be a regular file. This is the existing successful-artifact verification point made explicit; do not hash an arbitrary returned path.
5. Compute `source_sha256` with `hash_ea_source` and `ex5_sha256` with the existing bounded streaming `_hash_ex5`.
6. Create `.rtb-verification/` if needed and atomically publish the receipt: serialize once; create a unique temporary file in that same directory with exclusive creation; write UTF-8 bytes; flush and `os.fsync`; then `os.replace(temp, compile-receipt.json)`. In `finally`, unlink an un-replaced temporary file. A publish failure leaves either no receipt or the complete prior file; because step 2 invalidated the prior receipt, it cannot authorize mint.

`scaffold_project` also removes `.rtb-verification/compile-receipt.json` before changing project artifacts. This prevents re-entry/direct generation scaffolding from carrying trusted evidence into a fresh workspace state. It does not import or convert `.srcsha256`.

### Mint validation

`freeze_and_mint` validates the receipt before static/semantic execution and before any mint DB transaction:

1. Require current `.mq5`, `.ex5`, and receipt.
2. Strictly decode the receipt and validate schema/version/identity.
3. Recompute current source and bounded EX5 hashes once.
4. Constant-time comparison is unnecessary for public digests, but both values must equal the receipt. Any failure raises `StaleCompiledArtifactError` with “run compile_project again” guidance.
5. Reuse that already verified EX5 digest as final `code_sha256`; do not hash a second time later.

The old `_sidecar_path` authority and all reads/writes of `.ex5.srcsha256` are deleted. A forged legacy sidecar is inert. There is no compatibility fallback and no migration: every pre-deployment DRAFTED workspace needs one fresh successful compile.

## Shared per-design root guard

Add a tiny internal helper in `rtb.flow` (for example `workspace_paths.py`) that checks only the cross-cutting lexical invariant:

```python
def reject_symlinked_design_root(workspace_root, design_id, *, error_type):
    design_root = Path(workspace_root) / design_id
    if design_root.is_symlink():
        raise error_type(f"refusing symlinked per-design root {design_root}")
    return design_root
```

Call it **after slug validation but before `realpath`/`resolve`, existence checks, directory creation, reads, writes, or DB mutation** from:

- `authoring._check_design_id_slug_and_containment`, covering list/read/write;
- `register_strategy_design` before its repository precheck/scaffold, so a pre-existing symlink cannot be re-entered;
- `verification._resolve_design_root`, covering compile/static/smoke/semantic/freeze;
- `generation.scaffold_project`, covering direct generation and registration’s scaffold path.

The helper raises the caller’s established type: `WorkspacePathError` for authoring/verification and `ProjectLayoutError` for generation. Existing safe-slug and resolved containment checks remain unchanged and independent. Only `workspace_root/design_id` is tested lexically; the configured `workspace_root` itself is not tested, preserving deployment through a parent symlink/junction. Existing descendant-symlink write checks remain defense in depth.

## MCP boundary contracts

All mapped failures keep the existing one-item text result containing:

```json
{"status":"error","error":"<concrete exception class>","message":"<str(exc)>"}
```

No `except Exception`, `except BaseException`, or umbrella `TesterError` catch is introduced. Existing product verdict dictionaries remain result data.

### Authoring handlers

Every authoring handler keeps these explicit mappings:

| Exception | MCP result |
|---|---|
| `KeyError` while reading handler arguments | `MissingArgumentError` |
| `FlowError` concrete subtype | concrete type name |
| `pydantic.ValidationError` (register only) | `ValidationError` |
| `FileNotFoundError`, `PermissionError`, `IsADirectoryError`, `NotADirectoryError`, `UnicodeError`, established caller-shape `ValueError` | concrete type name, preserving current behavior |
| recognized SQLite operational failure (below) | concrete SQLite subtype and message |
| recognized SQLite constraint refusal (below) | concrete SQLite subtype and message only if it was not translated more specifically in the flow/repository layer |
| any other `sqlite3.DatabaseError` | sanitized `DatabaseError` envelope; no raw database detail crosses MCP |

`register_strategy_design` narrows its current integrity translation: only duplicate design identity (`strategy_designs are append-only: a row with this identity already exists`, or the corresponding `strategy_designs.design_id` uniqueness code) and inactive-campaign trigger (`strategy_designs insert requires the referenced campaign to be ACTIVE`) become `DesignRegistrationError`; any other `IntegrityError` is re-raised.

### Verification handlers

| Handler | Additional explicitly mapped infrastructure exceptions |
|---|---|
| compile | `CompileLaunchError` |
| static | none |
| smoke | `GuardRefusal`, `ProcessLaunchError` (including its subclasses), `BacktestError`, `ReportParseError` |
| semantic | `GuardRefusal`, `ProcessLaunchError` (including subclasses), `BacktestError`, `ReportParseError` |
| freeze/mint | the semantic set plus existing `CampaignError` and `StorageError` |

All five retain the authoring table’s `KeyError`, `FlowError`, validation/file/text/value, and recognized SQLite operational/constraint mappings where reachable. `CompileError` is not adapter-caught as infrastructure: `verify_compile` already converts the ordinary candidate compile failure to `ok_false`; only `CompileLaunchError` escapes that product branch.

SQLite classification is explicit and shared by the two MCP adapters. Operational failures are mapped with their concrete subtype only when `sqlite_errorcode` has primary code `SQLITE_BUSY`, `SQLITE_LOCKED`, `SQLITE_READONLY`, `SQLITE_IOERR`, `SQLITE_FULL`, `SQLITE_CANTOPEN`, `SQLITE_CORRUPT`, or `SQLITE_NOTADB`. Constraint failures are mapped with their concrete subtype only for the known trigger/uniqueness messages listed in this design’s authoring and minting sections. Every other `sqlite3.DatabaseError`, including `SQLITE_ERROR` malformed SQL and uncommon database subclasses, is mapped to the sanitized `DatabaseError` envelope. Prefer pure/repository translation to domain errors, leaving the boundary classifier as defense for delegated DB races.

Assertions, `RuntimeError`, and unlisted tester errors remain loud. SQLite failures never cross an MCP handler as raw exceptions.

## Mint integrity recognition and atomicity

Keep `mint_generated_candidate`’s single `with transaction(conn)` around candidate create, IDEA→GENERATED CAS, transition log, and design finalization. `transaction` rollback remains the sole partial-state cleanup mechanism.

Narrow recognition as follows:

| Failure site / evidence | Translation |
|---|---|
| CAS raises `IntegrityError`, then live campaign re-read is non-ACTIVE | `CampaignClosedError` (existing race handling) |
| Candidate insert sees/re-reads an `oos_results` row, or exact trigger text is `campaign OOS closed: no new candidates` | `OOSWriteOnceViolationError` |
| Candidate insert exact trigger text is `candidates are append-only: a row with this identity already exists` (same candidate identity won concurrently) | `StaleCandidateStateError` |
| Any other candidate-insert or CAS `IntegrityError` | re-raise the original instance unchanged |

To make the last row true, narrow `CandidateRepository.create`’s current catch-all `IntegrityError -> OOSWriteOnceViolationError`: re-read the OOS lock and/or match only the exact OOS trigger; otherwise `raise`. At the mint call site, map only the exact append-only identity trigger to `StaleCandidateStateError`. Do not infer OOS from every constraint and do not map based on broad substrings such as “constraint failed”.

For CAS failures, the live campaign re-read remains authoritative; if it is still ACTIVE, the integrity error is unknown and is re-raised. Every translated and untranslated exception exits the transaction context, proving rollback of candidate, transition log, and finalized design. Campaign-limit behavior before this block remains unchanged.

## Direct dispatch

Change the public annotation to `Mapping[str, object] | None`. Dispatch order is contractual:

1. Look up `name`; unknown names raise `ToolNotFoundError` before argument inspection.
2. Convert `None` to `{}`.
3. If arguments are not a `collections.abc.Mapping`, return an `InvalidArgumentsError` envelope and do not invoke the handler.
4. Pass `dict(arguments)` to the selected handler. Missing keys are still handled there as `MissingArgumentError`.

No truthiness shortcut and no JSON Schema/type/range validation is added.

## File-level implementation plan

| File | Minimal change |
|---|---|
| `backend/src/rtb/flow/workspace_paths.py` | Shared lexical per-design symlink guard. |
| `backend/src/rtb/flow/generation.py` | Apply guard before scaffold writes; invalidate trusted receipt on scaffold. |
| `backend/src/rtb/flow/authoring.py` | Apply shared guard to all entry paths; narrow registration integrity translation. |
| `backend/src/rtb/flow/verification.py` | Replace sidecar helpers with strict receipt read/write/invalidate helpers; publish through a stable no-follow directory descriptor where available, bind both hashes, reuse EX5 hash at mint, and apply shared root guard. |
| `backend/src/rtb/storage/campaigns.py` | Narrow candidate-create integrity translation to recognized OOS refusal. |
| `backend/src/rtb/flow/minting.py` | Translate exact duplicate-identity race; preserve campaign re-read and unknown propagation. |
| `backend/src/rtb/mcp/authoring.py` | Add explicit recognized SQLite mappings plus sanitized fallback for every `DatabaseError`. |
| `backend/src/rtb/mcp/verification.py` | Add enumerated tester and recognized SQLite mappings plus sanitized fallback for every `DatabaseError`. |
| `backend/src/rtb/mcp/server.py` | Mapping guard and invalid-arguments envelope after closed lookup. |
| Existing focused test files | Add regressions only; no new live test suite. |

No migration, schema, permission, capability, terminal registry, API trade surface, or MQL5 source changes are planned.

## Data flow

```text
compile_project
  -> guarded design root
  -> invalidate trusted receipt
  -> compile expected MQ5 -> expected EX5
  -> hash current MQ5 + bounded-hash current EX5
  -> fsync temp + os.replace trusted receipt

freeze_and_mint
  -> guarded design root
  -> strict receipt + identity validation
  -> recompute MQ5 + bounded EX5 hashes
  -> static + fresh semantic verification
  -> reuse verified EX5 hash as code_sha256
  -> one atomic mint transaction
```

Any receipt/path/verification failure occurs before mint mutation. Any DB failure inside mint exits through transaction rollback.

## Test matrix and R-G-R plan

Use unit fakes only; do not run MetaEditor or MT5.

| Red test | Green implementation | Refactor/retention proof |
|---|---|---|
| Successful compile writes exact sorted receipt outside `Experts`; replacement is atomic (spy `os.replace`) | receipt publisher | malformed/partial temp never becomes authority |
| Source, EX5, or both replaced after compile; forged matching legacy sidecar; missing/malformed/wrong-identity/wrong-version receipt | strict receipt validation and dual hashes | each freeze raises `StaleCompiledArtifactError`; candidate count 0 and design DRAFTED |
| Failed recompile after prior success | pre-launch invalidation | old receipt absent and cannot mint; fresh success restores eligibility |
| Existing legacy-only DRAFTED workspace | no fallback; fresh compile publishes receipt | mint succeeds only after fresh compile; schema version remains 15 |
| EX5 receipt match | reuse verified `_hash_ex5` result | persisted `code_sha256` equals current EX5 bytes; bounded hash tests stay green |
| In-tree symlink at `workspace_root/design_id` for register/list/read/write/compile/static/smoke/semantic/freeze and direct scaffold | shared lexical guard | no file/DB mutation; ordinary parent workspace symlink remains accepted |
| Each enumerated compile/backtest/process/guard/SQLite operational class at its applicable MCP handler | explicit adapter catches | exact envelope; ordinary compile failure and semantic verdict remain result data |
| `AssertionError`, `RuntimeError`, malformed-SQL `OperationalError`, unknown tester subtype, unknown `IntegrityError` | no broad catches/classifier allowlist | original exception propagates |
| Concurrent campaign close at CAS | retained live re-read | `CampaignClosedError`, zero candidate/log rows, design DRAFTED |
| OOS trigger race and duplicate candidate identity trigger | exact recognized mappings | typed error plus full rollback |
| Synthetic unrelated integrity failure at candidate insert and CAS | narrow re-raise | same exception object escapes; full rollback |
| Receipt directory replaced after `lstat` | stable descriptor publication / checked fallback | no receipt appears in replacement location |
| Lifecycle status observed during `write_project_file` | acquire `transaction()` lock before DB re-read | the status check occurs while `conn.in_transaction` |
| Generic `sqlite3.DatabaseError` in any MCP handler | adapter-wide `DatabaseError` fallback | sanitized envelope, no raw detail or exception |
| dispatch with `None`, empty/custom Mapping, list/scalar/string; spy handler | Mapping guard | `None`/Mapping invokes appropriately; malformed returns `InvalidArgumentsError` without invocation |
| unknown tool plus malformed arguments | lookup-first order | `ToolNotFoundError` still raises |

Run focused suites first (`test_flow_verification.py`, `test_flow_authoring.py`, `test_flow_generation.py`, `test_flow_minting.py`, `test_mcp_authoring.py`, `test_mcp_verification.py`, `test_mcp_server.py`), then the existing backend unit suite. Keep the live-marked verification test excluded.

## No-trade proof and rollout

The change adds only filesystem metadata, validation, exception mapping, and defensive dispatch logic. It adds no `Capability`, tool definition, order/trade method, MT5 connection call, candidate lifecycle state, or SQL migration. Confirm with the existing `backend/tests/test_permissions.py::TestNoTradeCapabilityExists` whole-tree structural scan and capability-derived registration tests in `test_mcp_server.py`. Also run migration golden/user-version tests to prove migrations 001–015 and `PRAGMA user_version == 15` are unchanged.

Rollout is code-only. After deployment, operators must rerun `compile_project` for every still-DRAFTED workspace before mint. Receipt files are non-schema scratch. Rollback requires only reverting code/tests; receipts may be ignored or deleted, but rollback knowingly restores the legacy forgery gap.
