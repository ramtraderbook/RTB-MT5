"""Typed errors for `rtb.flow` — the pure, no-IO strategy-design
contract validator's own error hierarchy (change
`rtb-flow-generation-front`, Slice 1).

Mirrors `rtb.campaign.errors`'s discipline: `rtb.flow` never raises or
catches an `rtb.campaign`/`rtb.storage` exception type as part of its
own control flow, so the design contract and its validator stay
testable and reasoned about independently of the candidate state
machine and the storage layer.

- `ContradictionError`: raised by `validate_strategy_design()` when a
  `StrategyDesign`'s `risk` (position-sizing) mode is internally
  contradictory at the design level — defense-in-depth over
  `PositionSizing`'s own pydantic cross-field validator (design §
  "Validator", rule 1).
- `ParameterBoundsError`: raised when a `ParameterDefinition`'s numeric
  bounds are invalid — non-positive `step`, `minimum >= maximum`, or
  `default` outside `[minimum, maximum]` (design § "Validator", rule 2).
- `ParameterPolicyError`: raised for parameter-declaration POLICY
  violations that are not bounds violations — duplicate
  (case-insensitive) names, a name colliding with a kernel-reserved
  `Inp*` input, an `optimizable` parameter whose range yields exactly
  one value, or a declared/optimizable-parameter-count/grid-combination
  cap exceeded (design § "Validator", rules 3-4).
- `CapabilityPolicyError`: raised when a `StrategyDesign`'s
  `required_capabilities` declares a `tier == sensitive` capability
  (fail-closed security policy — DLLs/WebRequest/external
  processes/credentials) or a duplicate capability name (design §
  "Validator", rule 5).
- `AcceptanceExamplePolicyError` (change `rtb-flow-verification-
  hardening-r1`, round 2, design-round2.md § R2-B): raised ONLY by
  `validate_strategy_design_for_registration()` (never by the
  structural `validate_strategy_design()`) for an `acceptance_examples`
  ADMISSION-policy violation that must gate FIRST registration but
  never re-fire against an already-registered design read back from
  storage — an explicit `condition_tolerances` value exceeding its own
  reading's scale-proportional ceiling (finding B1), or mutually
  contradictory/discrimination-free `expected_long_signal`/`expected_
  short_signal` values (finding B5).
- `DirectionDeclarationError` (feature `rtbmt5-001-pivot-r2-
  verification`, work unit T4a): raised ONLY by `validate_strategy_
  design_for_registration()` when a NEW design's `declared_directions`
  is absent/`null` — the same ADMISSION-only discipline as the rule
  above, and for the same reason: every design registered before that
  field existed carries `None`, so re-running the rule against a stored
  design would brick its next verification or mint.

Pydantic's own `ValidationError` remains the SHAPE/type layer's error —
`validate_strategy_design()` never raises it; it only ever raises one of
the typed errors below, in first-violation-wins order.

`GenerationError` (change `rtb-flow-generation-front`, Slice 2, design §
"Loop State Machine") is a SEPARATE branch off `FlowError` for the
open-generation + repair loop (`rtb.flow.generation`,
`rtb.flow.deps`) — deliberately NOT a `DesignValidationError` subclass,
since it never concerns `StrategyDesign` shape/policy validity, only
the loop's OWN configuration/workspace/kernel invariants:

- `GenerationConfigError`: a `GenerationDeps`/`GenerationLimits`
  contract violation (a non-`int`/bool/negative limit field), or a
  real-adapter construction-time refusal (`rtb.flow.adapters`) -- an
  out-of-tree `staging_root`, a `candidate_id` whose staged directory
  name would not resolve under the adapter's own dedicated
  `rtb-generation` staging root, or a non-positive `min_trades`. NOTE:
  this error does NOT itself enforce "the scaffold `workspace_root`
  resolves under `backend/var/`" -- no such check exists in this Slice;
  `scaffold_project()` only guards the NARROWER `candidate_id`
  path-traversal case (below). Enforcing that a caller-supplied
  `workspace_root` itself stays under `backend/var/` is left to the
  production caller Slice 4 introduces, not to `rtb.flow.generation`
  itself.
- `ProjectLayoutError`: a scaffolded project's own on-disk invariant is
  broken (an expected file/directory missing or malformed after
  `scaffold_project()` writes it, or a `candidate_id` that is not a
  safe path segment / would resolve its project directory outside the
  given `workspace_root` -- the actual guard `scaffold_project()`
  enforces, defense-in-depth on top of the `candidate_id` shape check).
- `WorkspaceOwnershipError`: another process already owns the same
  generation workspace. Generation refuses before scaffolding, purging,
  or writing so two callers cannot corrupt each other's artifacts.
- `KernelIntegrityError`: a copied `Include/RTB/*.mqh` file's sha256 no
  longer matches its `backend/mql5/kernel/` source of truth — raised by
  both `scaffold_project()` and every `run_generation_loop()` iteration
  that re-verifies the hash pin.

Loop exhaustion (every stage's repair budget spent) is a RESULT
(`GenerationResult(kind=GENERATION_FAILED, ...)`), never an exception —
none of the three errors above is ever raised for that case.

`DiagnosticParseError` (change `rtb-flow-generation-front`, Slice 3,
design § "Diagnostic-log parser") is raised by
`rtb.flow.diagnostics.parse_diagnostic_log()`/`extract_signal_evals()`
-- a SIBLING of `GenerationError`, not a subclass -- mirroring
`rtb.tester.report.parse_report()`'s own "never return a partial
result" fail-closed parsing discipline: an `RTB|`-marked log line that
does not match the expected shape, a kernel-version mismatch, a
payload-grammar violation, or an unrecognized/malformed `SIGNAL_EVAL`
reserved key all raise this immediately rather than silently skipping
or partially trusting the offending line. `rtb.flow.generation`'s
SEMANTIC stage catches this INSIDE the loop and converts it to repair
feedback consuming `GenerationLimits.max_semantic_repairs` -- see that
module's own docstring for why (a parse failure is about content the
candidate's own generated code emitted via `Signal_Log`, a candidate
defect, never an infrastructure fault).

`MintingError` (change `rtb-flow-generation-front`, Slice 4a, design-
slice4a.md § "Typed errors") is a THIRD sibling branch off `FlowError` --
alongside `DesignValidationError` and `GenerationError`/
`DiagnosticParseError` -- for `rtb.flow.minting`, the sanctioned writer
that turns a `GENERATED` `GenerationResult` into a `candidates` row.
Deliberately NOT a `GenerationError` subclass: it concerns the
storage-binding/write-sequence layer downstream of generation, not the
generation loop's own configuration/workspace/kernel invariants.

- `GenerationNotSuccessfulError`: raised by `mint_generated_candidate()`
  when called with a `generation_result.kind` that is not `GENERATED`
  (design § "Minting writer", guard 0) -- checked BEFORE any DB access,
  pure.
- `StrategyDesignBindingError`: raised by `mint_generated_candidate()`
  when the freshly re-read `strategy_designs` row does not match the
  expected binding -- `status != 'DRAFTED'`, `campaign_id !=
  campaign.id`, `candidate_id IS NOT NULL`, or `design_json !=
  design.model_dump_json()` (design § "Minting writer", step 2a) -- and
  by `record_generation_failure()` when the fresh row's `status !=
  'DRAFTED'`. No mutation in either case.

`AuthoringError` (change `rtb-flow-generation-front`, Slice 4b-i,
design-slice4b-i.md § "Typed errors") is a FOURTH sibling branch off
`FlowError` -- alongside `DesignValidationError`,
`GenerationError`/`DiagnosticParseError`, and `MintingError` -- for
`rtb.flow.authoring`, the four pure register/list/read/write workspace-
authoring functions the `AUTHOR_STRATEGY` MCP capability's tools
delegate to. Deliberately NOT a `MintingError`/`GenerationError`
subclass: it concerns the workspace-authoring layer's own path-
confinement and design-lifecycle-coupling invariants, upstream of both
generation and minting.

- `WorkspacePathError`: a `design_id`/`relpath` shape violation
  (unsafe slug, absolute/drive-qualified/`..`-containing relpath), or a
  target resolving outside the design's own workspace (`list`/`read`)
  or its `Experts/` write base (`write`) -- traversal, absolute path,
  drive anchor, or symlink escape (design § "write_project_file --
  the first write-capable MCP tool", the 9-step write-sandbox
  algorithm).
- `ProjectFileNotFoundError`: `list`/`read` against a missing
  workspace directory or a missing `relpath`.
- `DesignRegistrationError`: `register`'s draft conflict (duplicate
  `design_id`, inactive campaign -- wrapping `sqlite3.IntegrityError`),
  or `write` against a non-`DRAFTED`/absent `strategy_designs` row.

`VerificationError` (change `rtb-flow-generation-front`, Slice 4b-ii,
design-slice4b-ii.md § "Typed errors") is a FIFTH sibling branch off
`FlowError` -- alongside `DesignValidationError`,
`GenerationError`/`DiagnosticParseError`, `MintingError`, and
`AuthoringError` -- for `rtb.flow.verification`, the pure verify/mint
functions the `VERIFY_STRATEGY`/`MINT_CANDIDATE` MCP capabilities'
tools delegate to. Deliberately NOT an `AuthoringError`/`MintingError`/
`GenerationError` subclass: it concerns the verify/mint surface's own
design-lookup and artifact-presence invariants, downstream of authoring
and upstream of (but distinct from) minting itself.

- `DesignNotFoundError`: no `strategy_designs` row exists for
  `design_id` (every verify tool + `freeze_and_mint`).
- `DesignNotDraftedError`: `freeze_and_mint` against a non-`DRAFTED`
  (absent/`GENERATED`/`GENERATION_FAILED`) design.
- `SourceArtifactMissingError`: the authored `Experts/<strategy_id>.mq5`
  is absent (`verify_compile`/`verify_static`/`freeze_and_mint`).
- `CompiledArtifactMissingError`: the `.ex5` is absent
  (`verify_smoke`/`verify_semantic`/`freeze_and_mint`).
- `CampaignNotFoundError`: `freeze_and_mint` was called with a
  `campaign_id` that has no `campaigns` row (fix round, WARNING 2 --
  previously `CampaignRepository.get()`'s bare `KeyError` was caught by
  the MCP adapter's `except KeyError` and mislabeled "missing required
  argument", even though `campaign_id` WAS supplied; this typed error
  maps correctly via the adapter's `except FlowError` path instead).
- `StaleCompiledArtifactError`: `freeze_and_mint` was about to mint the
  pre-existing `.ex5` artifact, but its recorded compiled-source sha256
  sidecar (`Experts/<strategy_id>.ex5.srcsha256`, written by
  `verify_compile()` on a successful compile) is missing or no longer
  matches the CURRENT authored `.mq5` source's sha256 -- i.e. the source
  was edited (`write_project_file`) after the last successful compile
  without recompiling. Refusing to mint here prevents freeze from
  binding a candidate's `code_sha256` to a `.ex5` that does not
  correspond to the source that was just re-validated (fix round,
  WARNING 3)."""

