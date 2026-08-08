# Delta for Audit Verdict
## MODIFIED Requirements
### Requirement: Windowed Audit Drawdown Is Computed From the Window's Own Opening Level
Audits MUST supply window opening and relevant prior peak; full-history baselines MUST receive neither.
(Previously: opening-only.)
#### Scenario: Mid-position
- GIVEN loss below prior peak
- WHEN audited
- THEN drawdown uses that peak
#### Scenario: Baseline
- GIVEN full history
- WHEN computed
- THEN no context is supplied

### Requirement: The Documented Limitation States Only What Holds
Documentation MUST distinguish preserved from unknowable history.
(Previously: all pre-window peaks were invisible.)
#### Scenario: Accurate limitation
- GIVEN audit documentation
- WHEN context is described
- THEN it matches evidence
