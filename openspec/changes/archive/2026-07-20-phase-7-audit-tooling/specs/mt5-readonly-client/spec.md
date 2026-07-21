# Delta for mt5-readonly-client

## ADDED Requirements

### Requirement: DealRecord Carries Additive Read-Only Provenance Fields

`DealRecord` MUST additionally expose `entry`, `commission`, `swap`, `fee`,
and `position_id` — fields already present in the raw `history_deals_get()`
payload but previously dropped by `get_deals()`'s mapping. No new MT5 API
call is introduced; existing `DealRecord` fields and callers are unaffected.

#### Scenario: get_deals() returns the widened fields
- GIVEN a connected MT5 terminal with closed-deal history in a date range
- WHEN `get_deals()` is called
- THEN each returned `DealRecord` includes `entry`, `commission`, `swap`, `fee`, and `position_id` alongside its existing fields, sourced from the same `history_deals_get()` call already made

#### Scenario: No new API call is introduced
- GIVEN the widened `get_deals()` implementation
- WHEN inspected
- THEN it still issues exactly one `history_deals_get()` call per invocation, mapping additional fields from the same raw response

#### Scenario: Existing callers are unaffected
- GIVEN a caller that only reads the pre-existing `DealRecord` fields
- WHEN `get_deals()` returns widened records
- THEN the caller's existing field access continues to work unchanged