from __future__ import annotations

__all__ = [
    "AcceptanceExamplePolicyError",
    "AuthoringError",
    "CampaignNotFoundError",
    "CapabilityPolicyError",
    "CompiledArtifactMissingError",
    "ContradictionError",
    "DesignNotDraftedError",
    "DesignNotFoundError",
    "DesignRegistrationError",
    "DesignValidationError",
    "DiagnosticParseError",
    "DirectionDeclarationError",
    "FlowError",
    "GenerationConfigError",
    "GenerationError",
    "GenerationNotSuccessfulError",
    "KernelIntegrityError",
    "MintingError",
    "ParameterBoundsError",
    "ParameterPolicyError",
    "ProjectFileNotFoundError",
    "ProjectLayoutError",
    "SourceArtifactMissingError",
    "StaleCompiledArtifactError",
    "CampaignUsageMismatchError",
    "StrategyDesignBindingError",
    "VerificationError",
    "WorkspacePathError",
    "WorkspaceOwnershipError",
]


class FlowError(Exception):
    """Base class for every typed error raised by `rtb.flow`."""


class DesignValidationError(FlowError):
    """Base class for every semantic-policy violation
    `validate_strategy_design()` raises against an otherwise
    shape-valid `StrategyDesign`."""


class ContradictionError(DesignValidationError):
    """The design's `risk` (position-sizing) mode is internally
    contradictory — defense-in-depth re-check over `PositionSizing`'s
    own pydantic model validator."""


