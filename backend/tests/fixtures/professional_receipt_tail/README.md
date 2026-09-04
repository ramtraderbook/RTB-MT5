# Replay four authenticated real receipt tails

These fixtures preserve four actual COMMITTED/PASS attempts and their complete
owned tester journals. They make the final acceptance consumer testable offline;
they do not certify a new MT5 run or an independently recomputed raw-tick digest.

## Provenance and integrity

`manifest.json` maps each full attempt ID to its original evidence directory,
source database hash, journal path, decompressed byte lengths and SHA-256 hashes.
Each `attempt.json.gz` is a lossless extraction of the native attempt record:
canonical receipt, identity and signed outcome strings remain unchanged. Each
`journal.log.gz` decompresses to the complete original journal bytes. The loader
checks all hashes, canonical receipt identity, decisiveness and the original PASS
signature with the existing validator and the known disposable test authority.
No full database, credentials, account identifiers or raw market tick rows are
included. Signed diagnostic clone paths and public broker/server labels remain
unaltered; those paths are evidence, never runtime dependencies.

## What the replay proves

The shared final-tail helper exercises the native scoped streaming-reader API,
exclusive-to-inclusive endpoint adaptation, receipt/journal/frame binding,
count/digest/extrema and segment comparisons. Count/digest expectations come from
the independently captured manifest inside the authenticated receipt. The manifest
also documents field-by-field lineage and its limits.

Extrema, segments, sessions and dependency observations are retained authenticated
journal observations, not a second observation. No missing raw tick history is
invented, no millions of rows are reconstructed, and no archived PASS is presented
as a new independent market comparison. Negative tests mutate copies in memory
without resealing them. Boundary probes only mutate timestamps of native parsed
segment records and compare provider selection on the previous day, exact boundary
and following day; they are not synthetic positive market evidence.

## Run offline

```powershell
uv run python -m pytest backend/tests/test_receipt_tail_replay.py -q
```

The default suite needs no MT5 installation, source database or absolute temporary
path to replay these fixtures. Live acceptance and the full default suite remain
separate verification requirements.
