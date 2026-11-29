# Strategy export

Version: v-c518d2eeff6fbf223e4ac9311c32a162

Manifest SHA-256: 6cbfa2760627adfe2860ceaa8d88e2c6ec7e4be3e3d8f8ee71c42f26257ab498

Source SHA-256: 7d9d62a58ec7ac5e3159d6733ee8a8f679f3169807261dcf4c0b6ef9017567ba

Kernel version: 1.15.0

## Supported inputs

```json
[
  {
    "kind": "integer",
    "maximum": 100,
    "minimum": 1,
    "name": "InpGreenPeriod",
    "required": false
  },
  {
    "kind": "integer",
    "maximum": 100,
    "minimum": 1,
    "name": "InpRedPeriod",
    "required": false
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
    "maximum": 100,
    "minimum": 2,
    "name": "InpRsiPeriod",
    "required": false
  },
  {
    "kind": "integer",
    "maximum": 24,
    "minimum": 1,
    "name": "InpSessionEndHour",
    "required": false
  },
  {
    "kind": "integer",
    "maximum": 23,
    "minimum": 0,
    "name": "InpSessionStartHour",
    "required": false
  },
  {
    "kind": "integer",
    "maximum": 1000,
    "minimum": 0,
    "name": "InpSlBufferPoints",
    "required": false
  },
  {
    "kind": "integer",
    "maximum": 100,
    "minimum": 1,
    "name": "InpStochD",
    "required": false
  },
  {
    "kind": "integer",
    "maximum": 100,
    "minimum": 1,
    "name": "InpStochK",
    "required": false
  },
  {
    "kind": "float",
    "maximum": 99.0,
    "minimum": 1.0,
    "name": "InpStochLevel",
    "required": false
  },
  {
    "kind": "integer",
    "maximum": 100,
    "minimum": 1,
    "name": "InpStochSlowing",
    "required": false
  },
  {
    "kind": "integer",
    "maximum": 100,
    "minimum": 1,
    "name": "InpSwingBars",
    "required": false
  },
  {
    "kind": "integer",
    "maximum": 100,
    "minimum": 1,
    "name": "InpTrailBars",
    "required": false
  },
  {
    "kind": "integer",
    "maximum": 100,
    "minimum": 1,
    "name": "InpYellowPeriod",
    "required": false
  }
]
```

Copy MQL5/ into the MT5 terminal data folder, then open and compile the Expert in MetaEditor. A library version is technical qualification, not market or live approval.
