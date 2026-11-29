# Strategy export

Version: v-7e801db49c67af09cfb315c3ba59d5ea

Manifest SHA-256: 89c559b3c6d7ae44409ca3f8374b6049c074eeb59f6783cbb5df4197bef7ee7f

Source SHA-256: 768cf20d71b0f42f3c6e91c0ba2dded3b8eeca9a15a017f22f9d039c14551e7b

Kernel version: 1.17.0

## Supported inputs

```json
[
  {
    "kind": "integer",
    "maximum": 40,
    "minimum": 10,
    "name": "adx_min",
    "required": false
  },
  {
    "kind": "integer",
    "maximum": 200,
    "minimum": 2,
    "name": "adx_period",
    "required": false
  },
  {
    "kind": "integer",
    "maximum": 1000,
    "minimum": 2,
    "name": "atr_long_period",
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
    "maximum": 200,
    "minimum": 1,
    "name": "atr_ratio_max_x10",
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
    "minimum": 3,
    "name": "ema_slow",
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
    "maximum": 40,
    "minimum": 10,
    "name": "sl_atr_x10",
    "required": false
  }
]
```

Copy MQL5/ into the MT5 terminal data folder, then open and compile the Expert in MetaEditor. A library version is technical qualification, not market or live approval.
