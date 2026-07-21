# live-deal-adaptation Specification

## Purpose

Adapts widened live `DealRecord` reads (`mt5-readonly-client`) into the
`rtb.storage.repositories.Deal` shape consumed by analytics, reconstructing
per-deal running balance deterministically. Fails closed whenever an audit's
live-data preconditions do not hold, rather than emitting a partial or
guessed result.

## Requirements

### Requirement: Adapter Maps Widened DealRecord Sequences To Analytics Deal Shape

The adapter MUST convert an ordered sequence of widened `DealRecord` values
into `Deal`-shaped records (direction, commission, swap, fee, position_id,
balance) consumable by `compute_deal_analytics()`, without issuing any new
MT5 API call.

#### Scenario: Full sequence adapts without loss
- GIVEN a chronological sequence of widened `DealRecord` values for an account history window
- WHEN the adapter runs
- THEN it returns one `Deal`-shaped record per input deal, preserving ticket, symbol, volume, price, profit, commission, swap, fee, and position_id

### Requirement: Deterministic Running-Balance Reconstruction

The adapter MUST reconstruct each deal's post-trade account balance by
accumulating profit, commission, swap, and fee over the FULL account history
in chronological order (including balance-type deals), anchored at a known
starting point. The same input sequence MUST always yield the same
reconstructed balances.

#### Scenario: Balance accumulates deterministically
- GIVEN the full chronological deal history of an account, including any balance-type (deposit/withdrawal) deals
- WHEN reconstruction runs twice over the same input
- THEN both runs produce byte-identical per-deal balances

#### Scenario: Balance-type deals are included in accumulation
- GIVEN a history containing a balance-type deal between two trade deals
- WHEN reconstruction runs
- THEN the balance-type deal's effect is folded into the running balance before the next trade deal's balance is computed

### Requirement: Fail-Closed on Unmet Reconstruction Preconditions

The adapter MUST raise a typed error and produce no adapted output when
reconstruction preconditions are not met: a non-chronological or gapped
window, a window that does not start from a known anchor, or any deal
missing a required field.

#### Scenario: Non-anchored window rejected
- GIVEN a deal window that does not begin at a verifiable anchor point (e.g. account inception or a prior verified balance)
- WHEN the adapter is invoked
- THEN it raises a typed error and returns no adapted deals

#### Scenario: Malformed deal rejected
- GIVEN a `DealRecord` missing a field the adapter requires
- WHEN the adapter processes that sequence
- THEN it raises a typed error before returning any partial result

### Requirement: No New MT5 API Surface

The adapter MUST consume only already-widened `DealRecord` values already
fetched via `mt5client.history.get_deals()`; it MUST NOT call any MT5 API
itself.

#### Scenario: No live API access from the adapter
- GIVEN the adapter module
- WHEN inspected for MT5 API calls
- THEN it contains none — only the `mt5client` read layer touches the API
