# Strategy export

Version: v-53ce754901d3fb6ff091a411b7f7e618

Manifest SHA-256: 3b8ea682c6faada641050ee34d719409dca9a5bcb55c76d86fdd44aacf728a1c

Source SHA-256: b5a326caac743dc85d2deb48a7fd5ee810349fa95e759c2beaff01c7d11aba4b

Kernel version: 1.15.0

## Supported inputs

```json
[
  {
    "kind": "integer",
    "maximum": 28,
    "minimum": 7,
    "name": "InpAtrPeriod",
    "required": true
  },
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
    "maximum": 16,
    "minimum": 8,
    "name": "InpMacdFast",
    "required": true
  },
  {
    "kind": "integer",
    "maximum": 15,
    "minimum": 5,
    "name": "InpMacdSignal",
    "required": true
  },
  {
    "kind": "integer",
    "maximum": 32,
    "minimum": 20,
    "name": "InpMacdSlow",
    "required": true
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
    "minimum": 50.0,
    "name": "InpRiskPerTrade",
    "required": false
  },
  {
    "kind": "float",
    "maximum": 60.0,
    "minimum": 40.0,
    "name": "InpRsiMidline",
    "required": true
  },
  {
    "kind": "integer",
    "maximum": 28,
    "minimum": 7,
    "name": "InpRsiPeriod",
    "required": true
  },
  {
    "kind": "float",
    "maximum": 4.0,
    "minimum": 1.0,
    "name": "InpSLAtrMult",
    "required": true
  },
  {
    "kind": "float",
    "maximum": 8.0,
    "minimum": 2.0,
    "name": "InpTPAtrMult",
    "required": true
  },
  {
    "kind": "integer",
    "maximum": 200,
    "minimum": 20,
    "name": "InpTrendPeriod",
    "required": true
  }
]
```

Copy MQL5/ into the MT5 terminal data folder, then open and compile the Expert in MetaEditor. A library version is technical qualification, not market or live approval.
