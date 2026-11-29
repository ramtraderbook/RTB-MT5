# Professional Journal Seal Failure: Visible Close, Typed Ran-Process Error, and Revalidation Retry Lineage

| Field | Value |
| --- | --- |
| Status | Draft (rev 4 — review round 4) |
| Date | 2026-09-04 |
| Project | RTB-MT5 |
| Author | (design pass; not an implementation) |
| Audience | Solo operator committing directly to `main`; work is still sliced into independently reviewable units |

## Latest receipt rerun rule

The first END and receipt construction proved journal transport only. A PASS is admitted only after downstream evidence validation; failures persist closed `ProfessionalEvidenceFailureCode` and `ProfessionalEvidenceValidationCheck` diagnostics, with any caught failure recorded as a closed `ProfessionalEvidenceException` value. The live receipt gate preserves raw Agent journals and filtered `RTB_ATTEST_DIAG` in one printed OS-temp evidence root outside pytest cleanup. Rerun once; success means non-null `receipt_json`, otherwise record the exact closed code and stop.

## Overview

Twice in two days, a multi-hour Model4 winner-revalidation completed in the Strategy Tester and then died with `BacktestLaunchError: owned journal did not expose required sealed evidence`. That is not a metrics rejection. The tester printed `Test passed`. The leftover HTML report parses (c003: PF 1.33, 112 trades, net +1193.72) but was never copied into `backend/var/tester_jobs/professional/<attempt_id>/` and **must not** be admitted as professional evidence. Python's `journal_attestation_ready()` is correct: it requires a canonical `RTB_ATTEST|` START/END pair for the attempt, and the END frame is absent. The committed attempt is `INCONCLUSIVE` / `execution_failed` / `receipt_json` null. `reject_committed_revalidation_inconclusive()` then burns the candidate `CANDIDATE_REJECTED` via `winner-revalidation:inconclusive:no-retry-path`. OOS remains unspent. Zero professional receipts have ever been sealed in this project.

This design closes three holes, in this order:

1. **Producer visibility and close.** `RTBAttestationEnd` must emit a named diagnostic naming which precondition failed; its bool must not be discarded; the real END must actually fit in the MT5 journal (chunked extrema — the current single `PrintFormat` of `daily_bid_extrema` cannot). A cheap fixture/self-test path must exist so the next failure is not a 6-hour blind run.
2. **Typed failure after the process ran.** A post-completion journal-seal miss is not a launch error. Map it to a ran-process error so retryability and operator text tell the truth.
3. **Candidate lifetime.** A technical INCONCLUSIVE on winner-revalidation must not permanently burn the only candidate. Separate `shortlist_position` from `retry_ordinal` with an append-only migration. Recovery of already-rejected c002/c003 is a **new candidate**; `CANDIDATE_REJECTED` is write-once.

Attestation is not weakened: leftover HTML is not evidence; `RTB_TICK_SEGMENT|END` is not a substitute for `RTB_ATTEST|END`; `journal_attestation_ready` still requires the sealed pair.

## Background & Motivation

### What the operator observed

| Incident | Job | Wall clock | Terminal outcome |
| --- | --- | --- | --- |
| c002 (2026-09-03) | `d0262ea8716441b08098d745a60f2fc6` | 7.7 h | Same journal-seal miss; Engram #6958 / #6961 |
| c003 (2026-09-03/04) | `400327eebfc24933bbd96fc56a68e3b6` | 6 h 17 m (18:01:10Z → 00:18:50Z), `exit_code=3`, stdout `REJECTED_BY_GATE`, `stopped_at=OPTIMIZED` | Candidate `20260903-gbpjpy-h1-r2-breakout-c003` (id 23), campaign 19 |

c003 measured facts:

- Attempt `2793862f454e19d7c77fb8cd9ccb7674b7ff27f0cb4795b9f11e523f41b2790d` COMMITTED, verdict `INCONCLUSIVE`, outcome `execution_failed` / `BacktestLaunchError`, `receipt_json` null.
- Transition 89: `OPTIMIZED → CANDIDATE_REJECTED` reason `winner-revalidation:inconclusive:no-retry-path:position=1:error=BacktestLaunchError:...owned journal did not expose required sealed evidence`.
- MT5 journal `C:\MT5\Research-01\Tester\Agent-127.0.0.1-3000\logs\20260903.log` (UTF-16): `Test passed in 3:55:47.358`, 355,708,182 ticks, `tester forced to close` / `ShutdownTerminal=1`.
- Leftover report `C:\MT5\Research-01\report_c62d35ca.htm` mtime 00:18:33Z (17 s before job finish). Official `parse_report` + `summarize_backtest_report`: PF 1.33, 112 trades, net +1193.72. **Never copied** into the professional job dir (only `tester.ini` lives there).
- `journal_attestation_ready()` on the real journal: exactly one `RTB_ATTEST|` START for this `attempt_id`; **zero** `RTB_ATTEST|` END frames.
- `RTB_TICK_SEGMENT|` START/SEGMENT/END frames exist, including an END at 17:18:28.788 local. `journal_attestation_ready` ignores those; it requires `_PREFIX = "RTB_ATTEST|"`.

### Current producer

Generated MQL in `backend/src/rtb/tester/attestation.py` `_MQL_SOURCE`:

```c
bool RTBSHA256Final(string &hex)
  {
   if(g_rtb_invalid || g_rtb_sha_total>ULONG_MAX/8) return false;
   const ulong bit_length=g_rtb_sha_total*8;
   RTBPushByte(0x80);
   while(g_rtb_sha_size!=56) RTBPushByte(0);
   for(int shift=56;shift>=0;shift-=8) RTBPushByte((uchar)(bit_length>>shift));
   if(g_rtb_invalid || g_rtb_sha_size!=0) return false;
   hex=""; for(int i=0;i<8;i++) hex+=StringFormat("%08x",g_rtb_sha[i]);
   return StringLen(hex)==64;
  }

bool RTBAttestationEnd()
  {
   string hex="";
   if(g_rtb_invalid || !RTBObservationsReady() || !RTBSegmentFinish() ||
      !RTBSHA256Final(hex)) return false;
   PrintFormat("RTB_ATTEST|{...\"event\":\"END\",\"daily_bid_extrema\":%s,...}",
               ..., RTBDailyExtremaJson(), ...);
   return true;
  }
```

Lifecycle wrapper in `instrument_mql_lifecycle()`:

```c
void OnDeinit(const int reason){
 if(g_rtb_attestation_enabled) RTBAttestationEnd();
 RTBUserOnDeinit(reason);}
```

The bool is discarded in statement position — the same defect class as `TRADE_RESULT_UNCHECKED` (`backend/src/rtb/flow/staticcheck.py`), which does not cover attestation emitters.

### Current Python admission

`journal_attestation_ready()` (`attestation.py` ~1487) decodes UTF-16-or-UTF-8, extracts `RTB_ATTEST|` frames, filters by `(attempt_id, reservation_sha256)`, and requires exactly `("START", "END")`. It is the `journal_ready` predicate `OwnedProcessRunner.run` waits on after `communicate_tree()` + `close()`, for up to `journal_wait_seconds=15.0` (`producers.py` ~632–643). On timeout it raises **plain `ProcessLaunchError`** (`process.py` ~408–442).

`run_backtest()` (`backtest.py` ~1237–1282) maps remaining `ProcessLaunchError` to `BacktestLaunchError`, whose docstring says the process **never started**. `ProcessRanError` (non-zero exit, run timeout) already maps to base `BacktestError`. The journal-seal miss is the missing third ran-anyway case.

### Current candidate lifetime

`run_attested_diagnostic()` (`professional.py` ~278–301) catches any spawn exception, commits `INCONCLUSIVE` + `execution_failed` + `receipt=None`, then re-raises.

`reject_committed_revalidation_inconclusive()` (`pipeline.py` ~102–160) sees a write-once `winner-revalidation` ordinal-1 COMMITTED INCONCLUSIVE with `execution_failed` and no receipt, and transitions to `CANDIDATE_REJECTED` with `no-retry-path`. Docstring: *"Part A deliberately does not classify retryability or create another attempt."*

`_produce_revalidation_or_reject_inconclusive()` (`driver.py` ~2722) calls that rejector before produce (resume of a legacy dead end) and again after any exception. If the rejector fires, the exception is **swallowed** and the step returns `None` / `0`. `_step_optimized` is wrapped in `_run_with_retry`, but the rejector prevents the exception from reaching it. That is why stdout showed `"attempts": 1` even though `RETRYABLE` includes `BacktestError` (and therefore `BacktestLaunchError`). Generic retry cannot help: `(candidate_id, stage, ordinal)` is write-once and `ordinal` **is** the shortlist position (`producers.py` ~967–977, 1040, 1062–1065). Migration 038: `UNIQUE(candidate_id,stage,ordinal)`.

`decisive_revalidation_attempts` is only written after a valid receipt (`producers.py` ~1085–1096; trigger `decisive_revalidation_requires_model4`). Calibration is therefore already receipt-gated. The burn happens one layer above, in the rejector.

### Pain

- Six-to-eight hour Model4 windows are spent, then classified as a launch failure of a process that just ran for hours.
- A technical INCONCLUSIVE is treated as a strategy verdict. c002 and c003 are terminal. Campaign 19 OOS is still unspent.
- The next attempted fix, without named diagnostics, costs another blind 6-hour run.
- Zero sealed professional receipts in history means this is program-level, not GBPJPY- or c003-specific.

## Goals & Non-Goals

### Goals

- Emit a named, attempt-filtered diagnostic **before** any digest-algorithm guesswork, so a later live miss is not mute.
- Actually emit a reconstructible `RTB_ATTEST|END` (or a fail-visible reason) on a real Model4 completion.
- Stop discarding `RTBAttestationEnd`'s bool; extend static checking to attestation emitters.
- Type a post-completion seal miss as a ran-process error, not `ProcessLaunchError` / `BacktestLaunchError`.
- Keep a technical INCONCLUSIVE candidate at `OPTIMIZED` with a bounded append-only retry lineage; the **current** `run_candidate_pipeline` invocation must exit `OutcomeKind.INCONCLUSIVE` / `stopped_at=OPTIMIZED` and must **not** loop into a second 6-hour spawn. Shortlist position 2 runs only after a decisive FAIL at position 1. The next **authorized drive** is what reserves `retry_ordinal=2`.
- Prove the producer close with oversized-N UTF-16 fixtures (N large enough that a v2 END would exceed the vendor print cap), a static pin that MQL never `PrintFormat`s `RTBDailyExtremaJson()`, a synthetic SHA256Final failure, staticcheck, and a **mandatory** ~30-day (28-35 calendar days, weekday endpoints, at least 20 weekdays) gated run producing the first sealed receipt. V3 capture independently proves actual tick coverage; weekdays are not assumed to be trading days.
- Recover c002/c003 by minting a **new** candidate on campaign 19 (OOS still free). Do not rewrite `CANDIDATE_REJECTED`.