class ParameterBoundsError(DesignValidationError):
    """A `ParameterDefinition`'s numeric bounds are invalid:
    non-positive `step`, `minimum >= maximum`, or `default` outside
    `[minimum, maximum]`."""


class ParameterPolicyError(DesignValidationError):
    """A parameter-declaration POLICY violation: duplicate
    (case-insensitive) name, a name colliding with a kernel-reserved
    `Inp*` input, an unoptimizable `optimizable` range (exactly one
    value), or a declared-count/optimizable-count/grid-combination cap
    exceeded."""


class CapabilityPolicyError(DesignValidationError):
    """A `sensitive`-tier capability was declared (rejected fail-closed
    by security policy), or `required_capabilities` contains a
    duplicate capability name."""


class AcceptanceExamplePolicyError(DesignValidationError):
    """An `acceptance_examples` ADMISSION-policy violation, raised ONLY
    by `validate_strategy_design_for_registration()` (change
    `rtb-flow-verification-hardening-r1`, round 2, design-round2.md
    § R2-B) -- an explicit `condition_tolerances` value exceeding its
    own reading's scale-proportional ceiling (finding B1), or mutually
    contradictory/discrimination-free `expected_long_signal`/`expected_
    short_signal` values (finding B5). Deliberately never raised by the
    structural `validate_strategy_design()`, since both rules could
    otherwise re-fire against an already-registered design read back
    from storage."""


