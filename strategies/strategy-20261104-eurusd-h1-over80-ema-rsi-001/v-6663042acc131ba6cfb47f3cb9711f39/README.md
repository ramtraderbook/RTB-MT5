# Strategy export

Version: v-6663042acc131ba6cfb47f3cb9711f39

Manifest SHA-256: 8b8ccdbd25788a924c4069c7b26938d9fe728573b770921ad6cc4b9d8c0b3f19

Source SHA-256: 3378926ae6f8c70b01746ea8487185f97317ebbba621a2ef105cc8ad691078e9

Kernel version: 1.15.0

## Supported inputs

```json
[
  {
    "kind": "integer",
    "maximum": 40,
    "minimum": 3,
    "name": "InpEmaFastPeriod",
    "required": true
  },
  {
    "kind": "integer",
    "maximum": 60,
    "minimum": 5,
    "name": "InpEmaSlowPeriod",
    "required": true
  },
  {
    "kind": "float",
    "maximum": 30.0,
    "minimum": 1.0,
    "name": "InpMinStopPips",
    "required": true
  },
  {
    "kind": "float",
    "maximum": 80.0,
    "minimum": 50.0,
    "name": "InpRsiHigh",
    "required": true
  },
  {
    "kind": "float",
    "maximum": 50.0,
    "minimum": 20.0,
    "name": "InpRsiLow",
    "required": true
  },
  {
    "kind": "integer",
    "maximum": 30,
    "minimum": 3,
    "name": "InpRsiPeriod",
    "required": true
  },
  {
    "kind": "float",
    "maximum": 40.0,
    "minimum": 0.0,
    "name": "InpSlOffsetPips",
    "required": true
  }
]
```

Copy MQL5/ into the MT5 terminal data folder, then open and compile the Expert in MetaEditor. A library version is technical qualification, not market or live approval.
