# Replay optimization failures offline

Run `python -m pytest backend/tests/test_optimization_offline_replay.py -q`.
The bank exercises the production `_execute_attempt` lifecycle against a disposable
SQLite database with native migrations. No MT5 process or research database is opened.

## Two distinct kinds of evidence

| Evidence | What it proves | What it does not prove |
|---|---|---|
| Original September 5/6/7 journal excerpts | Native transport reconstruction, 355,477,990-tick END summaries, and an actual midnight split whose individual shards fail while the combined frames reconstruct | Independent recapture, cryptographic receipt authentication, or the original job's root failure cause |
| Explicit simulated external boundary | Real reservation, durable claim, receipt validation, signed isolated outcome, commit, reuse, and audited recovery | New MT5 execution, market validity, or a historically authenticated optimization result |

The simulated boundary uses the existing native test receipt and disposable `ab`
evidence authority. It never changes or re-signs a historical artifact. Production
reserve, claim, commit, evidence validator, incident recorder, and recovery functions
are not mocked. The candidate/design are fixture setup, not generation certification.

## Historical provenance

Source: `C:/MT5/Research-01/Tester/Agent-127.0.0.1-3000/logs/`.
The manifest records the source-file SHA-256, exact one-based inclusive line ranges,
attempt/reservation identity, and decompressed excerpt SHA-256 and byte length.
Extraction retained complete selected `RTB_ATTEST` lines, including journal prefixes,
spacing and line endings; UTF-16LE bytes are gzip-compressed with zero mtime.
No raw ticks, source database, account secrets, or evidence signing key are included.
Total compressed journals are under 90 KB; extracted transport frames are under 2.4 MB.

September 6 contains the START for `16f861c5329d`; September 7 contains its extrema
and END. The bank passes each unmodified shard through the native parser, verifies
the specific missing-pair refusal, and then verifies the complete combined pair.
This reproduces the real single-file input shape, not an invented missing-END frame.

## Coverage and boundaries

The matrix covers COMMITTED/reuse, pre-commit exception, partial journal, partial
receipt, absent receipt, malformed claim timestamp, no second spawn under an orphan
claim, live-owner release refusal, audited dead-owner release, and divergence with
and without exposure. Missing receipt revealed a production diagnostic defect:
`None.require_decisive()` raised AttributeError; the narrow fix now names the absent
boundary receipt while preserving DISPATCHED and the claim.

Deadline cases drive the real isolated-probe supervisor with a simulated owned
process and deterministic timer scheduling: 0.999, 1.000, and 1.001 seconds. At the
exact deadline, expiry is deliberately delivered before completion. This proves
that ordering, not every operating-system race ordering. Its summary is recorded
source-side evidence, explicitly not a new independent tick observation.

Full staged funnel selection, MT5 launch/IPC internals, cryptographic authentication
of these September journal excerpts, and expensive downstream research stages remain
outside this bank. Existing receipt-tail tests independently cover authenticated
September 4 receipt replay; those causality receipts are not relabelled optimization.
