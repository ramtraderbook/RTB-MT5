# Strategy export

Version: v-396c4ba7d50d1a14c5f4d4153da4d942

Manifest SHA-256: e7cd3f983a80ee057ece2b0b05e4d0efc29148e431fde9c5525754bb3f279dc1

Source SHA-256: 3eec122d4fe22187e582cd45313de8574ae05ca5daa609485a03c7fb0174b373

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
    "maximum": 1000,
    "minimum": 0,
    "name": "cooldown_bars",
    "required": false
  },
  {
    "kind": "integer",
    "maximum": 1000,
    "minimum": 2,
    "name": "ema_bias",
    "required": false
  },
  {
    "kind": "integer",
    "maximum": 500,
    "minimum": 2,
    "name": "ema_fast",
    "required": false
  },
  {
    "kind": "integer",
    "maximum": 1000,
    "minimum": 2,
    "name": "ema_slow",
    "required": false
  },
  {
    "kind": "integer",
    "maximum": 50,
    "minimum": 20,
    "name": "max_risk_atr_x10",
    "required": false
  },
  {
    "kind": "integer",
    "maximum": 12,
    "minimum": 4,
    "name": "min_risk_atr_x10",
    "required": false
  },
  {
    "kind": "integer",
    "maximum": 40,
    "minimum": 10,
    "name": "rr_x10",
    "required": false
  },
  {
    "kind": "integer",
    "maximum": 1000,
    "minimum": 0,
    "name": "sl_buffer_atr_x100",
    "required": false
  }
]
```

Copy MQL5/ into the MT5 terminal data folder, then open and compile the Expert in MetaEditor. A library version is technical qualification, not market or live approval.
