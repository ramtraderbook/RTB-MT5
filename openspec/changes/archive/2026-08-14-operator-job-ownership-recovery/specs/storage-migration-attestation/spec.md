# Delta for Storage Migration Attestation

## ADDED Requirements

### Requirement: Conflict-Tolerant Exclusivity Upgrade

Migration 032 MUST preserve legacy jobs despite v31 overlaps. Afterwards, the database MUST atomically refuse new terminal, campaign, or candidate active conflicts. Inherited overlaps MUST block admission until reconciled.

#### Scenario: Conflicted v31 database upgrades
- GIVEN verified v31 has active overlaps
- WHEN migration 032 runs
- THEN rows and evidence remain unchanged and version 32 commits

#### Scenario: New overlap is attempted
- GIVEN v32 has an active scope
- WHEN another row enters active state for it
- THEN that transaction is refused without alteration

### Requirement: Offline Legacy Recovery Is Evidence-Preserving

Existing root `rtb.api` MUST provide offline recovery. It MAY mark legacy active work `lost` only after exclusive-offline proof and a verified reboot boundary later than the recorded legacy process identities. Its preflight MUST be read-only and precede migration. It MUST preserve and append to evidence, record the reason, never infer success or signal processes, and refuse mutation byte-identically on incomplete proof. Database coordination and command binding MUST use the existing SQLite file identity so aliases cannot create parallel authority.

#### Scenario: Dead legacy ownership is proven
- GIVEN exclusive recovery proves a legacy identity and tree absent
- WHEN recovery runs
- THEN lifecycle becomes `lost`; reason and evidence persist

#### Scenario: Proof is incomplete
- GIVEN a job is queued, live, foreign, ambiguous, or not offline
- WHEN recovery runs
- THEN it names blockers and leaves the database unchanged
