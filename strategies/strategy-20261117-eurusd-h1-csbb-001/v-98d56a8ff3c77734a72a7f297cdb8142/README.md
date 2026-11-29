# Strategy export

Version: v-98d56a8ff3c77734a72a7f297cdb8142

Manifest SHA-256: 879b23bc5e88b9702b328b0b23d20964c30548ceeb54d44e9161d7a630c93dcd

Source SHA-256: 0ec231a0210177e8db8a3155cfe7fa61f8b2c8de2fa4b59ba5996e06413435ef

Kernel version: 1.17.0

## Supported inputs

```json
[
  {
    "kind": "float",
    "maximum": 100.0,
    "minimum": 5.0,
    "name": "be_trigger_pips",
    "required": false
  },
  {
    "kind": "float",
    "maximum": 300.0,
    "minimum": 10.0,
    "name": "cci_level",
    "required": false
  },
  {
    "kind": "float",
    "maximum": 100.0,
    "minimum": 5.0,
    "name": "sl_pips",
    "required": false
  },
  {
    "kind": "float",
    "maximum": 50.0,
    "minimum": 0.0,
    "name": "stoch_lower",
    "required": false
  },
  {
    "kind": "float",
    "maximum": 100.0,
    "minimum": 50.0,
    "name": "stoch_upper",
    "required": false
  },
  {
    "kind": "float",
    "maximum": 300.0,
    "minimum": 20.0,
    "name": "tp_pips",
    "required": false
  }
]
```

Copy MQL5/ into the MT5 terminal data folder, then open and compile the Expert in MetaEditor. A library version is technical qualification, not market or live approval.
