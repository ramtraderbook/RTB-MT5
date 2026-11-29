# Strategy export

Version: v-a8c6363a99ee0ad4507d080a6d539045

Manifest SHA-256: 6df4315b046d045b1edfab724fefe821079ffe01ba5a63d1012737c4817c82a6

Source SHA-256: e08e7c8c512e6c7fba49ca7bcb2a702392de9861f8dda131d52d66b1fd93ca78

Kernel version: 1.17.0

## Supported inputs

```json
[
  {
    "kind": "integer",
    "maximum": 500,
    "minimum": 2,
    "name": "atr_period",
    "required": false
  },
  {
    "kind": "integer",
    "maximum": 80,
    "minimum": 10,
    "name": "channel_bars",
    "required": false
  },
  {
    "kind": "integer",
    "maximum": 1000,
    "minimum": 0,
    "name": "cooldown_bars",
    "required": false
  },
  {
    "kind": "integer",
    "maximum": 50,
    "minimum": 0,
    "name": "retest_tol_x10",
    "required": false
  },
  {
    "kind": "integer",
    "maximum": 20,
    "minimum": 2,
    "name": "retest_wait",
    "required": false
  },
  {
    "kind": "integer",
    "maximum": 30,
    "minimum": 5,
    "name": "rr_x10",
    "required": false
  },
  {
    "kind": "integer",
    "maximum": 50,
    "minimum": 0,
    "name": "sl_buffer_x10",
    "required": false
  },
  {
    "kind": "integer",
    "maximum": 200,
    "minimum": 1,
    "name": "vol_ratio_x10",
    "required": false
  }
]
```

Copy MQL5/ into the MT5 terminal data folder, then open and compile the Expert in MetaEditor. A library version is technical qualification, not market or live approval.