### Non-Goals

- Do not accept leftover HTML reports (`report_c62d35ca.htm`) as professional evidence.
- Do not treat `RTB_TICK_SEGMENT|END` as a substitute for `RTB_ATTEST|END`.
- Do not skip or loosen `journal_attestation_ready`.
- Do not bump `journal_wait_seconds` as the fix. Fifteen seconds is enough if END was written; it was not.
- Do not add magic time tolerances to claim-release timestamp comparison.
- Do not invent a fourth `SignalDecision`.
- Do not add trade/order-mutation tools.
- Do not edit existing `_MIGRATION_0NN` text.
- Do not kill MT5 by image name; do not use `GET /operator-jobs/{id}` as the health signal.
- Do not charge technical retries to search-cost / deflated Sharpe (`FamilyMemory.configuration_count`).
- Do not rewrite already-rejected candidates.
- Do not treat PR3 (retry lineage) alone as permission to relaunch a campaign-window drive. The hard gate for any full-window Model4 is PR4’s oversized-N cheap tests.

## Proposed Design

```mermaid
sequenceDiagram
    autonumber
    participant EA as Instrumented EA (Model4)
    participant J as Agent journal (UTF-16, daily rotate)
    participant R as OwnedProcessRunner
    participant B as run_backtest / boundary
    participant P as run_attested_diagnostic
    participant S as _step_optimized / _run_with_retry
    participant Pipe as run_candidate_pipeline

    EA->>J: RTB_ATTEST START (schema_version 2)
    EA->>J: RTB_TICK_SEGMENT START/SEGMENT/END
    EA->>EA: OnDeinit -> bool ok=RTBAttestationEnd()
    alt Guard fails or extrema would exceed print budget
        EA->>J: RTB_ATTEST_DIAG END_FAILED (named reason)
    else Close succeeds
        EA->>J: RTB_ATTEST DAILY_EXTREMA chunks (transport v3)
        EA->>J: RTB_ATTEST compact END (transport v3)
    end
    R->>R: reconstruct_owned_attestation -> logical v2 START+END
    alt reconstruct succeeds
        R->>B: ProcessResult + sealed artifacts
        P->>P: COMMITTED PASS + receipt
        S->>Pipe: RevalidationOutcome PASS/FAIL
    else timeout after process ran
        R-->>B: OwnedJournalSealError (ProcessRanError)
        B-->>P: BacktestJournalSealError (not LaunchError)
        P->>P: COMMITTED INCONCLUSIVE, receipt null
        S-->>Pipe: WinnerRevalidationTechnicalInconclusiveError
        Note over Pipe: NONRETRYABLE_INCONCLUSIVE -> _InconclusiveStop<br/>OutcomeKind.INCONCLUSIVE, state stays OPTIMIZED<br/>does NOT loop; next authorized drive retries
    end
```

### A. Producer: fail-visible close, then a journal-sized END

#### A.1 Fail-visible diagnostics (lands first; required before any live retry)

Add a **separate** prefix `_DIAG_PREFIX = "RTB_ATTEST_DIAG|"` so `extract_attestation_frames()` / `journal_attestation_ready()` continue to see only `RTB_ATTEST|`. Diagnostics never satisfy admission.

`RTBAttestationEnd` must not short-circuit into a mute `return false`. Each conjunct becomes an explicit named reason, then a diagnostic frame, then `false`:

| Reason token | When |
| --- | --- |
| `already_ended` | `g_rtb_end_attempted` already true (second OnDeinit) |
| `invalid` | `g_rtb_invalid` |
| `observations_not_ready` | `!RTBObservationsReady()` |
| `segment_finish` | `!RTBSegmentFinish()` (this still may have printed `RTB_TICK_SEGMENT|END`; DIAG says so) |
| `sha256_final_invalid_or_bitlength` | `RTBSHA256Final` first arm (`g_rtb_invalid \|\| g_rtb_sha_total>ULONG_MAX/8`) |
| `sha256_final_size` | second arm (`g_rtb_sha_size!=0` after padding) |
| `sha256_final_hex_len` | third arm (`StringLen(hex)!=64`) — **#7033 missed this arm** |
| `end_print_failed` | **Before** composing END JSON: `g_rtb_daily_count` would make a v2-style END exceed `_MQL_JOURNAL_PRINT_BUDGET` (4000). Print DIAG only; **never** `PrintFormat` the giant string. After PR4, also if a DAILY_EXTREMA/compact-END frame would exceed the budget. |

DIAG payload (bounded, well under the journal print limit), always filtered by `attempt_id` + `reservation_sha256`:

```json
{
  "schema": "rtb.attest-diag/v1",
  "event": "END_FAILED",
  "reason": "sha256_final_hex_len",
  "attempt_id": "...",
  "reservation_sha256": "...",
  "g_rtb_invalid": false,
  "g_rtb_sha_size": 0,
  "g_rtb_sha_total": 20275366374,
  "g_rtb_count": 355708182,
  "hex_len": 0,
  "daily_count": 1791,
  "print_limit": 4000
}
```

`OnDeinit` must **consume** the bool so `ATTESTATION_RESULT_UNCHECKED` is clean. DIAG is the operator-visible signal; the wrapper is not:

```c
void OnDeinit(const int reason){
 if(g_rtb_attestation_enabled){
  bool ok=RTBAttestationEnd();
  (void)ok;
 }
 RTBUserOnDeinit(reason);}
```

MQL5 has no `(void)`; the pin is `bool ok=RTBAttestationEnd();` as a consumed store. An empty `if(!RTBAttestationEnd()){}` is accepted by the static predicate and is **not** described as operator-visible close.

**PR1 size guard (load-bearing even before chunking):** `RTBAttestationEnd` estimates the v2 END length from `g_rtb_daily_count` *before* calling `RTBDailyExtremaJson()` / `PrintFormat`. If it would exceed `_MQL_JOURNAL_PRINT_BUDGET` (4000), emit DIAG `end_print_failed` with `daily_count` / `print_limit` and `return false`. Do not build or print the giant string. Pin generated source contains this guard in PR1. Without it, PR1 is still mute on a c003-sized window (`Print`/`PrintFormat` return `void`; truncation is silent).

Set `g_rtb_end_attempted=true` on entry to `RTBAttestationEnd` so a second tester `OnDeinit` cannot emit a second `RTB_TICK_SEGMENT|END` (the unfiltered journal for 20260903 showed **two** SEGMENT END frames; daily journals accumulate multiple runs — always filter by `attempt_id`).

Python: when `journal_ready` times out, decode the owned append (UTF-16), collect `RTB_ATTEST_DIAG|` frames for this `attempt_id`, and put `reason=` tokens into the exception message. Do not require DIAG for admission.

**PR4 startup capability canary:** immediately after the owned process resumes, require exactly one identity-matching `RTB_ATTEST_DIAG|CAPABILITY` frame padded to exactly **4000 characters**. This startup-only wait is approximately **60 seconds**; it terminates only the owned process tree on timeout and never seals artifacts. The existing **15-second** `journal_wait_seconds` remains the distinct post-run seal wait.

#### A.2 Root cause closed: oversized END PrintFormat output

The root cause is closed by the existing, attempt-filtered Agent journal; no discriminator run is required:

1. `RTB_TICK_SEGMENT|END` for c003 proves the segment close completed for the exact attempt.
2. Among 1,910 EA lines there is exactly one empty payload: line 15477 at 17:18:28.893, 105 ms after that segment END and immediately before `Test passed`.
3. If `RTBSHA256Final` had returned `false`, `RTBAttestationEnd` would have returned before calling `PrintFormat`, so no EA line would exist. The empty line proves the final `PrintFormat` executed and its complete output was discarded.
4. The line is empty rather than a JSON shell, so `RTBDailyExtremaJson()` did not merely return an empty string.
5. The declared segment count is **1,791 days**. At approximately 136 characters per extrema object, the monolithic END was approximately **245,367 characters**, far above the codebase-owned `_MQL_JOURNAL_PRINT_BUDGET = 4000`. The exact vendor ceiling is irrelevant.
6. Aggregate SHA overflow is not plausible: 355,708,182 ticks × 57 bytes/tick is 20,275,366,374 bytes, far below `ULONG_MAX/8`.

**Conclusion (CLOSED):** oversized `PrintFormat` output caused the outage. Chunked transport in A.3 removes that failure mode. `StringFormat("%08x", …)` stays because it completed on the real run; the OnInit self-test remains the authority for future builds.

#### A.3 END that fits: transport v3, logical attestation schema frozen at 2

Do not try to Print an approximately 245 KB JSON. Do not drop extrema. Split **transport** only. `_ATTESTATION_SCHEMA_VERSION` stays **2**. START continues to print `"schema_version":2`. `verify_attestation_frames` keeps requiring START and END to share that constant (`attestation.py` ~1521–1542). Reconstruction **downgrades** transport frames into the exact current v2 logical END (inline `daily_bid_extrema`, `schema_version=2`) before any of the three two-frame consumers run.

**Transport (new instrumented source only):**

- One `RTB_ATTEST|` frame per UTC day, `event=DAILY_EXTREMA`, `"schema_version":3` (transport tag, stripped on reconstruct), `attempt_id`, `reservation_sha256`, `index` (0-based contiguous), `day` (`YYYY-MM-DD`), and four IEEE-754 binary64 fields as **16 lowercase hex chars of big-endian bits** (`bid_min`, `bid_max`, `ask_min`, `ask_max`). Same bit layout as `RTBPushDouble` / Python `struct.pack(">d", value).hex()`. **Not** `%.17g`. Each frame `StringLen` ≤ 4000.
- One compact `event=END` frame, `"schema_version":3` transport tag: `count`, `digest`, `observations`, `daily_extrema_count` (integer). **No** inline extrema array. **No** `daily_extrema_digest` (JSON/`%.17g` digests are a Python/MQL skew surface; integrity is reconstruction completeness + the existing independent extrema comparison at `IndependentRunObserver.verify` ~759 and `_market_divergence_evidence`).

