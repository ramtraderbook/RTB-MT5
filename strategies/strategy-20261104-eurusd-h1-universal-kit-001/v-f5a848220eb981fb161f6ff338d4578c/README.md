# Strategy export

Version: v-f5a848220eb981fb161f6ff338d4578c

Manifest SHA-256: 63e2256e6ffe8107018ca21135180253b2fd1043163eca11efcb2dfdbdbf5285

Source SHA-256: 5ec4f7f8b197fbdd5d5ed40b00612161166ce890a66c5a8757edc2807c798e8b

Kernel version: 1.15.0

## Supported inputs

```json
[
  {
    "kind": "float",
    "maximum": 50.0,
    "minimum": 15.0,
    "name": "InpAdxMax",
    "required": true
  },
  {
    "kind": "integer",
    "maximum": 30,
    "minimum": 5,
    "name": "InpAdxPeriod",
    "required": true
  },
  {
    "kind": "float",
    "maximum": 3.5,
    "minimum": 1.0,
    "name": "InpBandsDeviation",
    "required": true
  },
  {
    "kind": "integer",
    "maximum": 40,
    "minimum": 10,
    "name": "InpBandsPeriod",
    "required": true
  },
  {
    "kind": "float",
    "maximum": 0.95,
    "minimum": 0.2,
    "name": "InpFlatWidthRatio",
    "required": true
  },
  {
    "kind": "integer",
    "maximum": 21,
    "minimum": 3,
    "name": "InpRsiPeriod",
    "required": true
  },
  {
    "kind": "float",
    "maximum": 45.0,
    "minimum": 10.0,
    "name": "InpRsiZone",
    "required": true
  },
  {
    "kind": "float",
    "maximum": 4.0,
    "minimum": 1.2,
    "name": "InpSpecWidthRatio",
    "required": true
  },
  {
    "kind": "float",
    "maximum": 3.0,
    "minimum": 0.25,
    "name": "InpTrailR",
    "required": true
  }
]
```

Copy MQL5/ into the MT5 terminal data folder, then open and compile the Expert in MetaEditor. A library version is technical qualification, not market or live approval.
