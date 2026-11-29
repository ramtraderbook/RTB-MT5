# Strategy export

Version: v-e2c751a2936cd0eae18f0d9d5ad4c91c

Manifest SHA-256: 4c034d22c40b5b6354f822235aa5fe9467c9301feede3d913865a5c461f3aa2b

Source SHA-256: a065bb594e3d7aa51c842f0460a0737c0ed8f6bc1260448ef8dc94f210b6e840

Kernel version: 1.15.0

## Supported inputs

```json
[
  {
    "kind": "integer",
    "maximum": 50,
    "minimum": 2,
    "name": "InpAtrPeriod",
    "required": true
  },
  {
    "kind": "integer",
    "maximum": 300,
    "minimum": 20,
    "name": "InpDonchianLen",
    "required": true
  },
  {
    "kind": "float",
    "maximum": 3.0,
    "minimum": 0.1,
    "name": "InpMinSlAtr",
    "required": true
  },
  {
    "kind": "float",
    "maximum": 5.0,
    "minimum": 0.5,
    "name": "InpRrRatio",
    "required": true
  },
  {
    "kind": "float",
    "maximum": 95.0,
    "minimum": 55.0,
    "name": "InpRsiHigh",
    "required": true
  },
  {
    "kind": "integer",
    "maximum": 50,
    "minimum": 1,
    "name": "InpRsiLookback",
    "required": true
  },
  {
    "kind": "float",
    "maximum": 45.0,
    "minimum": 5.0,
    "name": "InpRsiLow",
    "required": true
  },
  {
    "kind": "integer",
    "maximum": 50,
    "minimum": 2,
    "name": "InpRsiPeriod",
    "required": true
  },
  {
    "kind": "integer",
    "maximum": 50,
    "minimum": 2,
    "name": "InpSwingLookback",
    "required": true
  },
  {
    "kind": "integer",
    "maximum": 100,
    "minimum": 5,
    "name": "InpVolMaPeriod",
    "required": true
  },
  {
    "kind": "integer",
    "maximum": 300,
    "minimum": 5,
    "name": "InpWidthAvgPeriod",
    "required": true
  },
  {
    "kind": "float",
    "maximum": 2.0,
    "minimum": 0.1,
    "name": "InpWidthRatio",
    "required": true
  }
]
```

Copy MQL5/ into the MT5 terminal data folder, then open and compile the Expert in MetaEditor. A library version is technical qualification, not market or live approval.
