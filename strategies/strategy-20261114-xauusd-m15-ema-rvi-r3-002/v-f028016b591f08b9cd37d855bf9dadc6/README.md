# Strategy export

Version: v-f028016b591f08b9cd37d855bf9dadc6

Manifest SHA-256: 9739a509c756659f873682e1339d4a96b2b16068ae9db969a9c631fcd1ea02b0

Source SHA-256: 7720671b3b04b0d43dab588d6f9124ce600da6d2ed8667a1e3dcc051ba19236e

Kernel version: 1.17.0

## Supported inputs

```json
[
  {
    "kind": "float",
    "maximum": 10.0,
    "minimum": 0.0,
    "name": "atr_mult",
    "required": false
  },
  {
    "kind": "integer",
    "maximum": 200,
    "minimum": 2,
    "name": "atr_period",
    "required": false
  },
  {
    "kind": "float",
    "maximum": 10.0,
    "minimum": 0.1,
    "name": "be_r",
    "required": false
  },
  {
    "kind": "integer",
    "maximum": 100,
    "minimum": 2,
    "name": "extreme_bars",
    "required": false
  },
  {
    "kind": "integer",
    "maximum": 300,
    "minimum": 2,
    "name": "fast_period",
    "required": false
  },
  {
    "kind": "integer",
    "maximum": 500,
    "minimum": 2,
    "name": "rvi_period",
    "required": false
  },
  {
    "kind": "integer",
    "maximum": 24,
    "minimum": 1,
    "name": "session_end_hour",
    "required": false
  },
  {
    "kind": "integer",
    "maximum": 23,
    "minimum": 0,
    "name": "session_start_hour",
    "required": false
  },
  {
    "kind": "integer",
    "maximum": 50,
    "minimum": 0,
    "name": "sl_buffer_pips",
    "required": false
  },
  {
    "kind": "integer",
    "maximum": 400,
    "minimum": 3,
    "name": "slow_period",
    "required": false
  },
  {
    "kind": "integer",
    "maximum": 500,
    "minimum": 2,
    "name": "vol_period",
    "required": false
  },
  {
    "kind": "float",
    "maximum": 5.0,
    "minimum": 0.0,
    "name": "vol_ratio",
    "required": false
  }
]
```

Copy MQL5/ into the MT5 terminal data folder, then open and compile the Expert in MetaEditor. A library version is technical qualification, not market or live approval.
