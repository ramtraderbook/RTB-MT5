# Strategy export

Version: v-e4887333d87eb9ae48ceee52a32b565c

Manifest SHA-256: 4f5184a9af0ee55290a3260a5d69f48fb4fb75cbf601732380b8d99ad785a9f8

Source SHA-256: 32cb11265353247800984ab3289243274f14f62cab1fed3e554d75559a03ade5

Kernel version: 1.17.0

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
    "minimum": 50.0,
    "name": "InpRiskPerTrade",
    "required": false
  },
  {
    "kind": "integer",
    "maximum": 500,
    "minimum": 5,
    "name": "be_pips",
    "required": false
  },
  {
    "kind": "integer",
    "maximum": 200,
    "minimum": 35,
    "name": "sl_pips",
    "required": false
  },
  {
    "kind": "integer",
    "maximum": 500,
    "minimum": 10,
    "name": "tp_pips",
    "required": false
  }
]
```

Copy MQL5/ into the MT5 terminal data folder, then open and compile the Expert in MetaEditor. A library version is technical qualification, not market or live approval.
