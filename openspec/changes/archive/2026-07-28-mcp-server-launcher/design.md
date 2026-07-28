# Design: MCP Server Stdio Launcher

## Context

One new file, `backend/src/rtb/mcp/__main__.py`, composes seams that all
already exist: `load_registry()` → `build_toolset()` via `RtbMcpServer`
→ `mcp.server.stdio.stdio_server()`. Nothing hardened is edited. Every
decision below cites the code fact that forced it.

The governing principle for what gets wired: **WIRE WHAT EXISTS AND IS
TESTED, REFUSE WHAT WAS NEVER WRITTEN.** The three verify adapters exist
and are unit-tested, so they are wired (Decision 2). No `usage_fn`
implementation exists anywhere in `backend/src/`, so it refuses
(Decision 1). Same principle, opposite conclusions, because the
situations are opposite.

## Decision 1 — The usage refusal is a `CampaignError` subclass, defined in the launcher

**Chosen:** `CampaignUsageUnavailableError(CampaignError)`, defined in
`rtb/mcp/__main__.py`, raised by the launcher-supplied `usage_fn`.

Why a refusal at all: `usage_fn` feeds `enforce_campaign_limits` — the
campaign safety ceiling — on the one path that writes durable candidate
state (`freeze_and_mint`). Every `CampaignUsage(...)` in the repo lives
in tests and returns hardcoded 1s; `campaign/limits.py:164-168` says the
computing layer (PR3/PR4) was never built. A 1s stub makes the limit
vacuous SILENTLY — this repo's signature defect class ("comment claims a
protection the code does not provide"). Precedent:
`_declaration_only_handler` (`mcp/server.py:233-296`) keeps tools
registered and inert with an honest message.

Why this exact routing — verified against the code, both hops:

1. `usage_fn` is called bare at `flow/verification.py:1042`; nothing
   wraps it before the MCP handler.
   `_make_freeze_and_mint_handler` catches `(CampaignError,
   StorageError)` at `mcp/verification.py:258` and maps through
   `_error_result` → `{"status": "error", "error":
   "CampaignUsageUnavailableError", "message": ...}`. Subclassing
   `CampaignError` rides the existing clause: **zero edits to the
   twice-audited `mcp/verification.py`**.
