# Delta for Deal Analytics

## MODIFIED Requirements

### Requirement: Trade-Level Metrics Require Entry/Exit Pairing With a Defined Fallback

Trade metrics MUST pair only unambiguous deals. Same-side overlaps without `position_id` MUST degrade, never remain `pairing_ok` through FIFO. The existing per-deal fallback and non-trade metrics MUST remain available.
(Previously: Identity-less overlap could silently pair FIFO.)

#### Scenario: Identified sequence pairs successfully

- GIVEN unambiguous position identities
- WHEN metrics are computed
- THEN trades pair and `pairing_ok` is true

#### Scenario: Same-side overlap fails closed

- GIVEN same-side overlap without `position_id`
- WHEN metrics are computed
- THEN pairing degrades and the fallback applies
