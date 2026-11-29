# Strategy export

Version: v-b92b86b82191568889134af1895f6ef8

Manifest SHA-256: 7abcdf12ec83c9b5ab261d249f16515d360fbfdf685fb4a962d1612676973036

Source SHA-256: 06871428b67d3637058811ff655af3f920238f5f740114c39cfd3c29f2bd14d4

Kernel version: 1.17.0

## Supported inputs

```json
[
  {
    "kind": "integer",
    "maximum": 21,
    "minimum": 21,
    "name": "ema_fast",
    "required": false
  },
  {
    "kind": "integer",
    "maximum": 110,
    "minimum": 42,
    "name": "ema_slow",
    "required": false
  },
  {
    "kind": "integer",
    "maximum": 67,
    "minimum": 24,
    "name": "sl_pips",
    "required": false
  }
]
```

Copy MQL5/ into the MT5 terminal data folder, then open and compile the Expert in MetaEditor. A library version is technical qualification, not market or live approval.
