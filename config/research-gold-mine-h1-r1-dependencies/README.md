# Gold Mine revision 1 — dependency-corrected replacement EA source

`strategy.mq5` here is the dependency-corrected replacement artifact for
approved **Gold Mine revision 1** (library name Gold Mine), replacement RUN
`20261021-xauusd-h1-gold-mine-002`. The original run-001 source
(`config/research-gold-mine-h1-r1/strategy.mq5`, SHA-256
`6a08cc10112a51db488d2dfc742678c21041e2074a45ed924c51a1c61371a0fe`, natively
compiled in GM-4) is PRESERVED unchanged; this artifact differs from it ONLY in
seven canonical per-run `RTB_DEPENDENCY` metadata comment lines — no function,
format or behavior change of any kind. `strategy-design.json` is the typed
design declaration whose content is byte-identical (as canonical JSON) to
`strategy_design` in the replacement bundle template, except the new
`strategy_id` and one added declaration-description assumption.

## Why this artifact exists

Mission 001's native run failed professional static checking with
`DEPENDENCY_DECLARATION_MISSING` (line 308: indicator handle creation not
covered by canonical `RTB_DEPENDENCY` declarations). The local GM-2 check used
the `require_dependency_declarations=False` default and missed it. A
metadata-only comment correction changes the raw source SHA pinned in the
content-bound bundle, so the sanctioned route is a fresh replacement RUN with
corrected source and fresh identities — not an edit of the old authority.

## The seven canonical declarations

`// RTB_DEPENDENCY <indicator> PERIOD_H1 <handle> <buffer> <closed-shift> <warmup>`,
column 0, single spaces, one line per actually-observed read (not merely per
handle):

| Indicator id | Handle | Buffer | Shift | Read |
|---|---|---|---|---|
| `bb_middle` | `g_bands_handle` | 0 | 1 | Bollinger middle band, closed bar |
| `bb_upper` | `g_bands_handle` | 1 | 1 | Bollinger upper band, closed bar |
| `bb_lower` | `g_bands_handle` | 2 | 1 | Bollinger lower band, closed bar |
| `stoch_k_closed` | `g_stoch_handle` | 0 | 1 | %K current closed bar |
| `stoch_k_prev` | `g_stoch_handle` | 0 | 2 | %K prior closed bar (rise/fall) |
| `stoch_d_closed` | `g_stoch_handle` | 1 | 1 | %D current closed bar |
| `stoch_d_prev` | `g_stoch_handle` | 1 | 2 | %D prior closed bar (rise/fall) |

Declared warmup is 32 bars for every entry — the conservative maximum over the
declared lookbacks across the sensitivity range (bb_period 21 + 5 + 3 + 3).
It is causal-manifest admission metadata only: the algorithm's mechanical
warmup (`bb_period + stoch_k + stoch_d + stoch_smoothing`, 31 at base) and all
behavior are unchanged.

## Metadata scope — read before reusing

- The explicit `PERIOD_H1` metadata is REQUIRED by the current run: the causal
  manifest rejects `PERIOD_CURRENT`.
- Source execution is still chart-symbol/chart-period based with no asset or
  date filter, so the source remains instrument/date-portable by construction.
- Native evidence, however, is timeframe-specific: running this source on
  another timeframe requires its own artifact version with its own dependency
  metadata and its own native evidence. No universal native-timeframe
  portability is claimed.
- The carried fees/session/clock declarations in the replacement mission are
  existing compatible DECLARATIONS, not fresh measurements; fresh profile
  capture remains mandatory (GM-3).

## Quick path

1. The compact preparer copies this source into the bound generation workspace
   as `<strategy_id>.mq5`, i.e. **`20261021-xauusd-h1-gold-mine-002.mq5`**; the
   raw input filename (`strategy.mq5`) is independent of the native write name.
2. The pinned source SHA-256 is
   `e9a8c53249e89fd847f03ff4ac906f43793a244624f3310678be2f1d5cd24250`,
   recorded in the replacement bundle template, profile-preparation template
   and native-authorization evidence.
3. Native compile, smoke, semantic verification and minting happen in the
   sanctioned workspace through the unattended runner — never from this
   directory. Nothing native has run for this artifact yet.

## Verification boundaries (observed, replacement mission root)

`backend/var/missions/20261021-xauusd-h1-gold-mine-002/preparation-checks/`
records: the observed RED (professional static on the PRESERVED old source
fails with `DEPENDENCY_DECLARATION_MISSING`); the byte-difference proof
(stripping exactly the seven canonical dependency lines from this artifact
reproduces the old raw source byte-for-byte); GREEN professional static
(`require_dependency_declarations=True`) and default static, both zero FAIL;
and the parsed causal manifest with all seven truthful (indicator, H1, buffer,
shift, warmup 32) entries. These are deterministic source checks, NOT native
MQL5 compilation or runtime proof; native verification belongs to the
replacement run itself.