**Single reconstruction helper — the admission contract:**

```python
def reconstruct_owned_attestation(
    appended: bytes, *, attempt_id: str, reservation_sha256: str,
) -> tuple[str, str]:
    """Return canonical v2 START line and canonical v2 logical END line.

    Fail-closed TickAttestationError unless this attempt has exactly one START
    and either (a) a v2 single-frame END, or (b) a compact v3 END plus exactly
    daily_extrema_count DAILY_EXTREMA frames, indices 0..N-1 contiguous, days
    strictly increasing. Never admits DIAG, RTB_TICK_SEGMENT|END, leftover HTML,
    truncated JSON, or a START + END-shaped stump. Logical END always contains
    inline daily_bid_extrema as JSON numbers (IEEE hex unpacked) and schema_version=2.
    """
```

**Split raw vs logical. `frames()` stays raw.** Live `run_diagnostic_backtest` (`backtest.py` ~656–711) treats `independent_observer.frames()` as **raw journal lines that must occur exactly once** in `extract_attestation_frames(append)`:

```python
exact_frames = independent_observer.frames()
if len(exact_frames) == 2 and all(
    appended_frames.count(frame) == 1 for frame in exact_frames
):
```

and after the run:

```python
if len(observed_frames) != 2 or any(
    frames.count(frame) != 1 for frame in observed_frames
):
    raise BacktestError("observer frames differ from attributed same-spawn append")
frames = observed_frames
```

Those `frames` are canonicalized into `frame_sha256` on the receipt (~724–734). A reconstructed v2 END (inline extrema) is **not** in the journal, so `count(logical_end) == 0`. If `frames()` returned the logical pair, the process wait could succeed via reconstruct and the diagnostic path would still raise — another technical INCONCLUSIVE after hours of Model4. `verify_attestation_frames` is test-only today; **`backtest.py` is the live third consumer**.

Keep `IndependentRunObserver.frames()` as the attempt-filtered **raw** `RTB_ATTEST|` extract (START + DAILY_EXTREMA* + compact END, or v2 START+END). Do not reconstruct there. Reconstruction is only:

| Consumer | Live check today | After PR4 |
| --- | --- | --- |
| `journal_attestation_ready` (`attestation.py` ~1487–1502) | `len(matching)==2` and events `("START","END")` | `try: reconstruct...; return True except TickAttestationError: return False` |
| `IndependentRunObserver.observed_payloads` (`attestation.py` ~631–651) | waits until `len(frames)==2 or >2`, then **raises** unless exactly 2 START/END | wait until **reconstruct succeeds** (not `len(raw)==2`); return the two **logical** payloads. `end["daily_bid_extrema"]` at ~759 keeps working |
| `verify_attestation_frames` (`attestation.py` ~1516–1518) | `len(values)!=2` raises; identity set includes `schema_version=2` | callers pass the two reconstructed v2 lines; identity set unchanged |
| `run_diagnostic_backtest` wait + attribution (`backtest.py` ~656–711) | `frames()` length 2, each raw line `count==1` in the append | **rewrite**: reconstruct succeeds on the owned append **and** raw START appears exactly once in the extract **and** raw compact END (`event=END`) appears exactly once. Never `logical_END in extract_attestation_frames`. DAILY_EXTREMA lines may be many. |

**`frame_sha256` is the SHA-256 of the logical v2 pair** (canonical START line + `\n` + canonical v2 END line, UTF-8). Pinned as **logical**, not journal-faithful raw START+compact END, because the receipt must hash what `verify_attestation_frames` admitted. Chunking layout can change without moving the receipt identity. Pin a test that `frame_sha256` equals `hashlib.sha256` of the reconstructed pair and is **not** a digest of the DAILY_EXTREMA cloud.

**Logical extrema values are JSON numbers, not hex strings.** Transport fields are 16-char IEEE hex. `_market_divergence_evidence` / `DailyBidExtrema(**item)` (`attestation.py` ~1388–1394) require `bid_min`/`bid_max`/`ask_min`/`ask_max` as finite numbers. Reconstruction does `struct.unpack(">d", bytes.fromhex(h))[0]` (MQL inverse: fixed-width hexadecimal of `RTBDoubleBits.bits`) into the v2 object. Pin a fixture: transport hex round-trips to the same binary64 the independent `_DailyBidExtremaAccumulator` stores.

v2 single-frame journals remain readable (old logs, short-interval fixtures). New instrumented source emits only transport v3 + START v2.

A third prefix for extrema was considered (would keep raw START/END count at 2) and rejected: compact END still lacks `daily_bid_extrema`, so `observed_payloads` would still have to merge. One helper is the single **logical** contract; raw `frames()` stays for attribution.

Keep `StringFormat("%08x", …)`. The OnInit self-test decides whether that formatter is usable; do not add a preventative formatter rewrite.

`RTBSHA256Final` stays fail-closed on all three arms; each arm is named in DIAG.

#### A.4 OnInit self-test (milliseconds, not hours)

`RTBSHA256SelfTest()` must **not** mutate the aggregate hasher that Init is about to use. `RTBAttestationInit` currently `RTBSHA256Init()`s, pushes the 12-byte header, then `RTBSegmentInit`. Calling `RTBSHA256Final` on that state poisons `g_rtb_sha*` / `g_rtb_sha_total`; a later “seal” would hash the wrong stream.

Specify:

1. Self-test on a **throwaway** `RTBState` via `RTBSave`/`RTBRestore` (or a dedicated scratch buffer). Do not run it against the live `g_rtb_sha*` that will hash ticks.
2. On success, **re-run** the current Init body from a clean `RTBSHA256Init` + header push + `RTBSegmentInit`. Do not “continue” after Final.
3. On failure: print `RTB_ATTEST_DIAG|{"event":"SELFTEST_FAILED",...}` and `return false` (`INIT_FAILED`) **before** START is printed.

Vectors: SHA-256 of `abc`; padding boundaries 55, 56, 63, 64; hex of `0x80000000` and `0xffffffff` exactly 8 lowercase chars. A hex/padding bug dies in seconds, not after 355 million ticks.

#### A.5 Static check for discarded attestation results

