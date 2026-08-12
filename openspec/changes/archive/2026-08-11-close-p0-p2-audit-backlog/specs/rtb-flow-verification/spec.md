# Delta for RTB Flow Verification

## ADDED Requirements

### Requirement: Every Declared Exit Claim Must Be Observed Before Mint

Minting MUST block when any declared `expected_exit` is `EXIT_UNOBSERVED`, despite other evidence. Generation MUST classify it repair-required through the shared predicate.

#### Scenario: One unobserved exit blocks mint

- GIVEN one `EXIT_UNOBSERVED` exit claim
- WHEN eligibility is evaluated
- THEN minting refuses and repair remains required

#### Scenario: Designs without exit claims retain existing rules

- GIVEN no declared exit claim
- WHEN eligibility is evaluated
- THEN existing evidence-floor rules apply
