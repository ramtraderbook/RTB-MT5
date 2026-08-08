# Delta for Deal Analytics
## MODIFIED Requirements
### Requirement: A Windowed Caller May Supply the Level Its Window Opened At
Window context MAY include opening and prior peak. Only drawdown MUST use it; omission MUST preserve behavior.
(Previously: opening-only.)
#### Scenario: Opening decline
- GIVEN loss below opening
- WHEN context is supplied
- THEN drawdown includes it
#### Scenario: Omitted
- GIVEN any series
- WHEN context is omitted
- THEN output is unchanged
#### Scenario: Isolation
- GIVEN context changes
- WHEN compared
- THEN only drawdown differs
#### Scenario: Lower context
- GIVEN context below balances
- WHEN computed
- THEN drawdown is unchanged