class DirectionDeclarationError(DesignValidationError):
    """A NEW design admission declared no supported direction.

    Raised ONLY by `validate_strategy_design_for_registration()` (feature
    `rtbmt5-001-pivot-r2-verification`, work unit T4a) when
    `StrategyDesign.declared_directions` is absent/`null` or an
    in-process model copy bypasses shape validation with an empty or
    noncanonical declaration. Deliberately never raised by the structural
    `validate_strategy_design()`, since every design registered before
    that field existed carries `None` and would otherwise brick the next
    read-back, verification or mint (R2-B).

    The declaration is the AUTHOR's, never an inference: this error is
    the refusal that keeps the codebase from inventing one. Ordinary
    input with `[]` or an unknown token is refused earlier by the shape
    layer's `ValidationError`; the admission gate additionally refuses
    invalid values supplied through `model_copy(update=...)`."""


class GenerationError(FlowError):
    """Base class for every typed error raised by the Slice 2
    generation scaffolding + bounded repair loop (`rtb.flow.generation`,
    `rtb.flow.deps`) — see this module's docstring for why this is a
    sibling of, not a subclass of, `DesignValidationError`."""


class GenerationConfigError(GenerationError):
    """A `GenerationDeps`/`GenerationLimits` construction-time contract
    violation (fail-closed, mirrors `RetryPolicy`/`SmokeConfig`): a
    limit field that is not a real `int` (a `bool` or a NaN-shaped
    value), or a negative limit -- OR a real-adapter (`rtb.flow.
    adapters`) construction/staging-time refusal: an out-of-tree
    `staging_root`, a staged candidate directory name that would not
    resolve under the adapter's own dedicated `rtb-generation` staging
    root, or a non-positive `min_trades`. This error does NOT enforce
    "workspace_root resolves under `backend/var/`" -- see this module's
    docstring for why no such guard exists in this Slice, and
    `ProjectLayoutError` below for the guard that DOES exist."""


class ProjectLayoutError(GenerationError):
    """A scaffolded generation workspace's own on-disk invariant is
    broken — an expected file or directory `scaffold_project()` itself
    is supposed to have written is missing or malformed, OR a
    `candidate_id` that is not a safe path segment / whose resulting
    project directory would resolve outside the given `workspace_root`
    (`scaffold_project()`'s actual path-traversal guard). NOTE this is
    narrower than "workspace_root itself stays under `backend/var/`" --
    that broader guard does not exist in `rtb.flow`; it belongs to
    whatever production caller Slice 4 introduces."""


class WorkspaceOwnershipError(GenerationError):
    """Another process owns the requested generation workspace."""


class KernelIntegrityError(GenerationError):
    """A copied `Include/RTB/*.mqh` file's sha256 no longer matches its
    `backend/mql5/kernel/` source of truth — raised by both
    `scaffold_project()` (initial copy) and every `run_generation_loop()`
    iteration's re-verification pass."""


class DiagnosticParseError(FlowError):
    """A raw diagnostic-mode log's text does not match this codebase's
    own `RTB|<version>|<event>|<payload>` emission contract (change
    `rtb-flow-generation-front`, Slice 3, `rtb.flow.diagnostics`) --
    a line carrying the `RTB|` marker but not the 4-field shape, a
    kernel-version mismatch, a payload-grammar violation (a `;`-segment
    with no `=`, or a duplicate key within one payload), or a
    `SIGNAL_EVAL` record missing/malformed one of its six reserved keys
    or carrying a non-numeric extra key. A SIBLING of `GenerationError`,
    not a subclass -- see this module's own docstring for why."""


class MintingError(FlowError):
    """Base class for every typed error raised by the Slice 4a minting
    writer (`rtb.flow.minting`) -- see this module's docstring for why
    this is a sibling of, not a subclass of, `GenerationError`/
    `DesignValidationError`."""


