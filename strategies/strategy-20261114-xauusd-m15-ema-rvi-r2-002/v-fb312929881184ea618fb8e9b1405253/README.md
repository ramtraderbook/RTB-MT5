# Strategy export

Version: v-fb312929881184ea618fb8e9b1405253

Manifest SHA-256: 56531ec7e1f231ab53d75b1af96eb54c3dcc1a9438204db8494eee79b5ef6db8

Source SHA-256: ef4538ac24fb482f3d1df792473db1318c49ef7c083f0c11f0b4d23d80d095fe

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
  }
]
```

Copy MQL5/ into the MT5 terminal data folder, then open and compile the Expert in MetaEditor. A library version is technical qualification, not market or live approval.
