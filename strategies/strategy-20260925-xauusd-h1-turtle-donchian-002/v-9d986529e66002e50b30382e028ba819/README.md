# Strategy export

Version: v-9d986529e66002e50b30382e028ba819

Manifest SHA-256: 8ec2e2f184acca6b27e0adddca3945972de5d6569e3c79f9cc33a641c957dcaa

Source SHA-256: b67d80bef17b9100de3362a5154866359d08078493d2a8b3f50559ad1062f49d

Kernel version: 1.8.0

## Supported inputs

```json
[
  {
    "kind": "integer",
    "maximum": 20,
    "minimum": 20,
    "name": "InpAtrPeriod",
    "required": false
  },
  {
    "kind": "boolean",
    "maximum": null,
    "minimum": null,
    "name": "InpDiagnosticMode",
    "required": false
  },
  {
    "kind": "integer",
    "maximum": 20,
    "minimum": 20,
    "name": "InpEntryChannelBars",
    "required": false
  },
  {
    "kind": "integer",
    "maximum": 20,
    "minimum": 20,
    "name": "InpExitChannelBars",
    "required": false
  },
  {
    "kind": "float",
    "maximum": 100.0,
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
    "maximum": 200,
    "minimum": 200,
    "name": "InpSmaPeriod",
    "required": false
  },
  {
    "kind": "float",
    "maximum": 2.0,
    "minimum": 2.0,
    "name": "InpStopAtrMultiple",
    "required": false
  }
]
```

Copy MQL5/ into the MT5 terminal data folder, then open and compile the Expert in MetaEditor. A library version is technical qualification, not market or live approval.
