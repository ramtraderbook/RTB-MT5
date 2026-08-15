# Delta for Web API

## MODIFIED Requirements

### Requirement: Read Endpoints Are Projection-Oriented With One Reconciliation Exception

Read endpoints MUST NOT mutate research evidence, pins, frozen rows, or baselines. `GET /operator-jobs/{job_id}` MAY reconcile owned-process evidence. Sanctioned POST actions SHALL be limited to campaign creation, natural-language request creation/advance, audit execution, next-start binding, candidate drive, and confined bundle export. Costly actions MUST accept bounded idempotency and return persisted target attribution.

(Previously: natural-language request actions and uniform idempotent attribution were absent.)

#### Scenario: Evidence reads remain mutation-free

- GIVEN persisted workflow data
- WHEN a list or detail route is called
- THEN stored research evidence is returned without mutation

#### Scenario: Operator-job read reconciles lifecycle evidence

- GIVEN an active job whose owned process is provably absent
- WHEN its projection is read
- THEN reconciliation MAY persist `lost` before returning without editing research evidence

#### Scenario: Mutation boundary

- GIVEN registered routes
- WHEN inspected
- THEN no arbitrary command, evidence edit, or order-mutation action exists

## ADDED Requirements

### Requirement: Research Request API Is Resumable

The API MUST create a typed request in automatic or staged mode and MUST advance only the next valid staged transition. Responses MUST expose request, stage, target, outcome, ambiguity, and job identifiers.

#### Scenario: Staged advance

- GIVEN a staged request at a persisted checkpoint
- WHEN its advance action is admitted
- THEN only the next valid stage starts and repeated admission is idempotent

#### Scenario: Invalid stage advance

- GIVEN a request cannot advance because clarification or terminality applies
- WHEN advance is requested
- THEN a typed 4xx refusal is returned and no job starts

