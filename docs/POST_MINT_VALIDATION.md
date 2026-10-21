# Validate one exact post-mint binary

A finite post-mint validation grant permits one Model1 smoke of an already
published native strategy version when its original authoring mission has expired
or spent its budget. It preserves that mission as historical binding; it does not
renew it, change the EA, or authorize another compile, mint or pipeline run.
This guide is documentation, **not permission to execute**. Grant creation and
native execution require future explicit operational authorization.

## Quick path

Use the currently bound research session with `VERIFY_STRATEGY`. First verify the
existing exact minted source, binary and compile receipt. If any artifact is
missing or altered, stop: do not reconstruct it or recompile under this grant.

1. After human authorization, call `grant_post_mint_validation` with only the
   version and human permission terms. Replace every angle-bracket placeholder;
   the expiry must be an explicit future UTC timestamp, not a literal placeholder.

```json
{
  "version_id": "<exact-published-version-id>",
  "actor": "<authorizing-operator>",
  "idempotency_key": "<unique-human-authorization-intent>",
  "expires_at_utc": "<UTC-expiry-in-ISO-8601-with-Z>",
  "total_wall_seconds": 120,
  "runtime_seconds": 60,
  "capture_bytes": 1024
}
```

These finite numbers illustrate argument types, not recommended operational
budgets. The backend derives and freezes 19 native subject pins, including
publication/provenance, historical mission, campaign/design/candidate, captured
profile, evidence window/minimum, authored/instrumented source, binary, receipt
and kernel identities. The caller supplies no artifact paths, hashes, proofs,
mission/profile/window/minimum or verdict. Successful creation returns an opaque
`grant_id`: an **unconsumed**, maximum-one Model1 smoke permission, not a native
execution, claim or qualification.

2. Call `run_smoke` with the exact native design id and the **actual returned**
   `grant_id` as `validation_authorization_id`. Copy it unchanged; never derive or
   reconstruct it from a version, mission or reservation id.

```json
{
  "design_id": "<exact-native-design-id>",
  "validation_authorization_id": "<opaque-grant_id-returned-by-grant_post_mint_validation>"
}
```

Omit `mission_id` and `idempotency_key`: their input **presence**, even null, is
mutually exclusive with this route. The backend still checks the old mission
binding derived from native grant facts. Omitted tester limits use the grant's
caps, not generic 300-second/8-MiB defaults. Explicit `tester_timeout_seconds` and
`diagnostic_capture_limit_bytes` must equal those caps. Numbers must have the
required strict types (no booleans, numeric strings, null or nonfinite values).
Do not enable `smoke_diagnostics`: this route tests the exact minted binary,
without diagnostic reinstrumentation or recompilation.

3. Inspect persisted native evidence and the canonical same-version qualification.
   If needed, retry `register_strategy_version` with the same existing metadata;
   this is idempotent registration/projection, not another mint. Full technical
   qualification requires all four native checks—compile, static, semantic and
   smoke—to pass. A `smoke_qualified` subfield alone does not establish that.

## One-use lifetime and evidence

| Boundary | Contract |
| --- | --- |
| Deadline | Earlier of fixed expiry and creation time plus total wall budget; preparation counts. Replay never resets it. |
| Before reservation | Re-resolve the exact native subject and current bound session. Drift or invalid admission grants no dispatch authority. |
| Before tester callback | Only a newly created reservation can proceed, after a genuine **new** native claim and durable link to its actual run/receipt. |
| Final guard | Deadline and full remaining runtime are checked after all preparation, immediately before the trusted bounded tester adapter callback. Runtime/capture caps are immutable. |
| Replay or uncertainty | Spent capacity never dispatches again. Native failure, timeout, capture loss, crash or post-reservation expiry does not refund it. |

The closed 13-key `NativeSmokeClaim` evidence DTO is unchanged. Grants,
reservations and claim links are separate audit records, not caller proofs inside
that DTO. An expired unconsumed grant cannot execute; a consumed/uncertain one
stays spent. There is no refund, manual settlement, retry or old-budget top-up
route. A native claim without a persisted observation fails closed; it does not
rewrite an older PASS. An observation may finish late without authorizing another
execution.

The final guard is software admission at the trusted callback boundary, not an OS
scheduling guarantee or attestation of the image actually loaded by MT5.

## What this does not authorize

**Published ≠ technically qualified ≠ pipeline approved.** This permission says
nothing about financial quality, demo readiness or trading. It grants no drive,
Model4, OOS, semantic verification, mint, new policy or EA generation. A complete
pipeline needs separate program-supported admission, finite budgets and explicit
OOS scope; the original candidate and mission are not automatically upgraded.
Do not use unbounded legacy workarounds, replay closed authoring wrappers, or
publish a new global UI/viewer to bypass these boundaries.

An operational database needs a normal, separately authorized upgrade before the
new tables can be used. The canonical schema authority is
`rtb.storage.schema.latest_version()`, not a copied version number. Engineering
validation for this feature migrates only fresh temporary databases. Starting an
operational MCP server can migrate through `db.connect()`; **do not start it just
to inspect tools** without operational approval. Offline fake-boundary tests are
not native execution or qualification evidence.

See [the operator guide](GUIA_DE_USO.md) for the original-authorship versus reuse
boundary and subsequent pipeline/OOS decisions.
