# Archive Report — RTB-Flow MCP Boundary Hardening

- **status:** archived, with recorded registry-hygiene findings
- **change:** `rtb-flow-mcp-boundary-hardening`
- **archived:** 2026-07-27
- **method:** delta spec merged into `openspec/specs/`, then the change folder
  moved to `openspec/changes/archive/`. The `specs/` delta folder is retained
  here as the historical record, per this repository's archive convention.

## Completion evidence

- `tasks.md`: **17 ticked, 0 open.**
- Implementation is on `main`: `df30df55` ("fix(flow): harden MCP boundary
  audit findings").
- `verify-report.md` from the original cycle is retained in this folder.
- Re-verified at archive time in a clean worktree at `origin/main`:
  **9/9 requirements and 15/15 scenarios SUPPORTED** against the shipped code
  with file:line evidence — 0 contradicted, 0 unverifiable. Full backend suite
  **3415 passed, 8 deselected** (this run INCLUDED
  `backend/tests/test_mcp_server.py`; the sibling storage archive report cites
  **3390 passed, 7 deselected** from a run using the `--ignore` for that file
  documented in `CLAUDE.md`, which accounts for the 25-test difference — the two
  numbers are the same tree, not two different states). Focused
  MCP/flow/permissions/storage subset **330 passed, 1 deselected**. Notably the
  dangling-symlink test really executed on this Windows host rather than
  skipping on privilege.

## Delta spec merged

| Delta | Destination | Kind |
|---|---|---|
| `specs/mcp-boundary-contract/spec.md` | `openspec/specs/mcp-boundary-contract/spec.md` | NEW capability |

## Corrections applied during the merge

The merged text is **not byte-identical** to the delta. Two statements were
imprecise in ways that would have caused a permanent registry defect. The delta
file in this folder is left verbatim; the divergence is recorded here.

1. **"accept only a top-level mapping argument container" -> the `None` case
   restored.** Shipped dispatch accepts `None` and converts it to `{}`
   (`backend/src/rtb/mcp/server.py:407-408`), and accepts any
   `collections.abc.Mapping`, not only `dict` (proven by a `UserDict` dispatch
   at `backend/tests/test_mcp_server.py:477-484`). The word "only" made the
   sentence false AND put it in direct contradiction with an existing permanent
   requirement — `openspec/specs/rtb-mcp/spec.md:47` states that dispatch "MUST
   treat `None` as an empty argument object". Merging verbatim would have
   shipped two contradictory requirements about the same function. The merged
   text now defers to `rtb-mcp` explicitly.

2. **"`CompileLaunchError` MUST remain a structured verification result" ->
   "normalized into the structured MCP error envelope".** It is not a
   verification result; it produces the error envelope (`status: "error"`), which
   the requirement's own scenario already stated correctly. The requirement
   sentence and its scenario disagreed with each other.

## 4R review of the merge itself

The merged text was reviewed by the four 4R lenses under lineage
`review-91fda32f2d7d3ab4` (native risk classification: high; 0 CRITICAL). No
finding required a change to this capability's merged text — the two corrections
above held up against the shipped code on re-verification. One SUGGESTION is
recorded and NOT fixed: the clause "verification verdicts MUST remain returned as
data" in *Closed Dispatch and Existing Result Semantics* is a normative
requirement with no matching `#### Scenario`, so it merges as an untraceable
clause. It is left alone because the same requirement is separately flagged
below as a near-verbatim duplicate of `rtb-mcp:45-76`; adding a scenario to a
requirement that may be deleted outright would be churn. Whichever way that
decision goes, the clause needs a scenario or a home.

## Registry-hygiene findings — NOT acted on, deliberately

Archive verification surfaced real duplication and one soft conflict across
capability folders. Acting on any of them means moving or deleting requirements
between capabilities, which is a registry-design decision outside this
archival's scope. They are recorded here so they are not lost.

> **FULLY RESOLVED, 2026-07-27 — across two follow-up changes.**
>
> The REGISTRY-STRUCTURE findings were closed by `rtb-registry-boundary-hygiene`.
> The two CODE findings were closed separately by
> `rtb-mcp-invalid-args-and-coverage`, because they were code changes rather
> than registry-design decisions:
>
> - **Dead-code note.** `InvalidArgumentsError` is no longer decorative.
>   `dispatch` now emits `InvalidArgumentsError.__name__` instead of a duplicated
>   string literal, so the class is the single source of truth for the payload's
>   `error` field. It is still deliberately NEVER raised — the asymmetry with
>   `ToolNotFoundError` is required by `rtb-mcp`, requirement "Direct Dispatch
>   Rejects Malformed Argument Containers", which mandates this condition be
>   RETURNED as data before any handler runs. That intent is now stated in the
>   class docstring instead of being inferable only from absence, and two tests
>   pin it: one that the emitted name is class-derived, one that dispatch does
>   not raise for any non-mapping container. The wire format is byte-identical.
> - **Test-coverage asymmetry.** `check_prior_attempts` was added to the
>   malformed-input parametrize list, taking it from four handlers to all five
>   (8 cases to 10). The handler's own `except (OSError, UnicodeError,
>   ValueError, TypeError, AttributeError)` clause always existed, so the code
>   was already compliant — this closed a coverage gap, not a defect. Verified by
>   mutation: removing `TypeError`/`AttributeError` from that clause fails
>   exactly the two new rows and leaves the other eight green.
>
> What the registry-structure change did: `Closed Dispatch
> and Existing Result Semantics` was DELETED (fully covered by `rtb-mcp`);
> `Capability-Name Trade Tripwire` moved to `terminal-permissions`;
> `Authoring Write-Base Symlink Rejection` moved to `rtb-flow-authoring` beside
> its sibling; `Authoring Storage Failure Envelope` was folded into
> `rtb-flow-authoring`'s existing SQLite-failure requirement as a narrowing
> amendment; and the C1 soft conflict was closed by enumerating the five
> structurally-handled tester types, with `rtb-mcp` amended to defer to that
> closed list instead of reading as an open-ended floor. The section below is
> left verbatim as the record of what was found and why it was deferred at the
> time.

**Duplications.** The following requirements in `mcp-boundary-contract` restate
rules already carried elsewhere in the registry:

- *Closed Dispatch and Existing Result Semantics* is a near-verbatim duplicate
  of `rtb-mcp:45-60` and `rtb-mcp:68-76`, and the existing version is strictly
  stronger (it also pins `None` -> empty, pins that the handler is not invoked,
  and forbids a duplicate JSON Schema engine). Its only non-duplicated content
  is the "verification verdicts remain data" clause — which, separately, is a
  normative clause with no matching scenario.
- *Narrow Failure Normalization* is the third statement of the "defects stay
  loud" rule, alongside `rtb-mcp:17`/`:39-43` and `rtb-flow-authoring:22`/`:31-35`.
  Its genuine increment is the type-level specificity.
- *Authoring Storage Failure Envelope* is the third statement of the envelope
  shape, alongside `rtb-flow-authoring:20-29` and `rtb-mcp:11-17`. Its genuine
  increment is narrowing the trigger to the typed `StorageError` hierarchy.
- *Post-Commit Strategy-Design Reload Error*, second scenario, duplicates
  `rtb-mcp:17` for the `freeze_and_mint` half (`StrategyDesignStateError` is a
  `StorageError`). The repository-side half is genuinely new.

**Arguably misplaced.** *Capability-Name Trade Tripwire* is a permissions /
structural-scan concern with no MCP-boundary content, sitting in this capability
only because of when it was fixed; it belongs beside
`terminal-permissions:39-65`. *Authoring Write-Base Symlink Rejection* is
complementary to — not a duplicate of — `rtb-flow-authoring:9-18` (that one
governs `workspace_root/<design_id>`, this one governs `design_root/Experts`),
and would sit more naturally next to its sibling.

**Soft conflict, unresolvable from the specs alone.** `rtb-mcp:11` requires
normalizing typed tester infrastructure failures *"including"* the compile-launch
and backtest/process families — open-ended, and readable as a floor. This
capability asserts the complement: failures not explicitly designated MUST
propagate. The shipped code sides with this capability — the catch list is
closed at `CompileLaunchError, GuardRefusal, ProcessLaunchError, BacktestError,
ReportParseError` (`backend/src/rtb/mcp/verification.py:151-157`), with
`ConfigError` and base `CompileError` propagating. Because neither spec writes
the list down, a future reader could satisfy `rtb-mcp:11` by widening the catch
and thereby violate this one. Enumerating the five types in whichever
requirement survives would close it.

**Dead-code note.** `InvalidArgumentsError` is defined and exported
(`backend/src/rtb/mcp/server.py:107`, `__all__:98`) but never raised or
instantiated; only the literal string `"InvalidArgumentsError"` is emitted
(`:411`). The spec language is accurate as written, but a reader will reasonably
assume the type is live.

**Test-coverage asymmetry.** *Malformed Nested Value Envelope* is structurally
satisfied for all five authoring handlers, but
`backend/tests/test_mcp_authoring.py:530-546` parametrizes only four —
`check_prior_attempts` is uncovered. The verification twin covers all five.

Note the mechanism, because it is easy to cite the wrong one: the
`TypeError`/`AttributeError` normalization is NOT done by the
`_map_database_error` wrapper applied at `backend/src/rtb/mcp/authoring.py:344-358`
— that wrapper catches only `StorageError` and `sqlite3.DatabaseError`
(`authoring.py:125-134`). It is done by the per-handler
`except (OSError, UnicodeError, ValueError, TypeError, AttributeError)` clauses
at `authoring.py:154, 172, 194, 217, 235`. The wrapper is what satisfies
*Authoring Storage Failure Envelope*; the per-handler clauses are what satisfy
this one.
