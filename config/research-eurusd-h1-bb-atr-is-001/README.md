# EURUSD H1 BB-ATR in-sample preparation — INERT templates only

Declared preparation bundle for the portable EURUSD H1 BB-ATR r2 strategy.
Templates only: no active authorization, config pin, profile, database, run
marker or minted candidate exists. Nothing here is READY for native execution
until independent checks pass and the blocked fields below are filled by the
authorized operator path.

## Quick path

1. Capture the EURUSD profile first via the existing Doctor CLI
   (`--prepare-professional-profile`), using `profile-declaration.template.json`
   and `profile-preparation.template.json` as the declaration shape.
2. Fill real values into copies (never these templates), then run the normal
   shared command:
   `python scripts/run_unattended_mission.py --config <filled runner-prepare.json>`
3. The raw templates fail closed before any stdio/artifact:
   `bundle.execution_profile_id` is a placeholder against `StrictInt`.
   The real `expires_at_utc` is also unset; `wall_clock_seconds` is the valid
   proposed ceiling of 7200 seconds, not an unset field or an active grant.

## Proposed route (inert proposal, not a grant)

| Topic | Declaration |
|---|---|
| Model1 cap | 5 total: 3 authoring (smoke, semantic, mint diagnostic) + 2 drive (smoke, full in-sample) |
| Stop | `stop_after_in_sample: true` — drive pauses at persisted `BACKTESTED`, before any grid/Model4/OOS |
| Budget | 0 Model4 revalidation, 0 final OOS, 0 transient retries, 1 drive admission |
| Window ceiling | 7200 s proposed only; real expiry is an unset placeholder |
| OOS | 2025 holdout reserved and unspent; `oos_spend_confirmed: false` |

## Blocked real fields (must stay unset until authorized capture/decision)

`campaign.execution_profile_id`, `spec.execution_profile_sha256`,
`authorization.expires_at_utc` (real value), profile commission/slippage/
sessions/broker-clock (EURUSD observed facts), current coverage/build pins —
all truthfully UNKNOWN here. Existing EURUSD coverage measured on build 6182
is historical, not current proof.

## Protected sources (read by reference, never copied or edited)

- Portable EA: `config/research-h1-bb-atr-portable-r1/strategy.mq5`,
  sha256 `7d1291084337ce8660b281a01a1dd6c932621aceac767c5706103b60ec8b97f4`.
- Immutable original: sha256 `b4cc81fe8ca832daf50b01222caa00addcd7573607a8f5b52d8540b604f5dae7`.
- Declared unit: `InpPipsPerPriceUnit = 10000.0` (EUR pip 0.0001) forwarded
  from the declaration; the source default `10.0` is never edited.
