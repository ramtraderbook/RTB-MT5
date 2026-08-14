# Design: Professional Operator Flow

## Technical Approach

Add an operator layer around existing campaign, orchestrator, and approved-export roots. Backend projections compose forms, readiness, commands, jobs, and exports; React renders those contracts without copying engine defaults. Engines, gates, evidence tables, and the structural no-trade invariant remain unchanged.

## Architecture Decisions

| Decision | Choice | Rejected alternative | Rationale |
|---|---|---|---|
| Creation schema | Build versioned field descriptors from `CampaignLimits`, engine config dataclasses, and request requiredness | React templates/defaults | One backend authority; omitted, nullable, defaulted, collection, and non-canonical `seed` remain distinct. |
| Pipeline profiles | Extract config decoding/canonical comparison to a tester-free `rtb.pipeline_config` leaf | Import `rtb.orchestrator.bootstrap` from API | Bootstrap reaches `rtb.tester`; both API and orchestrator may safely import the leaf. |
| MT5 inventory | Move CIM enumeration and executable-path classification into read-only `rtb.process_inventory`; tester guard and API readiness share it | API importing tester; kill button | Preserves the dependency boundary and detect-never-kill rule. |
| Jobs | Persist closed job kinds and launch a supervisor that dispatches only whitelisted module/argument builders with `shell=False` | Run pipeline in request; PID-only record | Durable output/exit status survives API restart; no arbitrary command channel. |
| Binding | Add an atomic next-start rebind using `binding_for_campaign`/`write_binding` | Claiming the open MCP changed | The response explicitly separates file state from immutable open-session state. |
| Export | Reuse the job supervisor for confined, no-overwrite `rtb.approved` export | API writing bundles directly | Preserves composition-root ownership and makes repeat requests idempotent. |

## Data Flow

```text
React -> API projections -> campaign/binding/process leaves -> SQLite
React -> POST drive/export -> operator_jobs -> supervisor -> existing CLI root
                 ^                 |              |
                 +-- poll GET -----+--- result ---+
```

## File Changes

| Area | Action | Description |
|---|---|---|
| `backend/src/rtb/{campaign_schema,pipeline_config,process_inventory}.py` | Create | Backend-derived schema, safe profile loading, read-only process classification. |
| `backend/src/rtb/operator_jobs/` | Create | Repository, service, closed dispatcher, supervisor, reconciliation. |
| `backend/src/rtb/storage/{schema,operator_jobs}.py` | Modify/Create | Migration 31 and typed job persistence. |
| `backend/src/rtb/api/{deps,models,app}.py`, `api/routes/` | Modify/Create | Schema, readiness, rebind, drive/job, export endpoints. |
| `frontend/src/{api,pages,components}/` | Modify/Create | Wizard, immutable preview, guidance, readiness, polling, export, checklist/brief recipes. |
| `scripts/dev.py`, `CLAUDE.md`, tests | Modify | Preflight before restart, revised contracts, coverage. |

## Interfaces / Contracts

- `GET /campaigns/creation-schema` returns `{schema_version, fields[]}`; each field has `path`, `kind`, `required`, `nullable`, optional `default`, `collection`, and `write_once`. Empty optional inputs are omitted, never serialized as `null`.
- Readiness/command projection returns candidate next stage, binding truth, selectable research terminal/profile, exact argument vector plus PowerShell display command, and blockers. Profiles are confined beneath configured roots and must canonical-match the campaign pin.
- `POST /campaigns/{id}/bind` returns `file_campaign_id`, `ready_for_next_start`, and `open_session_cannot_be_updated: true`.
- `POST /candidates/{id}/drive` requires terminal/profile and `oos_spend_confirmed: true` whenever the current state can still reach first OOS. Duplicate active requests return the existing job. `GET /operator-jobs/{id}` exposes `queued|running|succeeded|refused|failed|lost`.
- Jobs store kind, candidate/campaign/terminal, normalized arguments, PID plus creation-time/executable/command fingerprint, timestamps, output, exit code, and error. A partial unique index excludes concurrent active drive jobs per terminal. Startup and reads reconcile fingerprints; mismatch never signals or kills a process.
- Export accepts an approved candidate only, confines destination below `approved_root`, never exposes overwrite/install, and returns the verified existing bundle when already present.
- P6 recipes are bounded backend data that produce copyable MCP briefs only; no MQL5 or candidate minting occurs in React.

## Testing Strategy

| Layer | Coverage |
|---|---|
| Unit | Schema derivation/default omission; config-pin equality; process classification; binding text; path confinement; job transitions/fingerprints/idempotency. |
| Integration | Migration 31; sanctioned routes; 422 before campaign writes; OOS confirmation; terminal exclusion; supervisor exit/output and restart recovery; export refusal/reuse. |
| Frontend/E2E | Activated true/false guidance, date/wizard payloads, immutable preview, readiness blockers, job polling terminal states, export and authoring checklist. Full pytest, Ruff, Vitest, lint/build remain gates; real MT5 stays gated. |

## Threat Matrix

| Boundary | Applicability | Safe/failure behavior and RED test |
|---|---|---|
| Documentation-like paths | N/A: no executable classification by filename | No task. |
| Git repository selection | N/A: no Git invocation | No task. |
| Commit state | N/A: no VCS mutation | No task. |
| Push state | N/A: no VCS mutation | No task. |
| PR commands | N/A: no PR automation | No task. |

Process integration is applicable outside the reference rows: RED tests prove argument-list dispatch rejects unknown job kinds/extra flags/traversal, fingerprint mismatch becomes `lost`, foreign MT5 is only reported, and no image-name/enumerate-and-kill pattern exists.

## Migration / Rollout

Migration 31 is additive; deploy schema/read surfaces before mutation UI, then enable P0-P6 slices. Rollback removes routes/UI and leaves inert job rows/table; never downgrade schema or alter existing evidence/bundles. Existing CLIs remain the fallback throughout.

## Open Questions

None.
