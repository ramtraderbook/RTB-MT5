# Strategy export

Version: v-f692ab66e6060d5ceb0f3c20554f81e8

Manifest SHA-256: 2af1f3c6c75171076a8cdcba91aa6af8ce99ec147f1db615765821588da8789b

Source SHA-256: bcb5e4debd67f1b4340698135354fa043a7253502646a1bbfebeddec8b0d227d

Kernel version: 1.15.0

## Supported inputs

```json
[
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
    "maximum": 1.0,
    "minimum": 0.05,
    "name": "InpFlatMaxDriftRatio",
    "required": true
  },
  {
    "kind": "integer",
    "maximum": 9,
    "minimum": 1,
    "name": "InpStochD",
    "required": true
  },
  {
    "kind": "integer",
    "maximum": 21,
    "minimum": 3,
    "name": "InpStochK",
    "required": true
  },
  {
    "kind": "integer",
    "maximum": 9,
    "minimum": 1,
    "name": "InpStochSlowing",
    "required": true
  },
  {
    "kind": "float",
    "maximum": 35.0,
    "minimum": 5.0,
    "name": "InpZoneLevel",
    "required": true
  }
]
```

Copy MQL5/ into the MT5 terminal data folder, then open and compile the Expert in MetaEditor. A library version is technical qualification, not market or live approval.
