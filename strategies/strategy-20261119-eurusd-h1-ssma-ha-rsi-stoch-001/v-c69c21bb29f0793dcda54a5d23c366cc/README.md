# Strategy export

Version: v-c69c21bb29f0793dcda54a5d23c366cc

Manifest SHA-256: 4f377a4df8063f0b842ae2a6540e5aa00fcf0e3eb1db7a0a5e318dc82143fd19

Source SHA-256: 1c585a55c7db1d1ba640bb1f0746db3151df97dcc9bdccb2ec72ebf3e6d3bf4d

Kernel version: 1.17.0

## Supported inputs

```json
[
  {
    "kind": "float",
    "maximum": 20.0,
    "minimum": 0.5,
    "name": "rr",
    "required": false
  },
  {
    "kind": "float",
    "maximum": 99.0,
    "minimum": 1.0,
    "name": "rsi_high",
    "required": false
  },
  {
    "kind": "float",
    "maximum": 99.0,
    "minimum": 1.0,
    "name": "rsi_low",
    "required": false
  },
  {
    "kind": "integer",
    "maximum": 200,
    "minimum": 2,
    "name": "rsi_period",
    "required": false
  },
  {
    "kind": "integer",
    "maximum": 50,
    "minimum": 1,
    "name": "signal_window",
    "required": false
  },
  {
    "kind": "integer",
    "maximum": 1000,
    "minimum": 1,
    "name": "ssma_period",
    "required": false
  },
  {
    "kind": "integer",
    "maximum": 200,
    "minimum": 1,
    "name": "stoch_d",
    "required": false
  },
  {
    "kind": "float",
    "maximum": 99.0,
    "minimum": 1.0,
    "name": "stoch_high",
    "required": false
  },
  {
    "kind": "integer",
    "maximum": 200,
    "minimum": 1,
    "name": "stoch_k",
    "required": false
  },
  {
    "kind": "float",
    "maximum": 99.0,
    "minimum": 1.0,
    "name": "stoch_low",
    "required": false
  },
  {
    "kind": "integer",
    "maximum": 200,
    "minimum": 1,
    "name": "stoch_slowing",
    "required": false
  },
  {
    "kind": "integer",
    "maximum": 200,
    "minimum": 2,
    "name": "swing_bars",
    "required": false
  }
]
```

Copy MQL5/ into the MT5 terminal data folder, then open and compile the Expert in MetaEditor. A library version is technical qualification, not market or live approval.
