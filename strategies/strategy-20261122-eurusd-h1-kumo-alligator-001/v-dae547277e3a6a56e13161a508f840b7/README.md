# Strategy export

Version: v-dae547277e3a6a56e13161a508f840b7

Manifest SHA-256: d9220dae55721b1208cc9528b5dbbe21589a1f96a5f9e7f96599e88e3080505c

Source SHA-256: 92cdbc240b4611e0457414b3b68afacbb1261ebd756f4ae83d801df743300b4b

Kernel version: 1.17.0

## Supported inputs

```json
[
  {
    "kind": "integer",
    "maximum": 500,
    "minimum": 1,
    "name": "be_pips",
    "required": false
  },
  {
    "kind": "integer",
    "maximum": 300,
    "minimum": 1,
    "name": "cci_level",
    "required": false
  },
  {
    "kind": "integer",
    "maximum": 70,
    "minimum": 21,
    "name": "sl_pips",
    "required": false
  },
  {
    "kind": "integer",
    "maximum": 99,
    "minimum": 1,
    "name": "stoch_level",
    "required": false
  },
  {
    "kind": "integer",
    "maximum": 300,
    "minimum": 50,
    "name": "tp_pips",
    "required": false
  },
  {
    "kind": "integer",
    "maximum": 60,
    "minimum": 10,
    "name": "trail_step_pips",
    "required": false
  }
]
```

Copy MQL5/ into the MT5 terminal data folder, then open and compile the Expert in MetaEditor. A library version is technical qualification, not market or live approval.
