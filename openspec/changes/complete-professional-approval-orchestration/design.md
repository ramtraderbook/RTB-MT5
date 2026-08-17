# Design: Complete Professional Approval Orchestration

## Decision First

Keep `run_candidate_pipeline()` as the only driver and the existing freeze gate as approval authority. Bring forward the minimum `ProfessionalEvidenceCoordinator` contract in PR3, but defer its real diagnostic/tester producer adapter to PR4. Therefore PR3 is independently safe and useful as an authenticated storage/precondition boundary, while profile-bound campaigns fail closed until PR4 can issue causal authority. Legacy campaigns remain unchanged.

## Architecture Decisions

| Topic | Choice and rationale |
|---|---|
| Completed foundations | PR1 profile v2 provenance and PR2 receipt v3/HMAC attempt authority remain authoritative; do not duplicate them. |
| Causal identity | Add frozen `CausalRunIdentity`: stable campaign/profile/candidate/code identities plus professional `attempt_id`, reservation digest, receipt digest, diagnostic-run digest, and actual UTC window. Canonical JSON rejects missing or mixed identity. |
| Dependency contract | Pin an ordered manifest of exact `(indicator, timeframe)` dependencies. Validation requires one canonical observation per entry, no extras/duplicates, monotonic decision order, and all timestamps inside the attested window. |
| Authority | Extend PR2 `EvidenceAuthority`; the coordinator signs canonical identity + manifest + result bytes. Repository append and read require a configured authority and full deterministic validation. Direct/manual rows never authorize OOS. |
| PR3 rollout | Add coordinator contract, typed identity/manifest, authenticated repository, and one shared precondition. Do not call the current observer as a real producer: code inspection proves it has no authoritative diagnostic-receipt call site. Without a coordinator-issued signature, profile-bound PASS is impossible. |
| PR4 rollout | Implement the sole producer adapter at the real diagnostic/tester receipt boundary, persist through the same coordinator, then add true WFO/resume. The OOS writer and freeze call the same precondition; the driver only composes it. No second driver or parallel authority. |

## Data Flow

```text
PR3: manual/result JSON --X--> authenticated causal repository
     shared causal precondition --> OOS writer + approval freeze

PR4: driver -> ProfessionalEvidenceCoordinator -> attested tester run
          -> receipt + diagnostics -> causal derive/sign/persist
          -> true WFO -> shared precondition -> OOS -> freeze
```

## Contracts and Files

| File | Change |
|---|---|
| `causality/models.py` | `CausalRunIdentity`, dependency manifest, authenticated envelope. |
| `causality/validator.py` | Exact coverage/order/window and identity validation. |
| `causality/storage.py` | Authenticated append/read and shared decisive precondition. |
| `orchestrator/professional.py` | PR3 contract; PR4 composition/producer implementation. |
| `flow/causal_observer.py` | PR4 derives only from receipt-bound real diagnostics. |
| `campaign/service.py`, `campaign/approval_gate.py` | PR4 invoke the same precondition at OOS write/freeze. |
| `walkforward/professional.py`, `storage/schema.py` | PR4 true-WFO persistence/resume additions if current tables are insufficient. |

`CausalRunIdentity` includes `campaign_id`, `profile_sha256`, `candidate_id`, `code_sha256`, `attempt_id`, `reservation_sha256`, `receipt_sha256`, `diagnostic_run_sha256`, `window_from_utc`, and `window_to_utc`. The dependency manifest is a canonical tuple; authenticated payload bytes are versioned and signed with `EvidenceAuthority`.

## Testing and Threats

PR3 RED cases: synthetic 2099 timestamps, manual append, partial manifest, duplicate/mixed/out-of-order observations, missing identity, bad signature, and direct precondition replay. PR4 RED cases: no honest producer, receipt/diagnostic mismatch, direct OOS-writer bypass, direct freeze bypass, future selection, incomplete trials, freeze mutation, crash-after-freeze resume, and OOS-crash non-replay.

Process integration remains applicable: only the registered research executable in its owned Job may run; foreign PID, concurrent lease, spawn/timeout/crash/ownership gap fail without killing foreign processes. VCS routing, PR commands, executable classification, and documentation-like paths are N/A.

## Rollout and Rollback

Auto-chain stacked-to-main, each target at most 400 authored lines. PR3 can be reverted as one causal-authority boundary; it adds no decisive PASS. PR4 can be reverted without deleting PR3 evidence or PR1/PR2 audit rows. No backfill or destructive migration; malformed historical causal rows project non-decisive.

## Open Questions

None.