2. Even if it escaped, it would NOT kill the stdio session: the
   installed SDK's `call_tool` handler wraps dispatch in `except
   Exception as e: return self._make_error_result(str(e))`
   (`.venv/.../mcp/server/lowlevel/server.py:589-590`), yielding
   `isError=True`. But that fallback loses the house envelope and the
   concrete type name — which is why the subclass routing is the design
   and a RED test pins the structured envelope, not the SDK fallback.

**Rejected homes:** `rtb/campaign/errors.py` (the domain package would
carry knowledge of an unbuilt composition seam — wrong direction);
`rtb/mcp/server.py` next to `AuthoringContextMissingError` (those are
construction-time fail-closed errors; this one must fire at CALL time,
because construction-time refusal would kill the 5 authoring + 4 verify
tools that are fully operational); a new `rtb/mcp/errors.py` (a module
for one class nobody imports). Importability is not a requirement:
MCP clients cannot `except` across the wire — they read the payload's
`error` field (`InvalidArgumentsError` docstring precedent).

**Disclosed:** the refusal fires late — `:1042` sits after the
authoritative re-verification including a diagnostic backtest — so a
mint attempt does real work before refusing. Moving the call earlier
would edit `freeze_and_mint`; out of scope.

## Decision 2 — Wire the three real verify adapters, behind research-required flags

`VerificationDeps` has no defaults (`flow/verification.py:148-159`);
research construction needs all three callables anyway. The factories
exist and are unit-tested: `make_real_compile_fn(approved,
staging_root)`, `make_real_smoke_fn(approved, *, symbol, period,
from_date, to_date, min_trades)`, `make_real_diagnostic_fn(approved, *,
symbol, period, from_date, to_date)` (`flow/adapters.py:124,305,413`).
Their inputs become the research-required CLI flags (Decision 4).

**Disclosed runtime risk:** `make_real_diagnostic_fn` is GATED,
UNEXECUTED, with a GUESSED `_DIAGNOSTIC_LOG_SUBDIR`
(`adapters.py:428-434`). The first live `run_semantic` may fail — and
it fails as an honest structured error through the existing handler
mapping (`BacktestError`/`ReportParseError` → `_error_result`), never a
silent wrong answer. Validating the log path against a real terminal is
a recorded follow-up, not solved here.

## Decision 3 — `portable=` derives from mode, never hardcoded

`research` → `True` (the `TerminalConnectionConfig` default,
`mt5client/types.py:47`, and `process.launch()`'s `/portable`
convention); `audit_readonly` → `False` (the `run_audit()` endpoint
convention, `api/routes/audits.py:215`). `connection.py:19-27` records
unconditional `portable=True` as a CONFIRMED-SEVERE bug; the mapping is
a single mode-keyed derivation, pinned by test in both directions.

## Decision 4 — CLI surface and mode-conditional enforcement

`prog="python -m rtb.mcp"`, mirroring `api/__main__.py` conventions
(paths interpolated with `str()`, every refusal an operator-facing
`SystemExit`, never a traceback).

| Flag | Requirement | Notes |
|---|---|---|
| `--terminal-id` | required | resolved via `load_registry()` |
| `--db` | required | preflighted read-only (Decision 5) |
| `--registry` | required | must exist and genuinely load |
| `--symbol`, `--period` | research-required, audit-refused | smoke + diagnostic factories |
| `--from-date`, `--to-date` | research-required, audit-refused | `type=date.fromisoformat` |
| `--min-trades` | research-required, audit-refused | `int`; `<1` refused by the factory (`GenerationConfigError` → `SystemExit`) |
| `--staging-root` | research-required, audit-refused | must resolve under the approved terminal tree (factory-enforced) |
| `--workspace-root` | research-optional, audit-refused if passed | sentinel `default=None`; research resolves to `DEFAULT_WORKSPACE_ROOT` (`flow/generation.py:132`) |
| `--kernel-root` | research-optional, audit-refused if passed | sentinel `default=None`; research resolves to `DEFAULT_KERNEL_ROOT` (`flow/generation.py:133`) |

Mode is known only after registry resolution, so enforcement is
two-phase: argparse validates shape; then, terminal resolved, the SAME
retained parser enforces cross-flag rules via `parser.error()` (the
`api/__main__.py:192-193` pattern — usage + exit 2). A research
invocation missing any required flag fails naming exactly the missing
flags; an audit invocation passing ANY research-only flag is REFUSED,
not ignored — a silently-ignored flag would let an operator believe an
audit terminal can verify.

## Decision 5 — Startup order: read-only refusals first, side effects last

1. Parse args; pin logging to stderr (Decision 6).
2. **DB preflight, read-only.** Open `file:{path}?mode=ro` (URI mode
   never creates a file — the fail-OPEN lesson of `api/__main__.py` C1:
   `sqlite3.connect()` CREATES a missing file). Refuse: missing,
   empty, non-SQLite, or `PRAGMA user_version == 0` with tables (the
   `_refuse_foreign_database` rule). The refusal points at the one
   sanctioned creator: `python -m rtb.api --init-db`. The launcher has
   NO init flag. Reusing `ApiSettings.validate_paths()` was rejected:
   `rtb/api/deps.py:61` imports `fastapi` at module level — the stdio
   process would drag the web framework and `rtb.mcp` would depend on
   `rtb.api`.
3. Registry preflight + `load_registry()`; loader/YAML errors →
   `SystemExit`.
4. Resolve terminal. `TerminalRegistry.get()` raises a BARE `KeyError`
   (`loader.py:176-178`) — caught, converted to `SystemExit` listing
   sorted known ids.
5. Cross-flag validation by mode (Decision 4).
6. Research only: `approve(registry, terminal_id,
   research_prefix=DEFAULT_RESEARCH_PREFIX)`. Runs BEFORE any
   filesystem side effect — a refused terminal creates nothing.
   `GuardRefusal` → `SystemExit` carrying the guard's own message.
7. Research only: `kernel_root` must EXIST — refused if absent, never
   created (it is repo source of truth, `backend/mql5/kernel`).
   `workspace_root` IS created, `parents=True`, announced on stderr
   with the exact resolved path. Why create: `backend/var/` is
   gitignored so the default is absent on a fresh clone, and
   `flow/verification.py:319` only ever does `mkdir(exist_ok=True)`
   WITHOUT `parents=True` — refusing here would make the default
   invocation unusable; not creating would fail later as an `OSError`
   buried in a per-tool envelope. The announcement is the typo
   mitigation (proposal risk table).
8. Research only: build the three adapters (factory refusals →
   `SystemExit`).
9. **Research only, REVISED (follow-up round, finding W1).**
   `rtb.storage.db.connect(--db)` (idempotent migrations;
   `SchemaDowngradeError`/`StorageError` → `SystemExit`). This step
   originally ran unconditionally for BOTH modes, justified as
   "validating the full schema migrates cleanly is a legitimate,
   mode-independent startup check." That justification is RETRACTED: a
   review finding proved `audit_readonly`'s server never references the
   resulting `sqlite3.Connection` at all — its 3 read tools carry no DB
   context, and the connection only ever fed
   `AuthoringWorkspace`/`VerificationWorkspace` inside the `research`
   branch. Running it unconditionally meant every `audit_readonly` launch
   silently migrated the operator's database and flipped it to
   `journal_mode=WAL` — a durable, unannounced write on a terminal whose
   granted capabilities never read that file, not a "startup check." The
   call now runs ONLY inside the `research` branch, immediately after
   adapter construction and before context construction (step 8 above);
   `audit_readonly` opens no MIGRATING connection at all. It is not "no
   database access": step 2's read-only preflight (`file:...?mode=ro`)
   runs for BOTH modes and does open `--db`, which is what validates it
   exists and is a real RTB database. That open cannot create or migrate
   a file, but — like any SQLite open of a WAL-mode database, read-only
   included — it does leave `-shm`/`-wal` sidecars beside it.
10. Build contexts by mode — `audit_readonly`: none (3 read tools);
    `research`: `AuthoringContext` + `VerificationContext` with
    `now_fn = datetime.now(UTC).isoformat`-shaped and the Decision-1
    `usage_fn`. `RtbMcpServer.__init__` stays the fail-closed backstop.
11. `MT5Connection(api=MetaTrader5, cfg=...)` with mode-derived
    `portable`; `connect()` at startup for BOTH modes (read tools need
    live IPC; failing at startup beats failing at first tool call).
    `TerminalNotInstalledError` → `SystemExit`.
12. Serve: `stdio_server()` + `run(read, write,
    create_initialization_options())` under `anyio.run`, inside
    `try/finally` (Decision 7).

## Decision 6 — stdout is protocol; stderr is the only log channel

`logging.basicConfig(level=logging.INFO, stream=sys.stderr)` —
explicit, not inherited from `StreamHandler`'s stderr default. Verified
import graph: the only `print(` under `backend/src/rtb` is the success
message in `api/__main__.py`'s `_init_db()`, which the launcher never
imports. Cited by FUNCTION, not by line, deliberately: this claim was
first written as `:253`, and this change's own docstring edits moved
that call twice inside a single session — a follow-up lens caught the
second citation (`:282`) already false on the tree that shipped it
(the call was at `:293`). A line number is a timestamp; the enclosing
function is what the claim is actually about;
`storage.db.connect`, `load_registry`, and `tester.guard.approve` emit
nothing to stdout; the SDK logs via `logging`. RED test: full startup
against fakes with stdout captured, asserted byte-empty.

## Decision 7 — Teardown re-derives `_disconnect_quietly`

`connection.disconnect()` runs in the `finally` of the serve block, on
every exit path. The reasoning of `api/routes/audits.py:139-163`
applies verbatim — a teardown error must never mask the real failure —
but the function is RE-DERIVED locally, not imported (same FastAPI drag
as Decision 5, plus router import side effects). Same contract: catch
`Exception`, `logger.exception` to stderr, and NOT `BaseException` —
`KeyboardInterrupt`/`SystemExit` still propagate after the disconnect
attempt.

## File Changes

| File | Action | Description |
|---|---|---|
| `backend/src/rtb/mcp/__main__.py` | Create | Launcher + `CampaignUsageUnavailableError` |
| `backend/tests/test_mcp_launcher.py` | Create | Fakes only; no live terminal |
| `backend/src/rtb/api/__main__.py` | Modified | Docstring-only, added by this change and revised in its own follow-up round (W2): records the launcher as a SECOND CLI entrypoint and its residual `--db` TOCTOU window. No behavior change. |
| `backend/tests/test_permissions.py` | Modified | `_MT5_IMPORT_ALLOWED_FILES` widened to add `mcp/__main__.py` — a **safety-scan allowlist exception**, not a relaxation of the no-trade invariant: the launcher is a second, equally reviewed composition root that imports the real `MetaTrader5` module by dependency injection (mirroring `api/deps.py`'s own pre-existing exception) and never calls a trade/order-mutation symbol on it; the file stays fully covered by the whole-tree forbidden-symbol scan. |

Follow-up round finding (W4a): the claim that previously stood here —
"`mcp/server.py`, `mcp/verification.py`, `mcp/authoring.py`, `flow/*`,
`api/*`, `permissions/*`: untouched" — was FALSE for two of those six:
`api/__main__.py` (docstring, above) and `test_permissions.py` (allowlist,
above). Both are recorded in the table now instead. `mcp/server.py`,
`mcp/verification.py`, `mcp/authoring.py`, `flow/*`, and every source
file under `permissions/` itself remain genuinely untouched — that
narrower claim still holds and was Decision 1's home partly chosen for.

## Testing Strategy

| What | Approach |
|---|---|
| Arg validation matrix | missing/forbidden flags per mode → exit 2 naming the flags |
| DB preflight | missing/empty/foreign `--db` → `SystemExit`, and NO file created (RED) |
| Unknown terminal | `SystemExit` listing known ids, no `KeyError` traceback |
| Mode→context matrix | audit serves exactly 3 tools; research serves 5+4+1 (+3 reads +3 declarations) |
| Mode→portable | pinned both directions (RED) |
| `usage_fn` refusal | dispatched `freeze_and_mint` returns the exact structured envelope with `"error": "CampaignUsageUnavailableError"` naming the missing seam (RED) |
| stdout purity | startup with stdout captured, asserted empty (RED) |
| Teardown | disconnect called on success, on exception, and not masking; fake raising in `disconnect()` |
| `approve()` gate | research path outside `C:/MT5/Research-` → `SystemExit` before any mkdir |

## Threat Matrix

| Boundary | Applicability | Design response / RED test |
|---|---|---|
| stdio protocol channel | **Applicable** — one stray stdout byte corrupts JSON-RPC | Decision 6; stdout-purity RED test |
| Phantom-file creation | **Applicable** — `sqlite3.connect` creates missing files | Decision 5 step 2; refuse-before-create RED test |
| Filesystem creation | **Applicable** — `parents=True` can materialize a typo path | Created only after all refusals, announced on stderr; ordering RED test |
| Process integration | **Applicable** — composes adapters that spawn `terminal64.exe` | No new spawn path: the structural guard keeps every spawn inside `rtb.tester.process.launch()`; `approve()` gates the terminal; adapters unchanged |
| Documentation-like paths / executable classification | N/A — no file-classification logic |
| Git repository selection / commit / push / PR automation | N/A — no VCS automation |

## Safety Invariant

No new `Capability` member; no `MODE_CAPABILITIES` change; tools are
registered exclusively through `build_toolset()` via `RtbMcpServer`,
unchanged. An audit server is built with zero contexts — 3 read tools,
structurally. `__main__.py` falls under the whole-tree no-trade source
scan (`test_permissions.py::TestNoTradeCapabilityExists`) automatically.
Success criterion: `Capability` and `MODE_CAPABILITIES` byte-identical.

## Migration / Rollout

No migration, no schema change, no new capability. Durable writes are
mode-dependent (follow-up round, W1/W3, mirroring proposal.md's Rollback
Plan): `audit_readonly` runs only the read-only preflight and leaves the
database file byte-identical (measured: same sha256 and size across a
full stdio session), though that preflight open still creates the usual
`-shm`/`-wal` sidecars beside a WAL-mode database;
`research` legitimately runs `db.connect()`'s idempotent migrations
because its contexts need a live connection — intentional, not a
rollback concern. Delivery per proposal: auto-chain — PR1 entrypoint core
+ audit path fully served; PR2 research contexts + adapter wiring + typed
refusal. Rollback: delete the two new files; today's CODE is restored
exactly (it does not, and need not, revert any database a prior
`research` launch already migrated).

## Known Limitations and Follow-Ups

1. **Real campaign usage from the DB** — what Decision 1 defers; its
   own change, since it is safety-relevant design.
2. **`make_real_diagnostic_fn`'s guessed log path** — validate against
   a real terminal in the gated E2E.
3. **Sync work in async handlers** (`server.py:490-496`) blocks the
   stdio event loop; tolerable for a single-operator tool; disclosed,
   not repaired here.
4. **Late usage refusal** — a mint attempt runs the authoritative
   re-verification before refusing (Decision 1 disclosure).

## Open Questions

None.