class GenerationNotSuccessfulError(MintingError):
    """`mint_generated_candidate()` was called with a
    `generation_result.kind` that is not `GENERATED` -- checked BEFORE
    any DB access, pure (design-slice4a.md § "Minting writer", guard
    0)."""


class StrategyDesignBindingError(MintingError):
    """The freshly re-read `strategy_designs` row does not match the
    expected binding: `status != 'DRAFTED'`, `campaign_id !=
    campaign.id`, `candidate_id IS NOT NULL` (`mint_generated_
    candidate()`'s guards), or `status != 'DRAFTED'`
    (`record_generation_failure()`'s own guard) -- no mutation
    performed (design-slice4a.md § "Minting writer")."""


class CampaignUsageMismatchError(MintingError):
    """The `CampaignUsage` a caller supplied for the campaign-limit
    check does not describe the candidate that same call would persist
    (`usage.generation`/`usage.complexity_score` disagree with the
    `generation`/`complexity_score` arguments). `usage` is produced by
    an injected `usage_fn` that never sees those arguments, so nothing
    else ties the numbers the ceilings are checked against to the
    numbers written to the row -- no mutation performed."""


class AuthoringError(FlowError):
    """Base class for every typed error raised by the Slice 4b-i pure
    workspace-authoring functions (`rtb.flow.authoring`) -- see this
    module's own docstring for why this is a FOURTH sibling branch,
    not a subclass of `MintingError`/`GenerationError`/
    `DesignValidationError`."""


class WorkspacePathError(AuthoringError):
    """A `design_id`/`relpath` shape violation, or a target resolving
    outside the design's own workspace (`list_project_files`/
    `read_project_file`) or its `Experts/` write base
    (`write_project_file`): traversal, an absolute path, a drive
    anchor, or a symlink escape (design-slice4b-i.md, the 9-step
    write-sandbox algorithm)."""


class ProjectFileNotFoundError(AuthoringError):
    """`list_project_files`/`read_project_file` against a missing
    workspace directory, or `read_project_file` against a missing
    `relpath`."""


class DesignRegistrationError(AuthoringError):
    """`register_strategy_design()`'s draft conflict (a duplicate
    `design_id`, or an inactive campaign -- wrapping
    `sqlite3.IntegrityError`), or `write_project_file()` against a
    design whose `strategy_designs` row is not `DRAFTED` (absent,
    `GENERATED`, or `GENERATION_FAILED`)."""


class VerificationError(FlowError):
    """Base class for every typed error raised by the Slice 4b-ii pure
    verify/mint functions (`rtb.flow.verification`) -- see this module's
    own docstring for why this is a FIFTH sibling branch, not a subclass
    of `AuthoringError`/`MintingError`/`GenerationError`/
    `DesignValidationError`."""


class DesignNotFoundError(VerificationError):
    """No `strategy_designs` row exists for `design_id` -- raised by
    every verify function and by `freeze_and_mint`."""


class DesignNotDraftedError(VerificationError):
    """`freeze_and_mint()` was called against a `strategy_designs` row
    that is absent or not `DRAFTED` (`GENERATED`/`GENERATION_FAILED`) --
    checked BEFORE any artifact resolution; mints nothing."""


class SourceArtifactMissingError(VerificationError):
    """The authored `Experts/<strategy_id>.mq5` does not exist under a
    design's own workspace -- `verify_compile`/`verify_static`/
    `freeze_and_mint` all require it; `write_project_file` must run
    first."""


class CompiledArtifactMissingError(VerificationError):
    """The compiled `Experts/<strategy_id>.ex5` does not exist under a
    design's own workspace -- `verify_smoke`/`verify_semantic`/
    `freeze_and_mint` all require it; `compile_project` must run
    first."""


class CampaignNotFoundError(VerificationError):
    """`freeze_and_mint()` was called with a `campaign_id` that has no
    `campaigns` row -- raised by wrapping `CampaignRepository.get()`'s
    bare `KeyError` so the MCP adapter maps it via its `except FlowError`
    path instead of misreporting it as a missing argument (fix round,
    WARNING 2)."""


class StaleCompiledArtifactError(VerificationError):
    """`freeze_and_mint()` refuses to mint: the pre-existing `.ex5`'s
    recorded compiled-source sha256 sidecar is missing, or no longer
    matches the CURRENT authored `.mq5` source's sha256 -- the source
    was edited after the last successful `compile_project` call without
    recompiling (fix round, WARNING 3)."""
