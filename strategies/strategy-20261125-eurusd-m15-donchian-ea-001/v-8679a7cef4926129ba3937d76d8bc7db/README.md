# Strategy export

Version: v-8679a7cef4926129ba3937d76d8bc7db

Manifest SHA-256: 657bd4e3e4eb13eea8ecd400c6ade6e3b95c56f3ad631825080aa968f51d2068

Source SHA-256: b7c3eabcb7f616262c4490eea1538092aec2eb8a77d0e430c0148e713c5bedba

Kernel version: 1.17.0

## Supported inputs

```json
[
  {
    "kind": "integer",
    "maximum": 100,
    "minimum": 0,
    "name": "adx_min",
    "required": false
  },
  {
    "kind": "integer",
    "maximum": 500,
    "minimum": 2,
    "name": "adx_period",
    "required": false
  },
  {
    "kind": "integer",
    "maximum": 500,
    "minimum": 2,
    "name": "atr_period",
    "required": false
  },
  {
    "kind": "integer",
    "maximum": 40,
    "minimum": 6,
    "name": "atr_stop_x10",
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
    "maximum": 1000,
    "minimum": 2,
    "name": "ema_period",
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
    "maximum": 200,
    "minimum": 1,
    "name": "vol_ratio_x10",
    "required": false
  }
]
```

Copy MQL5/ into the MT5 terminal data folder, then open and compile the Expert in MetaEditor. A library version is technical qualification, not market or live approval.
