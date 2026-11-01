# Strategy export

Version: v-353e84f59881c43536d398d510f6c671

Manifest SHA-256: 16bf8176c41be7cee1b14aabddf182a744ca58be4f3029738fd351f7bcef4515

Source SHA-256: f17300a3351faedc1907f827753b3769ef709c596f72a1869e751c8fd8d847cf

Kernel version: 1.9.0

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
