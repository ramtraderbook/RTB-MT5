# Delta for Monte-Carlo Robustness

## ADDED Requirements

### Requirement: Original simulation emits visualization evidence

The engine MUST derive bounded percentile and representative realized-balance curves from the same seeded matrix as aggregates, without changing resampling, gates, thresholds, or verdicts.

Visualization runs MUST persist 20–25 representative paths and MUST reject fewer than 20 configured simulations before allocating the simulation matrix. Aggregate-only runs remain compatible with smaller simulation counts.

#### Scenario: Aggregate behavior is preserved

- GIVEN a seeded evaluation with aggregate outputs
- WHEN visualization evidence is enabled
- THEN aggregates and verdict are unchanged and the artifact precedes matrix disposal
