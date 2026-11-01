# Strategy export

Version: v-b4fcb5eea9dd8878920ae78114d6d4eb

Manifest SHA-256: 6f8aada4fd5031283891a5d002eca8bc33e4fdd67f71197650d70f31d3370c62

Source SHA-256: 327f8a8b4f06d8773dc6f89ea7da6d1ac9806a53af58487ee5f0d788085aa1de

Kernel version: 1.15.0

## Supported inputs

```json
[
  {
    "kind": "integer",
    "maximum": 200,
    "minimum": 2,
    "name": "InpATRPeriod",
    "required": true
  },
  {
    "kind": "integer",
    "maximum": 200,
    "minimum": 2,
    "name": "InpEMAPeriod",
    "required": true
  },
  {
    "kind": "integer",
    "maximum": 200,
    "minimum": 2,
    "name": "InpMomentumPeriod",
    "required": true
  },
  {
    "kind": "float",
    "maximum": 3.0,
    "minimum": 1.0,
    "name": "InpStopATRMultiple",
    "required": true
  }
]
```

Copy MQL5/ into the MT5 terminal data folder, then open and compile the Expert in MetaEditor. A library version is technical qualification, not market or live approval.
