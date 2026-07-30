# tester-launch-guard (delta)

## ADDED Requirements

### Requirement: The Approved Token Carries the Boundary It Was Approved Against

`ApprovedTarget` MUST expose the `research_prefix` its construction validated against. The stored value MUST be the same one `_validate()` ran with, so it can never disagree with the check that actually happened, and it MUST be immutable after construction like every other field on the token.

This exists so that code writing into a terminal's tree can re-verify that boundary without assuming a default prefix — wrong for any caller approved against another — and without threading the prefix through call chains that have no interest in it.

#### Scenario: the token reports the prefix it was validated against

- GIVEN an `ApprovedTarget` constructed with a given research prefix
- WHEN its `research_prefix` is read
- THEN it is the prefix that construction validated against

#### Scenario: the stored prefix is immutable

- GIVEN a constructed `ApprovedTarget`
- WHEN any attempt is made to reassign or delete its stored prefix
- THEN `AttributeError` is raised, as for every other field

### Requirement: Writes Into a Terminal's Tree Re-Verify the Boundary Against the Realpath

Any code that writes into a terminal's directory tree MUST verify, against the FILESYSTEM-RESOLVED path, that the tree lies under the research prefix its token was approved with — BEFORE its first write.

`approve()` is lexical by design, so a directory junction or symlink can satisfy it while resolving into a demo or live terminal's tree. A refusal at spawn time is NOT sufficient: writes that precede the spawn have already happened.

The refusal MUST precede the first directory creation, so a rejected target leaves nothing behind.

A containment check relative to a root DERIVED from the terminal directory does NOT satisfy this requirement: a junction moves that root along with the terminal directory, and such a check still passes relative to the redirected root.

#### Scenario: a junctioned terminal is refused before any write

- GIVEN a terminal whose path passes the lexical prefix check
- AND whose realpath resolves outside that prefix, via a directory junction
- WHEN a backtest run or an artifact staging is attempted
- THEN it is refused
- AND no file or directory was created inside the tree the junction resolves to

#### Scenario: an in-prefix terminal is unaffected

- GIVEN a terminal whose realpath resolves under the prefix it was approved with
- WHEN a backtest run is attempted
- THEN files are written into its tree and the run proceeds as before
