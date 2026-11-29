# Strategy export

Version: v-b8808e2b0a0c8990d330661d4e6c4999

Manifest SHA-256: 7c6827b65d3b9e95619f1c8c757a0ca5290696a6d2f1d5a2d44d54508aa3d2b7

Source SHA-256: 65a88a138c723a8d4f92a65951bc6f58cfafceb3d4fa9e8324d1dc541563b7e2

Kernel version: 1.17.0

## Supported inputs

```json
[
  {
    "kind": "integer",
    "maximum": 500,
    "minimum": 1,
    "name": "atr_period",
    "required": false
  },
  {
    "kind": "float",
    "maximum": 2.0,
    "minimum": 0.0,
    "name": "exit_buffer_atr",
    "required": false
  },
  {
    "kind": "integer",
    "maximum": 500,
    "minimum": 1,
    "name": "junior_fast",
    "required": false
  },
  {
    "kind": "integer",
    "maximum": 500,
    "minimum": 1,
    "name": "junior_signal",
    "required": false
  },
  {
    "kind": "integer",
    "maximum": 500,
    "minimum": 2,
    "name": "junior_slow",
    "required": false
  },
  {
    "kind": "float",
    "maximum": 1.0,
    "minimum": 0.0,
    "name": "near_band_atr",
    "required": false
  },
  {
    "kind": "integer",
    "maximum": 500,
    "minimum": 1,
    "name": "senior_fast",
    "required": false
  },
  {
    "kind": "integer",
    "maximum": 500,
    "minimum": 1,
    "name": "senior_signal",
    "required": false
  },
  {
    "kind": "integer",
    "maximum": 500,
    "minimum": 2,
    "name": "senior_slow",
    "required": false
  },
  {
    "kind": "float",
    "maximum": 10.0,
    "minimum": 0.1,
    "name": "sl_atr",
    "required": false
  },
  {
    "kind": "integer",
    "maximum": 500,
    "minimum": 1,
    "name": "sma_period",
    "required": false
  }
]
```

Copy MQL5/ into the MT5 terminal data folder, then open and compile the Expert in MetaEditor. A library version is technical qualification, not market or live approval.
