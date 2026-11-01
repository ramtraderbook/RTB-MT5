# Strategy export

Version: v-2a054415b6a5bb78fcebca06588dadde

Manifest SHA-256: 430516a98e74bb326152fc9936bf5c1cc7e77863900f1972370bcee7eb67db14

Source SHA-256: c01b44be1eae68307d067214ecb14c3844b76e7677f6764b3ba80f3e2d9e7b35

Kernel version: 1.15.0

## Supported inputs

```json
[
  {
    "kind": "boolean",
    "maximum": null,
    "minimum": null,
    "name": "InpDiagnosticMode",
    "required": false
  },
  {
    "kind": "float",
    "maximum": 0.0,
    "minimum": 0.0,
    "name": "InpFixedLot",
    "required": false
  },
  {
    "kind": "integer",
    "maximum": 1,
    "minimum": 1,
    "name": "InpMaxPositions",
    "required": false
  },
  {
    "kind": "float",
    "maximum": 50.0,
    "minimum": 0.01,
    "name": "InpRiskPerTrade",
    "required": false
  },
  {
    "kind": "float",
    "maximum": 3.0,
    "minimum": 1.0,
    "name": "InpStopATRMultiple",
    "required": false
  }
]
```

Copy MQL5/ into the MT5 terminal data folder, then open and compile the Expert in MetaEditor. A library version is technical qualification, not market or live approval.
