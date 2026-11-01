# Strategy export

Version: v-27e7338496a6d737c5e4a25041d3845e

Manifest SHA-256: f6271e8fd5a22718e749351c04190933b8c943494984e92a1690476203bad59a

Source SHA-256: f17300a3351faedc1907f827753b3769ef709c596f72a1869e751c8fd8d847cf

Kernel version: 1.8.0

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
    "maximum": 3.5,
    "minimum": 2.5,
    "name": "InpRewardRisk",
    "required": true
  },
  {
    "kind": "float",
    "maximum": 50.0,
    "minimum": 0.0,
    "name": "InpRiskPerTrade",
    "required": false
  },
  {
    "kind": "integer",
    "maximum": 7,
    "minimum": 5,
    "name": "InpStopLookbackBars",
    "required": true
  }
]
```

Copy MQL5/ into the MT5 terminal data folder, then open and compile the Expert in MetaEditor. A library version is technical qualification, not market or live approval.