Add sibling `StaticCheckCode.ATTESTATION_RESULT_UNCHECKED` (do not overload `TRADE_RESULT_UNCHECKED`'s message about orders). Same `_call_is_in_statement_position` predicate. Names: `RTBAttestationEnd`, `RTBAttestationInit`, `RTBSegmentFinish`. FAIL severity.

User source cannot spell `RTBAttestation` today (`instrument_mql_lifecycle` refuses it). The production call site is the **wrapper string** in `attestation.py`. Pin both:

- `test_tick_attestation.py`: generated wrappers contain `bool ok=RTBAttestationEnd()` (consumed store, not statement-position and not an empty `if`).
- `test_flow_staticcheck.py`: a fixture that does `RTBAttestationEnd();` fails the new code.
- `test_flow_generation.py` already asserts `"RTBAttestationEnd()"` is present in instrumented source (~2518); tighten that to the consumed-store shape.

### B. Typed failure after the process ran

New types (names are the contract):

```python
class OwnedJournalSealError(ProcessRanError):
    """Tester process spawned, ran, and exited; owned journal did not
    expose the required sealed START/END pair within journal_wait_seconds.
    Carries attempt_id, extracted DIAG reasons, and must never be mapped
    to BacktestLaunchError."""

class BacktestJournalSealError(BacktestError):
    """run_backtest() wrapping of OwnedJournalSealError. The process RAN.
    Not a launch failure. Not a metrics verdict."""
```

`OwnedProcessRunner.run` (`process.py` ~413–442): after `communicate_tree()` + `close()`, if `journal_ready` times out, raise `OwnedJournalSealError`, not `ProcessLaunchError`. Include DIAG tokens. Still do **not** call `seal_artifacts` (the raise is before that call today; keep it that way). Still do **not** copy leftover HTML into the professional job dir as evidence.

`ProcessRanError` **is a subclass of** `ProcessLaunchError` (`errors.py` ~141). `run_backtest` catch order is load-bearing (`backtest.py` ~1236–1282). Today the journal timeout raises **plain** `ProcessLaunchError`, which is why it becomes `BacktestLaunchError`. The three-clause order **must** be:

```python
except OwnedJournalSealError as exc:
    raise BacktestJournalSealError(...) from exc
except ProcessRanError as exc:
    raise BacktestError(...) from exc
except ProcessLaunchError as exc:
    raise BacktestLaunchError(...) from exc
```

If `OwnedJournalSealError` is only listed as a `ProcessRanError` subclass without the narrower `except` first, the operator sees generic `BacktestError`, not `BacktestJournalSealError`. Pin this order by test name (`test_journal_seal_miss_is_BacktestJournalSealError_not_LaunchError_or_base_BacktestError`). Update the `ProcessRanError` docstring: it currently names two ran-anyway leaves (exit code, timeout); journal-seal miss is the third.

Do not put `BacktestJournalSealError` in `NONRETRYABLE_INCONCLUSIVE`. Do not rely on it for candidate lifetime (see C). The type tells the truth; lineage retry plus a pipeline **stop** is what un-burns the candidate.

`RETRYABLE` already includes `BacktestError`, therefore `BacktestJournalSealError`. That remains the cheap-to-be-wrong direction for *generic* steps. Winner-revalidation must not let that exception escape `_step_optimized` after a committed INCONCLUSIVE (C): `_run_with_retry` would spawn the same step again in-process.

### C. Candidate lifetime: shortlist_position ≠ retry_ordinal

```mermaid
stateDiagram-v2
    [*] --> OPTIMIZED: Model1 robustness passed
    OPTIMIZED --> RevalP1: shortlist position 1
    RevalP1 --> OPTIMIZED: technical INCONCLUSIVE, this drive EXITS
    note left of OPTIMIZED: next authorized drive reserves retry_ordinal+1; same while True must not loop
    RevalP1 --> CANDIDATE_REJECTED: retries exhausted (reason retries-exhausted)
    RevalP1 --> RevalP2: decisive FAIL + receipt
    RevalP1 --> OUT_OF_SAMPLE_PASSED: decisive PASS + receipt (after remaining gates)
    RevalP2 --> CANDIDATE_REJECTED: decisive FAIL / NONE_PASS
    RevalP2 --> OUT_OF_SAMPLE_PASSED: decisive PASS
    note right of RevalP2: position 2 never runs after a technical miss at position 1
```

#### C.1 Schema (migration 062; latest is 061)

`professional_stage_attempts` is **shared**. Live `reserve()` inserts only `(attempt_id, candidate_id, stage, ordinal, state, identity_json, dispatched_at_utc)` (`evidence.py` ~342–347). True walk-forward, final OOS, causality, and revalidation all go through that INSERT (`producers.py` ~1134, `professional.py` ~193, `backtest.py` ~802). A revalidation-only unique index or a `> 0` INSERT guard on NULLs would refuse every new professional attempt, or collide the second WFO fold.

Keep `ordinal` as the per-`(candidate_id, stage)` **monotonic attempt sequence** (already `UNIQUE(candidate_id,stage,ordinal)`). Add:

- `shortlist_position INTEGER NOT NULL DEFAULT 0` — for non-revalidation stages this is **the same integer as `ordinal`**
- `retry_ordinal INTEGER NOT NULL DEFAULT 0` — for non-revalidation stages this is **always 1**

Existing rows cannot be UPDATEd under `professional_stage_attempts_commit_once`. Follow migration 061: `DROP TRIGGER` commit_once and `no_reinsert`, `ALTER TABLE ADD COLUMN`, backfill, recreate.

**`reserve()` / `reserve_durable()` contract (every caller):** always write both new columns. Default when the caller omits them: `shortlist_position=ordinal, retry_ordinal=1`. The revalidation producer is the only caller that passes explicit `(shortlist_position, retry_ordinal)` with `ordinal = max(sequence)+1`. Do not let the INSERT guard go live until this default is in `reserve()` itself — WFO/OOS/causality call sites keep their current signatures.

**Unique index is partial:**

```sql
CREATE UNIQUE INDEX professional_stage_attempts_revalidation_retry
  ON professional_stage_attempts(candidate_id, stage, shortlist_position, retry_ordinal)
  WHERE stage = 'winner-revalidation';
```

A full-table unique on `(candidate_id, stage, shortlist_position, retry_ordinal)` would collide two WFO folds if anyone defaulted both rows to `(1, 1)`. The partial index plus `reserve()`’s `shortlist_position=ordinal` default makes a two-fold WFO insert: `(ordinal=1, pos=1, retry=1)` and `(ordinal=2, pos=2, retry=1)`. Pin that in tests.

Do **not** drop `UNIQUE(candidate_id,stage,ordinal)`. Recreate `no_reinsert` with **both** arms: existing `(candidate_id, stage, ordinal)` **and** the revalidation `(shortlist_position, retry_ordinal)` pair when `stage='winner-revalidation'`. `NEW.rowid>0` stays.

INSERT trigger (all stages): `WHEN NEW.shortlist_position IS NULL OR NEW.shortlist_position <= 0 OR NEW.retry_ordinal IS NULL OR NEW.retry_ordinal <= 0`. A SQLite `WHEN NEW.x > 0` clause does **not** fire on NULL (`NEW.x > 0` is NULL; WHEN NULL skips the trigger) — same trap as `baselines` / CLAUDE.md. `NOT NULL DEFAULT 0` plus `<= 0` refuses a raw INSERT that omits the columns (they become 0). `reserve()` still writes the real values so production never stores 0.

`divergence_incidents` `UNIQUE(candidate_id, stage, ordinal)` (`schema.py` ~4204) stays 1:1 with **attempt sequence** `ordinal`. Producers must pass sequence `ordinal` into `_record_market_divergence`, never `shortlist_position` (two retries at position 1 would collide if they both passed `ordinal=1`).

`decisive_revalidation_attempts` remains `UNIQUE(candidate_id, shortlist_position)` and still requires a COMMITTED PASS + Model4 receipt. Technical INCONCLUSIVE writes **no** row. Unchanged.

#### C.2 Producer / driver semantics

Constant, codebase-owned (not a campaign pin — so it can move without a new campaign):

```python
WINNER_REVALIDATION_TECHNICAL_RETRY_LIMIT = 1  # one retry; two attempts per position
```

Rationale: each attempt is 4–8 hours; two technical misses of the same class is enough; the producer fix should make the first post-fix attempt succeed. The limit is the abuse cap, not search-cost charging.

**Pipeline stop type (the missing contract).** Live control flow does the opposite of “stay OPTIMIZED and wait” if the producer returns a sentinel:

- `_produce_revalidation_or_reject_inconclusive` currently returns `None` only after `CANDIDATE_REJECTED`.
- `_step_optimized` does `if revalidation is None: return 0` (`driver.py` ~3091–3092).
- `run_candidate_pipeline` is `while True` and re-dispatches `_step_optimized` whenever state is still `OPTIMIZED` (`driver.py` ~4123–4285).

Returning `None` / `0` without transitioning therefore **re-enters the step in the same owner process**, sees the committed INCONCLUSIVE, reserves `retry_ordinal=2`, and launches another 4–8 h Model4 immediately. With `LIMIT = 1` that is c002-then-c003 inside one job.

`_run_with_retry` is the other landmine: `RETRYABLE` includes `BacktestError` (`models.py` ~525–531); default `RetryPolicy.max_attempts` is 2. Re-raising `BacktestJournalSealError` out of `_step_optimized` would also spawn the retry in-process.

`RevalidationOutcome.verdict` is only `PASS|FAIL` (`fidelity.py` ~87–94); do not extend it to INCONCLUSIVE. Do not reuse `revalidation is None` (that means rejected).

Specify a **new** exception, mapped onto the existing exit that leaves state unchanged:

```python
class WinnerRevalidationTechnicalInconclusiveError(Exception):
    """Committed technical INCONCLUSIVE on winner-revalidation; candidate
    stays OPTIMIZED. Next authorized drive may reserve retry_ordinal+1.
    Must not be RETRYABLE: this invocation already spent its spawn."""
```

Add it to `NONRETRYABLE_INCONCLUSIVE` (`models.py` ~536). `_run_with_retry` already turns that tuple into `_InconclusiveStop` (`driver.py` ~935–939). `run_candidate_pipeline` already maps `_InconclusiveStop` to `OutcomeKind.INCONCLUSIVE` with `stopped_at=last_step` and **no** state transition (`driver.py` ~4359–4367) — same path as true-WFO write-once INCONCLUSIVE (`TrueWalkForwardInconclusiveError`).

Raise it from `_step_optimized` **after** `run_attested_diagnostic` has COMMITTED the INCONCLUSIVE row, when retries are not exhausted. The current invocation then returns `INCONCLUSIVE` / `stopped_at=OPTIMIZED` and does **not** loop. The **next authorized drive** is what reserves `retry_ordinal=2`. Pin: first technical miss does not call `spawn` a second time in the same `run_candidate_pipeline` invocation. Rewrite `test_professional_receipts.py` ~733 and ~766 to assert `OPTIMIZED` + `OutcomeKind.INCONCLUSIVE`, not merely “not REJECTED”.

**Ordinal mapping (every live call site).** After 062, `ordinal` is the attempt sequence. Today `build_revalidation_producer` still passes `position` into all of these; a position-1 retry would leave `SELECT ... ordinal=?` reading the INCONCLUSIVE row (`receipt_json` NULL) and raise “revalidation professional attempt is unavailable”. `run_attested_diagnostic` on a COMMITTED row calls `require_passing_attempt` (`professional.py` ~197–200), so a retry **must not** reuse the old sequence ordinal.

| Use | Field | Live sites that must be rewritten |
| --- | --- | --- |
| Unique attempt row / `require_passing_attempt` | sequence `ordinal` = `MAX(ordinal)+1` on insert | `run_attested_diagnostic(..., ordinal=)` ~1040; `reserve_durable` |
| Reservation nonce and `attempt_id` material | sequence `ordinal` | `_reservation(..., ordinal=)` and nonce `f"{candidate_id}:{stage}:{ordinal}"` ~800, ~970–977 — change nonce to `f"{candidate_id}:{stage}:{shortlist_position}:{retry_ordinal}"` (or sequence ordinal). Each retry is a new reservation. |
| Boundary spawn | sequence `ordinal` | `spawn(..., ordinal=)` ~1018 |
| Divergence incident | sequence `ordinal` | `_record_market_divergence(..., ordinal=)` ~1056; `UNIQUE(candidate_id,stage,ordinal)` |
| Calibration / shortlist / position-2 admission | `shortlist_position` | `calibration.append_attempt(shortlist_position=...)`; position-2 only after decisive FAIL+receipt at position 1 |
| Load the attempt that carries the receipt | latest row at `(stage, shortlist_position)` ordered by `retry_ordinal DESC` / sequence `ordinal DESC` | `SELECT ... WHERE ... AND ordinal=?` with `position` ~1062–1066 **must die** |

Pin a test where position-1 retry-2 PASS is the row that reaches `calibration.append_attempt`.

**Catch site (load-bearing).** `run_attested_diagnostic` (`professional.py` ~278–301) commits `INCONCLUSIVE` / `receipt=None` and **re-raises the original exception** (`BacktestJournalSealError` after PR2). The producer-loop “if latest is INCONCLUSIVE” text never runs unless that re-raise is caught. If `BacktestJournalSealError` leaves `_produce_revalidation_or_*` / `_step_optimized`, `_run_with_retry` retries the **whole** OPTIMIZED step (`RETRYABLE` includes `BacktestError`). The second in-process entry looks like a “new drive,” reserves `retry_ordinal=2`, and spawns immediately — the same 6-hour double burn.

Specify **one** catch, in `build_revalidation_producer` around `run_attested_diagnostic` (not a broad `except Exception` in `_produce_revalidation_or_*`, and not `_step_optimized`’s `CampaignError`-only `try` at `driver.py` ~2859–3132):

```python
# Loop-entry (new drive or resume): inspect rows that already existed
# BEFORE this invocation's spawn.
prior = committed attempts at this shortlist_position
if latest is COMMITTED PASS with receipt: use it
elif latest is COMMITTED FAIL with receipt: position 2 / NONE_PASS
elif latest is COMMITTED INCONCLUSIVE without receipt:
    if len(prior) >= LIMIT+1:
        reject_exhausted_revalidation_retries(...)  # transitions CANDIDATE_REJECTED
        return None  # NOT the Candidate; _step_optimized treats None as return 0
    # else fall through: this drive will reserve retry_ordinal=len(prior)+1

# Spawn path
reserve new sequence ordinal, spawn once
try:
    causal = run_attested_diagnostic(...)  # re-raises original after commit
except WinnerRevalidationTechnicalInconclusiveError:
    raise
except Exception as exc:
    latest = the row this invocation just reserved
    if latest is COMMITTED INCONCLUSIVE without receipt:
        if len(prior) + 1 >= LIMIT + 1:
            reject_exhausted_revalidation_retries(...)
            return None  # do NOT raise the stop; candidate is already rejected
        raise WinnerRevalidationTechnicalInconclusiveError(...) from exc
    raise
```

`reject_exhausted_revalidation_retries` returns a `Candidate`, like today’s `reject_committed_revalidation_inconclusive`. `_step_optimized` (`driver.py` ~3091–3096) only accepts `None` (already rejected → `return 0` → loop reports `REJECTED_BY_GATE`) or `RevalidationOutcome`. Returning the `Candidate` raises `CausalityPreconditionError` (“unsupported evidence”) **after** the row is `CANDIDATE_REJECTED`; that type is neither `RETRYABLE` nor `NONRETRYABLE_INCONCLUSIVE` and escapes the pipeline. **Always `return None` after the rejector.** Raise `WinnerRevalidationTechnicalInconclusiveError` **only** when `len(prior)+1 < LIMIT+1`.

The **“new drive”** branch is **only** the loop-entry check on a row that already existed **before** this invocation’s spawn. The **same-invocation** conversion is **only** the `except` after `run_attested_diagnostic` re-raises. `_produce_revalidation_or_*` must **not** `except Exception` into the old `reject_committed_revalidation_inconclusive`. `_step_optimized` does not catch `BacktestError`; the producer converts it first so `_run_with_retry` sees `NONRETRYABLE_INCONCLUSIVE`.

Pins:
- First miss: inject `BacktestJournalSealError` from spawn → `OutcomeKind.INCONCLUSIVE`, state `OPTIMIZED`, **single** `spawn`, `retry_hint="relaunch-authorized-drive"`.
- Second miss (retries exhausted): `REJECTED_BY_GATE`, reason `retries-exhausted`, **no** `relaunch-authorized-drive`, no second spawn on resume.

Position 2 is admitted only when position 1 has a decisive FAIL **with receipt**. A technical miss at position 1 must not consume the spare parameter set.

Replace `reject_committed_revalidation_inconclusive` with `reject_exhausted_revalidation_retries(...)`. Keep `record_revalidation_rejection` for persisted NONE_PASS. On resume of a **legacy** already-rejected dead end (c002/c003), the rejector may still fire if the candidate is already `CANDIDATE_REJECTED`; it must not fire for `OPTIMIZED` + non-exhausted INCONCLUSIVE.

#### C.3 Search cost

`FamilyMemory.configuration_count` sums **grid configurations**, not professional attempts (`attempt_memory.py`). Do not add `professional_stage_attempts` rows to it. Pin with a test: a technical INCONCLUSIVE retry leaves `configuration_count` unchanged. #6963 requirement 4.

#### C.4 Already-rejected c002 / c003

`CANDIDATE_REJECTED` is write-once. Recovery is `freeze_and_mint` of a **new** `candidate_id` on campaign 19 (OOS unspent, screening `continue` already recorded). Do not propose an UPDATE of transition 89. The new candidate starts at `GENERATED` and must not reuse attempt `2793862f…`. After PRs 1–4, drive the new candidate; the old rows remain forensic evidence of the seal miss.

## API / Interface Changes

No HTTP route changes. No MCP tool contract changes. No React changes.

Python types (new):

- `rtb.tester.errors.OwnedJournalSealError(ProcessRanError)`
- `rtb.tester.errors.BacktestJournalSealError(BacktestError)`
- `rtb.orchestrator.models.WinnerRevalidationTechnicalInconclusiveError` in `NONRETRYABLE_INCONCLUSIVE`
- `rtb.tester.attestation.reconstruct_owned_attestation(...) -> tuple[str, str]` (logical v2 START+END; extrema as JSON numbers)
- `rtb.tester.attestation.extract_attestation_diagnostics(lines) -> tuple[str, ...]`
- `journal_attestation_ready` / `IndependentRunObserver.observed_payloads` / `verify_attestation_frames` consume the helper
- `IndependentRunObserver.frames()` stays **raw** attempt-filtered extract (attribution in `backtest.py`)
- `PipelineOutcome.retry_hint: str | None = None`; third value `relaunch-authorized-drive`
- `ProfessionalAttemptRepository.reserve(..., shortlist_position=..., retry_ordinal=...)` with default `shortlist_position=ordinal, retry_ordinal=1`
- `WINNER_REVALIDATION_TECHNICAL_RETRY_LIMIT`
- `StaticCheckCode.ATTESTATION_RESULT_UNCHECKED`

MQL generated source (`_MQL_SOURCE` + wrappers): DIAG prefix, named reasons, PR1 size guard before any giant `PrintFormat`, retained `%08x` with self-test coverage, per-day extrema frames, compact transport-v3 END, OnInit self-test on throwaway state, exact 4000-character CAPABILITY canary, and `bool ok=RTBAttestationEnd()`.

Reservation nonce formula change is **new attempts only**; existing committed identities stay immutable.

## Data Model Changes

Migration **062** (append-only; do not edit 038 or 061 text):

1. `DROP TRIGGER professional_stage_attempts_commit_once;` and `professional_stage_attempts_no_reinsert`.
2. `ALTER TABLE professional_stage_attempts ADD COLUMN shortlist_position INTEGER NOT NULL DEFAULT 0;` (migration 060 style; do not claim NOT NULL without the column constraint).
3. `ALTER TABLE professional_stage_attempts ADD COLUMN retry_ordinal INTEGER NOT NULL DEFAULT 0;`
4. `UPDATE professional_stage_attempts SET shortlist_position=ordinal, retry_ordinal=1;` — the one sanctioned UPDATE, inside this migration, with triggers down. Correct for existing WFO/OOS/causality rows (`ordinal` was already the sequence). Default 0 must not survive this UPDATE.
5. `CREATE UNIQUE INDEX professional_stage_attempts_revalidation_retry ON professional_stage_attempts(candidate_id, stage, shortlist_position, retry_ordinal) WHERE stage = 'winner-revalidation';`
6. Recreate `commit_once` with `OLD.shortlist_position=NEW.shortlist_position AND OLD.retry_ordinal=NEW.retry_ordinal` on every allowed arm. Recreate `no_reinsert` with the existing `(candidate_id, stage, ordinal)` arm **and** the revalidation pair, plus `NEW.rowid>0`.
7. INSERT guard: `WHEN NEW.shortlist_position IS NULL OR NEW.shortlist_position <= 0 OR NEW.retry_ordinal IS NULL OR NEW.retry_ordinal <= 0`.

Must pass `backend/tests/test_local_migration_gates.py` (clean DB + upgrade from 061) **and** a two-fold WFO `reserve()` still inserts after 062.

`reserve()` / `reserve_durable()` default omitted columns to `shortlist_position=ordinal, retry_ordinal=1`. Revalidation is the only explicit override.

No down-migration. Rollback is restore of an offline backup, as elsewhere.

`identity_json` remains the reservation snapshot; do not smuggle retry into it as the unique key. Columns are the authority.

## Alternatives Considered

### 1. Bump `journal_wait_seconds` (15 → 60 / 300)

Rejected. The tester had already printed `Test passed` and written the HTML 17 s before job finish. Python waited 15 s after `close()` for an END that was never in the logical append. A longer wait would still time out. The operator will not accept a wait-only patch.

### 2. Admit leftover HTML or `RTB_TICK_SEGMENT|END` as professional evidence

Rejected. That collapses Model4 attestation into "the tester said Test passed." c003's leftover report is useful **forensic** context (the strategy was not rejected on merit) and forbidden **admission**. Segment END proves the segment hasher closed, not that the aggregate tick digest and extrema were sealed.

### 3. Keep `ordinal` as position and reuse `reserve_durable` after deleting the rejector

Rejected. Unique `(candidate_id, stage, ordinal)` plus `commit_once` makes a second spawn at position 1 impossible. Removing the rejector without a new unique axis leaves the candidate stuck at `OPTIMIZED` with a committed INCONCLUSIVE and no legal insert. #6962 already recorded this.

### 4. Rebuild `professional_stage_attempts` to drop the old UNIQUE

Rejected as unnecessary. Keeping sequence-`ordinal` unique and adding `(shortlist_position, retry_ordinal)` unique preserves FK children (`decisive_revalidation_attempts`, `divergence_incidents`, claim-release tables) without a table rebuild. Table rebuilds under STRICT + write-once triggers + inbound FKs are the expensive option.

### 5. Classify retryability from `BacktestLaunchError` alone, without new types or lineage

Rejected. #6961: that type is contaminated by the post-run seal timeout. #6963: do not key retryability on the contaminated type. This design introduces a ran-process type **and** a lineage axis. The type tells the truth; the lineage is the retry mechanism.

### 6. Put the retry limit in `execution_fidelity` / campaign robustness config

Rejected for v1. Those pins are write-once (`docs/NON-GOALS.md` entry 6). A too-low pin would require a new campaign to raise. A codebase constant can move with the producer fix. Revisit only if operators need per-campaign caps.

### 7. Third prefix for extrema (`RTB_ATTEST_EXTREMA|`) so raw START/END count stays 2

Rejected. Compact END still lacks `daily_bid_extrema`, so `IndependentRunObserver.observed_payloads` / `end["daily_bid_extrema"]` (~759) still need a merge. A third prefix plus a helper is two contracts; `reconstruct_owned_attestation` is one, and it is required anyway for v2 identity.

### 8. Return `None` / `0` from `_step_optimized` to “stay OPTIMIZED”

Rejected. `run_candidate_pipeline`’s `while True` would immediately spawn `retry_ordinal=2` in the same job. The stop is `WinnerRevalidationTechnicalInconclusiveError` ∈ `NONRETRYABLE_INCONCLUSIVE` → `_InconclusiveStop` → `OutcomeKind.INCONCLUSIVE`.

### 9. Hash `frame_sha256` over raw START+compact END (journal-faithful)

Rejected. The receipt must hash what `verify_attestation_frames` admitted (logical v2 pair). Raw compact END lacks extrema; hashing the DAILY_EXTREMA cloud couples the receipt to chunking layout.

## Security & Privacy Considerations

- DIAG frames and `BacktestJournalSealError` messages must go through the same sanitizer already used for spawn failures (`test_spawn_failure_diagnostic_is_bounded_and_scrubs_private_material`): no absolute paths, no tokens, no `RTB_PROFESSIONAL_EVIDENCE_KEY`. Carry `attempt_id`, `reason` tokens, numeric SHA totals/sizes, day counts.
- `OwnedProcessRunner` already strips `RTB_PROFESSIONAL_EVIDENCE_KEY` from child env (`test_owned_runner_waits_for_required_journal_replacement_before_sealing`). Unchanged.
- Chunked extrema are market extrema, not tick payload. Still attempt-scoped. Do not log reconstructed tick bytes.
- Journal files are UTF-16. Tests must encode fixtures as UTF-16-LE (with and without BOM). Never assume `grep -a` on a `.log` works.
- Filter every journal parse by `attempt_id`. A daily file contains multiple runs.

## Observability

- DIAG frames are the operator-visible reason. Surface them in the `BacktestJournalSealError` message and in the committed `outcome_json.error.message` (sanitized).
- Do not use `GET /operator-jobs/{id}` as liveness. Heartbeat remains `operator_jobs.heartbeat_at_utc`; this design does not change that.
- stdout of a burned-then-fixed drive should show `BacktestJournalSealError` (or a later sealed PASS), never `BacktestLaunchError` for a completed tester.
- Rejection reason after exhausting retries: `retries-exhausted`, never `no-retry-path`.
- Professional job dir still contains `tester.ini` only when seal fails; do not start copying `report.htm` there as a consolation prize.

**`retry_hint` must not tell the operator to mint a new candidate.** `outcome_to_document` (`bootstrap.py` ~1049–1050) sets `retry_hint="retry-will-not-help"` when `INCONCLUSIVE` and `attempts < max_attempts`. D9’s `"retry-may-help"` means **this invocation’s** `_run_with_retry` budget was exhausted (`attempts >= max_attempts`). A first-attempt `NONRETRYABLE_INCONCLUSIVE` therefore prints `retry-will-not-help`. That is correct for `TrueWalkForwardInconclusiveError` (write-once; recovery is a new candidate). It is **wrong** for a technical seal miss whose recovery **is** the next authorized drive on the same `OPTIMIZED` candidate.

Specify a **third** hint, not a reuse of `retry-may-help`:

- Add optional `retry_hint: str | None = None` on `PipelineOutcome` (default `None` keeps existing constructors).
- In `run_candidate_pipeline`’s `except _InconclusiveStop`: if `isinstance(stop.__cause__, WinnerRevalidationTechnicalInconclusiveError)`, set `retry_hint="relaunch-authorized-drive"`. `_run_with_retry` does `raise _InconclusiveStop(...) from exc`, so `__cause__` is an **instance**. Identity `is WinnerRevalidationTechnicalInconclusiveError` is always false and would leave D9’s `retry-will-not-help`. Pin `isinstance`, not `is`. Do **not** set this hint when the candidate was already transitioned to `CANDIDATE_REJECTED` (exhaustion returns `None` / `REJECTED_BY_GATE` and never raises the stop).
- `outcome_to_document`: if `outcome.retry_hint` is set, emit that; else keep D9 (`attempts >= max_attempts`).
- Result document `failure` text must say: retries remaining; next authorized drive reserves `retry_ordinal+1`; do **not** mint a new candidate. Exhausted path stays `retries-exhausted` and may use `retry-will-not-help`.
- Pin `test_orchestrator_bootstrap.py` / launcher tests: technical seal miss → `retry_hint == "relaunch-authorized-drive"`; TWF INCONCLUSIVE still `retry-will-not-help`. Update `rtb.orchestrator.__main__`’s two-value docstring.

Do not leave TWF and seal-miss sharing silent identical operator guidance.

## Rollout Plan

Solo operator, direct to `main`. Order is load-bearing:

1. **Diagnostics + size guard + staticcheck** land first. A later live run is not mute even if END still fails. PR1 must refuse oversized `PrintFormat` **before** composing the payload.
2. **Typed ran-process error.** Operator text and logs stop lying. Candidates still burn until 3.
3. **Migration 062 + retry lineage + pipeline stop.** Technical INCONCLUSIVE stops being terminal **and** the current drive exits. c002/c003 themselves stay rejected; new candidates benefit immediately. **PR3 is not permission to relaunch a campaign-window drive.**
4. **Producer close** (chunked END, retained `%08x` with OnInit self-test on throwaway state, exact 4000-character CAPABILITY canary with a dedicated ~60-second startup wait, reconstruction helper for logical admission, `frames()` raw, `backtest.py` attribution rewrite). Prove with oversized-N fixtures. The **hard gate** for any campaign-window drive is PR4’s cheap tests followed immediately by the mandatory ~30-day first-receipt run (28-35 calendar days, weekday endpoints, at least 20 weekdays); PR3 alone is not permission to relaunch.

No feature flag. Instrumented source is regenerated at the next professional compile; old `.ex5` binaries are not byte-reproducible and are not backfilled.

Rollback: revert the commit; schema 062 is append-only — rollback of a migrated `research.db` is restore from backup, never down-migrate.

## Test and proof plan (so the next miss is not a 6-hour live drive)

**Required order:** cheap gates → standalone real MetaEditor compile → one-run Model4 sealed receipt → any full-window drive. A receipt retry is prohibited until the compile-only gate passes.

### Cheap (always, on the pinned 3.14 venv)

| Case | Where |
| --- | --- |
| UTF-16 fixture journal, START only, `ready() is False` | `test_tick_attestation.py` |
| Leftover HTML present + START-only → `ready() is False`; process path still skips `seal_artifacts` | PR4 / process tests |
| START + `RTB_TICK_SEGMENT\|END` only → `ready() is False` | PR4 |
| DIAG-only → `ready() is False` | PR1 |
| UTF-16 START + DIAG `sha256_final_hex_len`, `ready() is False`, exception message contains the reason | PR1 |
| Truncated v2-style END (cut JSON / oversized stump) → `ready() is False`, not treated as END | PR1 + PR4 |
| UTF-16 START + DAILY_EXTREMA × **N=2048** (array bound) + compact END → reconstruct succeeds; a concatenated v2 END of those extrema would exceed the vendor print cap | PR4 cheap proof of producer close |
| Same fixture through `IndependentRunObserver.observed_payloads` and `verify_attestation_frames` (logical `len==2`, inline `daily_bid_extrema` as JSON numbers, `schema_version=2`) | PR4 |
| `frames()` still returns raw extract; `backtest.py` attribution: reconstruct succeeds, raw START count 1, raw compact END count 1, logical END not in extract | PR4 |
| `frame_sha256` equals hash of reconstructed v2 pair, not of the DAILY_EXTREMA cloud | PR4 |
| Transport hex round-trips to the same binary64 `_DailyBidExtremaAccumulator` stores | PR4 |
| Inject `BacktestJournalSealError` from spawn → `OutcomeKind.INCONCLUSIVE`, `OPTIMIZED`, single `spawn` | PR3 |
| Result document `retry_hint == "relaunch-authorized-drive"`; TWF still `retry-will-not-help` | PR3 |
| Raw INSERT omitting the new columns is refused (`DEFAULT 0` + `<= 0` trigger) | PR3 |
| v2 single-frame journal and v3 chunked journal both pass the same `verify_attestation_frames` | PR4 |
| Filter by `attempt_id` when two attempts share one daily file | PR1 |
| Generated `_MQL_SOURCE` never `PrintFormat`s `RTBDailyExtremaJson()` after PR4; PR1 source contains the size guard that refuses to print when `g_rtb_daily_count` would overflow the budget | PR1 + PR4 static pins |
| Every DAILY_EXTREMA / compact END fixture frame has `len(utf8) <= 4000` | PR4 |
| Python SHA-256 reference matches `hashlib` for lengths 0, 55, 56, 63, 64, 65, 127; generated OnInit self-test pins `%08x` high-bit output | new unit and generated-source tests |
| Synthetic Final failure: replica returns false on `total>ULONG_MAX/8`, on forced `size!=0`, on hex_len≠64 | new unit test |
| Instrumented wrappers use `bool ok=RTBAttestationEnd()` (consumed, not empty `if`) | `test_tick_attestation.py` / `test_flow_generation.py` |
| `ATTESTATION_RESULT_UNCHECKED` FAIL on statement-position call | `test_flow_staticcheck.py` |
| `OwnedProcessRunner` timeout after a completed tree raises `OwnedJournalSealError` not `ProcessLaunchError` | `test_tester_process.py` |
| `run_backtest` catch order: `OwnedJournalSealError` → `BacktestJournalSealError`; `ProcessRanError` → `BacktestError`; remaining `ProcessLaunchError` → `BacktestLaunchError` | `test_tester_backtest.py` |
| First technical miss: candidate stays `OPTIMIZED`, `OutcomeKind.INCONCLUSIVE`, **`spawn` not called a second time** in the same `run_candidate_pipeline` | rewrite `test_driver_first_revalidation_inconclusive_becomes_terminal_after_durable_commit` |
| Second **authorized drive** reserves `retry_ordinal=2`; position-1 retry-2 PASS reaches `calibration.append_attempt` | new test |
| Resume of exhausted retries rejects with `retries-exhausted` without spawn | rewrite `test_driver_resume_makes_committed_revalidation_inconclusive_terminal_without_spawn` |
| Decisive FAIL at position 1 enables position 2; technical INCONCLUSIVE does not | new test |
| Two-fold WFO `reserve()` still inserts after 062 | new schema/WFO test |
| No `decisive_revalidation_attempts` / calibration row without receipt | existing tests keep passing |
| `configuration_count` unchanged across a technical retry | new test |
| Migration 061 → 062 + clean latest schema | `test_local_migration_gates.py` |

### Mandatory standalone real MetaEditor compile (after cheap gates, before any receipt)

Static substring tests were insufficient: they proved that expected vector text appeared somewhere in generated source, but did not prove that the `string vectors[5]` initializer contained five balanced complete MQL literals. Three dangling opening quotes therefore reached MetaEditor and caused compiler error 112. The cheap regression now parses that initializer; this standalone gate then compiles the production-instrumented `technical_control_m15` fixture through the real compile adapter in a disposable isolated terminal clone. It performs no tester run, database work, receipt, campaign, or OOS action. It mutates only `tmp_path` and the disposable clone, and creates no firewall rule.

From the repository root:

```powershell
$env:RTB_PROFESSIONAL_COMPILE_ACCEPTANCE_OPT_IN = "1"
.\.venv\Scripts\python.exe -m pytest -o addopts='' -m real_terminal backend/tests/test_production_path_integration.py::test_instrumented_attestation_source_compiles_in_real_metaeditor
```

The node requires a fresh `.ex5`, MetaEditor's `Result: 0 errors` receipt, and source/output SHA-256 agreement. It must pass before any receipt retry.

### Mandatory first real receipt (only after the standalone compile gate)

After the cheap gates and standalone real MetaEditor compile pass, run one gated ~30-day Model4 receipt: instrumented source must reconstruct and seal. The selected interval must span 28-35 inclusive calendar days, have weekday endpoints, and contain at least 20 weekdays; V3 capture independently proves tick coverage. This certifies the first end-to-end professional receipt, not the offline defect boundary proof, and never admits HTML or segment-END evidence.

### Sealed-receipt acceptance command

This mandatory PASS/receipt acceptance runs exactly one Model4 tester run over an operator-selected completed historical interval of 28-35 inclusive calendar days, with weekday endpoints and at least 20 weekdays. V3 capture must verify actual tick coverage independently; a weekday is not assumed to be a trading day. Authoring smoke/semantic diagnostics are deterministic setup fakes, while real production compilation/instrumentation remains. Exactly one real tester run is Model4 through the owner, journal, reconstruction, sealing, and persistence path; this node starts no Model1, funnel, or OOS tester run.

The internal tester timeout is derived only from the selected inclusive calendar-day window: `180 + 20 * calendar_days` seconds, so an exact 30-day interval receives 780 seconds. The outer 30-second heartbeat wrapper is liveness-only and is not an input to this tester timeout.

The offline UTF-16 `N=2048` fixture remains the true defect-boundary proof: at roughly the measured 1,098-payload ceiling and about 136 characters per day, only about five days fit, while ~30 calendar days/~21 weekdays exceeds 2,900 characters. The live gate proves the first end-to-end receipt, not that size boundary. On failure, raw Agent `logs/*.log` bytes are copied under pytest's `preserved-agent-journals/<clone-name>/` artifact before clone removal; an attempt-filtered `RTB_ATTEST_DIAG.log` is additional convenience evidence, never a replacement for raw journals.

From the repository root:

```powershell
$env:RTB_PROFESSIONAL_RECEIPT_ACCEPTANCE_OPT_IN = "1"
$env:RTB_PROFESSIONAL_RECEIPT_FROM_DATE = "<completed YYYY-MM-DD>"
$env:RTB_PROFESSIONAL_RECEIPT_TO_DATE = "<completed YYYY-MM-DD>"
$env:RTB_PROFESSIONAL_EVIDENCE_KEY = "<hex evidence key>"
.\.venv\Scripts\python.exe -m pytest -o addopts='' -m real_terminal backend/tests/test_production_path_integration.py::test_professional_receipt_acceptance_persists_one_sealed_model4_receipt
```

Prerequisites: PR4 cheap gates are green; `research_01` is installed with the selected historical ticks; and the evidence key is available to the test process. The node is separately opt-in: database, config, workspace, jobs, and reports stay under pytest `tmp_path`, while staging stays inside the disposable isolated terminal clone at `C:/MT5/Research-Phase5-*`. It temporarily creates one exact named offline firewall rule for that clone and verifies cleanup; it must not use `research.db`. Its required outcome is a sealed PASS receipt; staged dispatch and OOS remain out of scope.

A full-window drive of a **new** candidate is operations after PR4’s oversized-N cheap tests are green, not this acceptance node.

## Risks

| Risk | Severity | Mitigation |
| --- | --- | --- |
| Oversized journal output recurrence | High (6 h / miss) | PR4 chunked transport, exact 4000-character capability canary, and mandatory first real receipt after cheap gates |
| Reconstruction that accepts a truncated END or SEGMENT END | Critical (silent false seal) | Helper fail-closed; PR4 pins leftover HTML, SEGMENT END, truncated v2, DIAG-only all `ready() is False` |
| Chunked transport vs logical v2 skew | High | Reconstruct to exact v2 END (inline JSON-number extrema, `schema_version=2`); IEEE hex bits not `%.17g`; no JSON extrema digest; `frames()` stays raw |
| `frames()` reconstructed → `backtest.py` attribution miss | Critical | Keep raw `frames()`; rewrite wait/attribution; `frame_sha256` of logical pair |
| `run_attested_diagnostic` re-raise retried as `BacktestError` | Critical | Catch in producer only; convert to `WinnerRevalidationTechnicalInconclusiveError`; pin single spawn |
| `retry-will-not-help` tells operator to mint c004 | High | Third hint `relaunch-authorized-drive` on this error only |
| 062 unique index / INSERT guard breaks WFO | High | Partial index `WHERE stage='winner-revalidation'`; `reserve()` defaults `shortlist_position=ordinal, retry_ordinal=1`; pin two-fold WFO insert |
| `None`/`0` from `_step_optimized` re-spawns in `while True` | High | `WinnerRevalidationTechnicalInconclusiveError` ∈ `NONRETRYABLE_INCONCLUSIVE` → `_InconclusiveStop`; pin no second `spawn` in the same invocation |
| `SELECT ... ordinal=position` after a retry | High | Mapping table; load latest by `(stage, shortlist_position)`; pin retry-2 PASS reaches calibration |
| Retry limit too low after an environment flap | Medium | Limit is 1 by choice; raising it is a constant, not a campaign pin |
| Retry without producer fix burns another 6 h then stops | Medium | Acceptable vs burning the candidate forever; DIAG makes the second miss informative; PR4 cheap tests are the hard drive gate |
| `UPDATE` in migration 062 against write-once table | High if triggers left up | Triggers down only inside 062; local migration gates |
| Nonce collision if retry keeps position-only hash | High | Include `shortlist_position` and `retry_ordinal` in nonce |
| Self-test poisons aggregate hasher | High | Throwaway `RTBState`; re-init from clean `RTBSHA256Init` on success; no START on failure |
| Staticcheck on user source never sees wrappers | Low | Pin `bool ok=RTBAttestationEnd()` in the wrapper string |

## Key Decisions

1. **Diagnostics before digest-fix; separate `RTB_ATTEST_DIAG|` prefix.** Admission stays reconstructed v2 START/END. A mute 6-hour miss is the original outage. PR1 must emit `end_print_failed` **without** `PrintFormat`ing the giant extrema JSON.
2. **#7033 is necessary but not sufficient.** SEGMENT END implies the first three conjuncts passed *if that END is this attempt_id*. PrintFormat-after-guard and the third Final arm (`hex_len`) remain live. Do not "fix SHA256Final" as the only producer change.
3. **Always chunk extrema as transport v3; freeze logical attestation at schema 2.** Reconstruction builds the exact current END (inline `daily_bid_extrema`, `schema_version=2`). START stays 2. Budget 4,000 chars/frame (codebase-owned; vendor/forum ~16,382 is not an in-repo measurement).
4. **One helper `reconstruct_owned_attestation` for logical admission** (`journal_attestation_ready`, `observed_payloads`, `verify_attestation_frames`). `frames()` stays raw. `backtest.py` attribution is rewritten: reconstruct succeeds + raw START once + raw compact END once; never `logical_END in extract`. `frame_sha256` hashes the **logical** v2 pair. Fail-closed: leftover HTML, SEGMENT END, truncated stumps, DIAG-only never admit. Logical extrema are JSON numbers from IEEE hex.
5. **No `daily_extrema_digest` over JSON/`%.17g`.** Completeness is `daily_extrema_count` + contiguous frames; float bits are IEEE hex matching `RTBPushDouble`. Integrity of extrema vs market is the existing independent comparison.
6. **Keep `StringFormat("%08x")`; the OnInit self-test decides.** No preventative formatter rewrite.
7. **OnInit SHA-256 self-test on throwaway state; re-init from clean `RTBSHA256Init` on success; no START on failure.**
8. **Post-completion seal miss is `OwnedJournalSealError` / `BacktestJournalSealError`, not LaunchError.** Catch order: `OwnedJournalSealError` → `ProcessRanError` → `ProcessLaunchError`. Do not bump the 15 s wait.
9. **Do not copy leftover HTML into professional evidence.** Forensic parsing of `report_c62d35ca.htm` is allowed in an investigation; admission is not.
10. **`ordinal` stays the unique attempt sequence; add `shortlist_position` + `retry_ordinal`.** `reserve()` defaults `shortlist_position=ordinal, retry_ordinal=1`. Unique retry index is **partial** `WHERE stage='winner-revalidation'`.
11. **Technical INCONCLUSIVE keeps `OPTIMIZED` by exiting the drive**, not by `return 0`. Catch `run_attested_diagnostic`’s re-raise **in the producer**, convert to `WinnerRevalidationTechnicalInconclusiveError` ∈ `NONRETRYABLE_INCONCLUSIVE` → `_InconclusiveStop` → `OutcomeKind.INCONCLUSIVE`. “New drive” is only loop-entry on a **pre-existing** row. Limit = 1 retry/position, spent on the **next authorized drive**. Position 2 only after decisive FAIL with receipt. Exhaustion reason is `retries-exhausted`. Result document `retry_hint="relaunch-authorized-drive"` — do not share TWF’s `retry-will-not-help`.
12. **Do not use `_run_with_retry` as the revalidation retry mechanism, and do not let `BacktestJournalSealError` escape the producer after commit.** `_produce_revalidation_or_*` must not `except Exception` into the old rejector. Lineage is a new row on a new drive.
13. **Do not charge technical retries to search cost.**
14. **c002/c003 recovery is a new candidate.** Write-once states are not rewritten.
15. **Proof of producer close is oversized-N (2048) UTF-16 fixtures + static “never PrintFormat RTBDailyExtremaJson” + IEEE-hex reconstruction through all three consumers.** The 28-35 calendar-day live gate (weekday endpoints, at least 20 weekdays, V3 tick coverage) proves the first end-to-end receipt; it does not replace the offline defect-boundary proof.
16. **Work unit order: DIAG+size-guard → typed error → migration/retry+stop → chunked END.** PR4 cheap tests are the hard gate for any campaign-window drive. PR3 alone is not permission to relaunch.

## Open Questions

None that block this design. Operator choices already decided:

- Retry limit 1 vs 2 — decided **1** (two attempts/position) because of 4–8 h cost.
- Keep reading v2 single-frame END after transport v3 ships — **yes** (old journals, tiny fixtures); verify identity stays schema 2.
- Extrema digest — **none**; reconstruction completeness + existing independent comparison.

If a post-PR4 live miss reports `end_print_failed` with `daily_count` far below the print budget, or `sha256_final_size` despite the self-test, stop and re-diagnose; do not raise the print budget or either wait bound.

## References

- Engram #7033 — SHA256Final / OnDeinit discard diagnosis (incomplete as shown in A.2)
- Engram #6961 — post-run journal timeout misclassified as `BacktestLaunchError`
- Engram #6962 / #6963 — technical INCONCLUSIVE needs retry lineage; do not key retryability on contaminated LaunchError
- Engram #6958 — c002 7.7 h technical rejection
- `backend/src/rtb/tester/attestation.py` — `_MQL_SOURCE`, `instrument_mql_lifecycle`, `journal_attestation_ready`
- `backend/src/rtb/tester/process.py` — `OwnedProcessRunner.run` journal wait
- `backend/src/rtb/tester/backtest.py` — `ProcessRanError` vs `ProcessLaunchError` mapping; diagnostic `frames()` attribution ~656–734
- `backend/src/rtb/tester/errors.py` — `ProcessRanError`, `BacktestLaunchError` contracts
- `backend/src/rtb/tester/journal.py` — `RotatingJournal` midnight concat, `replace` mode
- `backend/src/rtb/orchestrator/producers.py` — `journal_wait_seconds=15.0`, ordinal=position, nonce, calibration append
- `backend/src/rtb/orchestrator/professional.py` — commit INCONCLUSIVE on spawn failure
- `backend/src/rtb/orchestrator/driver.py` — `_produce_revalidation_or_reject_inconclusive`, `_run_with_retry` around `_step_optimized`
- `backend/src/rtb/campaign/pipeline.py` — `reject_committed_revalidation_inconclusive`
- `backend/src/rtb/storage/schema.py` — migration 038 unique key; latest 061
- `backend/src/rtb/flow/staticcheck.py` — `TRADE_RESULT_UNCHECKED`
- `backend/tests/test_professional_receipts.py` — pins current terminalization (~733, ~766)
- `docs/NON-GOALS.md`, `docs/ARCHITECTURE.md` safety invariant
- MQL5 Print/PrintFormat length: vendor/forum-reported ~16,382 characters (forum, builds 4585/4731 — not measured on this terminal). Codebase budget is `_MQL_JOURNAL_PRINT_BUDGET = 4000`.
- `IndependentRunObserver.observed_payloads` (`attestation.py` ~631–651, ~759)
- `ProfessionalAttemptRepository.reserve` (`evidence.py` ~324–347)
- `run_candidate_pipeline` `while True` + `_InconclusiveStop` (`driver.py` ~4123–4285, ~4359–4367)
- `RevalidationOutcome` PASS/FAIL only (`fidelity.py` ~87–94)
- `outcome_to_document` `retry_hint` (`bootstrap.py` ~1049–1050); `__main__.py` two-value docstring
- `DailyBidExtrema` JSON numbers (`attestation.py` ~1388–1394)

## PR Plan

Independently reviewable work units. The operator commits each to `main` in order. **Do not start a campaign-window drive until PR4’s oversized-N cheap tests are green.** The 28-35 calendar-day gated run (weekday endpoints, at least 20 weekdays, V3 tick coverage) may follow PR4 as first-receipt evidence only.

### PR1 — Fail-visible attestation diagnostics

- **Title:** `fix(tester): emit named RTB_ATTEST_DIAG when attestation end cannot seal`
- **Files/components:** `backend/src/rtb/tester/attestation.py` (`_MQL_SOURCE`, wrappers, `extract_attestation_diagnostics`, size guard); `backend/src/rtb/flow/staticcheck.py` (`ATTESTATION_RESULT_UNCHECKED`); `backend/tests/test_tick_attestation.py`; `backend/tests/test_flow_staticcheck.py`; `backend/tests/test_flow_generation.py`
- **Depends on:** none
- **Changes:** Named DIAG frames for every `RTBAttestationEnd` conjunct including the third SHA256Final arm; **size guard before composing END** — if `g_rtb_daily_count` would exceed `_MQL_JOURNAL_PRINT_BUDGET`, print DIAG `end_print_failed` and return false, never `PrintFormat` the giant string; `g_rtb_end_attempted`; `bool ok=RTBAttestationEnd()`; sibling staticcheck; UTF-16 fixtures (START-only, START+DIAG, DIAG-only, truncated stump, two `attempt_id`s). **Does not** chunk extrema yet and **does not** change admission. A live miss after this PR prints `reason=end_print_failed` (or a SHA arm) instead of dying mute.

### PR2 — Type post-completion seal miss as a ran-process error

- **Title:** `fix(tester): classify owned journal seal miss as ran-process error`
- **Files/components:** `backend/src/rtb/tester/errors.py` (new types + `ProcessRanError` third-leaf docstring); `backend/src/rtb/tester/process.py`; `backend/src/rtb/tester/backtest.py`; `backend/tests/test_tester_process.py`; `backend/tests/test_tester_backtest.py`
- **Depends on:** PR1 (exception message should forward DIAG reasons)
- **Changes:** `OwnedJournalSealError(ProcessRanError)` from the wait loop after `communicate_tree`+`close`; `BacktestJournalSealError` via **three-clause** except order (`OwnedJournalSealError` → `ProcessRanError` → `ProcessLaunchError`); never `BacktestLaunchError`. Tests pin that order by name. **Does not** stop burning candidates. **Does not** bump `journal_wait_seconds`. **Does not** copy leftover HTML. Still skips `seal_artifacts` on timeout.

### PR3 — Winner-revalidation retry lineage (migration 062)

- **Title:** `feat(campaign): retry technical INCONCLUSIVE revalidation without burning the candidate`
- **Files/components:** `backend/src/rtb/storage/schema.py` (`_MIGRATION_062_*`, `MIGRATIONS`); `backend/src/rtb/storage/evidence.py` (`reserve` defaults); `backend/src/rtb/campaign/pipeline.py`; `backend/src/rtb/orchestrator/models.py` (`WinnerRevalidationTechnicalInconclusiveError` in `NONRETRYABLE_INCONCLUSIVE`; `PipelineOutcome.retry_hint`); `backend/src/rtb/orchestrator/driver.py` (`except _InconclusiveStop` sets `relaunch-authorized-drive`); `backend/src/rtb/orchestrator/bootstrap.py` / `__main__.py` (hint mapping + docstring); `backend/src/rtb/orchestrator/producers.py` (ordinal mapping, nonce, SELECT, spawn, divergence, **catch of `run_attested_diagnostic` re-raise**); `backend/src/rtb/orchestrator/professional.py`; `backend/src/rtb/storage/attempt_memory.py` (pin only); `backend/tests/test_professional_receipts.py`; `backend/tests/test_orchestrator_bootstrap.py`; `backend/tests/test_local_migration_gates.py`; WFO reserve test; `backend/tests/test_storage_attempt_memory.py` if needed
- **Depends on:** PR2 recommended (operator text truthful while testing retries) but not strictly required for schema. Do not wait for PR4. **Not** a campaign-window drive gate.
- **Changes:** `ADD COLUMN ... NOT NULL DEFAULT 0` then backfill `shortlist_position=ordinal, retry_ordinal=1`; INSERT `WHEN ... IS NULL OR <= 0`; **partial** unique index `WHERE stage='winner-revalidation'`; `reserve()` always writes the defaults so WFO/OOS/causality keep inserting; catch `run_attested_diagnostic`’s re-raise in the producer and convert to `WinnerRevalidationTechnicalInconclusiveError` (do **not** `except Exception` in `_produce_revalidation_or_*` into the old rejector); “new drive” is only loop-entry on a pre-existing row; `retry_hint="relaunch-authorized-drive"`; after `reject_exhausted` **return `None`** (never the `Candidate`, never the stop); pin first miss inject `BacktestJournalSealError` → `INCONCLUSIVE` / `OPTIMIZED` / single `spawn` / `relaunch-authorized-drive`; pin second miss → `REJECTED_BY_GATE` / `retries-exhausted` / no `relaunch-authorized-drive`; pin `isinstance(stop.__cause__, ...)`; pin TWF still `retry-will-not-help`; pin two-fold WFO insert; pin raw INSERT omitting columns refused; pin retry-2 PASS reaches calibration; pin unchanged search cost. c002/c003 rows remain rejected.

### PR4 — Actually emit a journal-sized END (producer close)

- **Title:** `fix(tester): seal professional END via chunked extrema and SHA256 self-test`
- **Files/components:** `backend/src/rtb/tester/attestation.py` (`reconstruct_owned_attestation`, transport v3 frames, `%08x` self-test, CAPABILITY canary, `journal_attestation_ready` / `observed_payloads` / verify wired to the helper; `frames()` stays raw); `backend/src/rtb/tester/process.py` and `backend/src/rtb/orchestrator/producers.py` (dedicated ~60-second startup canary wait, distinct from the 15-second post-run seal wait); `backend/src/rtb/tester/backtest.py` (wait/attribution ~656–711 and `frame_sha256` ~724–734); corresponding tests; mandatory first gated short 1-3 completed historical weekday Model4 receipt after cheap gates
- **Depends on:** PR1 (DIAG remains for any residual miss); PR2 (failure type if still unsealed); PR3 required before a **full-window** drive so a residual miss does not burn the new candidate — but **PR4 cheap tests plus the mandatory 28-35 calendar-day first sealed receipt**, not PR3, are the hard gate for that drive
- **Changes:** Transport v3 DAILY_EXTREMA (IEEE hex bits) + compact END with `daily_extrema_count`; reconstruction to logical v2 END (`schema_version=2`, inline **JSON numbers**); `frames()` stays raw; `backtest.py` wait/attribution rewritten (reconstruct + raw START once + raw compact END once; never logical END in extract); `frame_sha256` of the logical v2 pair; hex round-trip pin; no `daily_extrema_digest`; retained `%08x` with throwaway-state self-test; exact 4000-character CAPABILITY canary; static pin `_MQL_SOURCE` never `PrintFormat`s `RTBDailyExtremaJson()`; oversized-N=2048 UTF-16 fixture; leftover HTML / SEGMENT END / truncated v2 / DIAG-only all fail ready(); v2 single-frame still verifies. The mandatory 28-35 calendar-day live run (weekday endpoints, at least 20 weekdays, V3 tick coverage) proves the first end-to-end receipt, **not** the 1,791-day campaign window. A full-window drive of a **new** candidate is operations only after that receipt.
