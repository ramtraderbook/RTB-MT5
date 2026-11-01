# Strategy export

Version: v-f51749e20f9da32842e08ba52e8fc91c

Manifest SHA-256: 0d6c63eff101a95fd09f33590d8577a567d5a5801d53c0d59bdc31a50cdc3152

Source SHA-256: f17300a3351faedc1907f827753b3769ef709c596f72a1869e751c8fd8d847cf

Kernel version: 1.10.0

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
