# Strategy export

Version: v-ca70d2768e8bce0b1ac8676b0d15f427

Manifest SHA-256: 2da14868ab2d776d7fd1f448e85a39b8b56ec3c482fe94308e610869c54f3af1

Source SHA-256: 2e69fdc57c33bc3e6a116084764f3dadec577613d86cb28956c0b98b3dd0cfed

Kernel version: 1.17.0

## Supported inputs

```json
[
  {
    "kind": "integer",
    "maximum": 50,
    "minimum": 0,
    "name": "entry_offset_pips",
    "required": false
  },
  {
    "kind": "float",
    "maximum": 5.0,
    "minimum": 0.01,
    "name": "env_deviation",
    "required": false
  },
  {
    "kind": "integer",
    "maximum": 200,
    "minimum": 2,
    "name": "env_period",
    "required": false
  },
  {
    "kind": "integer",
    "maximum": 20,
    "minimum": 1,
    "name": "hist_max_age",
    "required": false
  },
  {
    "kind": "integer",
    "maximum": 100,
    "minimum": 2,
    "name": "macd_fast",
    "required": false
  },
  {
    "kind": "integer",
    "maximum": 50,
    "minimum": 1,
    "name": "macd_signal",
    "required": false
  },
  {
    "kind": "integer",
    "maximum": 200,
    "minimum": 3,
    "name": "macd_slow",
    "required": false
  },
  {
    "kind": "integer",
    "maximum": 200,
    "minimum": 1,
    "name": "min_sl_pips",
    "required": false
  },
  {
    "kind": "integer",
    "maximum": 50,
    "minimum": 1,
    "name": "pending_expiry_bars",
    "required": false
  },
  {
    "kind": "integer",
    "maximum": 50,
    "minimum": 0,
    "name": "sl_offset_pips",
    "required": false
  },
  {
    "kind": "integer",
    "maximum": 50,
    "minimum": 1,
    "name": "swing_lookback",
    "required": false
  },
  {
    "kind": "integer",
    "maximum": 500,
    "minimum": 5,
    "name": "tp_pips",
    "required": false
  },
  {
    "kind": "integer",
    "maximum": 200,
    "minimum": 5,
    "name": "trail_pips",
    "required": false
  },
  {
    "kind": "integer",
    "maximum": 500,
    "minimum": 1,
    "name": "trail_start_pips",
    "required": false
  }
]
```

Copy MQL5/ into the MT5 terminal data folder, then open and compile the Expert in MetaEditor. A library version is technical qualification, not market or live approval.
