# Strategy export

Version: v-847216f8ab7cd09a25f8bb2dcc325002

Manifest SHA-256: e55e8b1d1f8b0cc934ae22935d53da7b76060a42dfa6dd430435de99859ecd27

Source SHA-256: 2fc2a6fb53ce8cc317211994ec32989b2bdded28b1281530b623ddaf129ed36e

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
