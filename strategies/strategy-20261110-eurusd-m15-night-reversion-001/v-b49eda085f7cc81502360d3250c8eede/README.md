# Strategy export

Version: v-b49eda085f7cc81502360d3250c8eede

Manifest SHA-256: 0c9c042c3edf8298658fb332a7b4e0fec253683848e9d2312b7c218cd652bd8b

Source SHA-256: 68c57e7fba0ef59190f174e29a01663dca06a08db0a9071d3e47cc01c70fc83b

Kernel version: 1.15.0

## Supported inputs

```json
[
  {
    "kind": "integer",
    "maximum": 1,
    "minimum": 0,
    "name": "InpAllowShort",
    "required": false
  },
  {
    "kind": "integer",
    "maximum": 200,
    "minimum": 1,
    "name": "InpAtrPeriod",
    "required": false
  },
  {
    "kind": "integer",
    "maximum": 240,
    "minimum": 15,
    "name": "InpHoldMinutes",
    "required": false
  },
  {
    "kind": "integer",
    "maximum": 1439,
    "minimum": 0,
    "name": "InpOpenMinute",
    "required": false
  },
  {
    "kind": "integer",
    "maximum": 1440,
    "minimum": 1,
    "name": "InpPrevCloseMinute",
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
    "maximum": 24,
    "minimum": -24,
    "name": "InpServerToNyHours",
    "required": false
  },
  {
    "kind": "float",
    "maximum": 20.0,
    "minimum": 0.5,
    "name": "InpStopAtrMult",
    "required": false
  }
]
```

Copy MQL5/ into the MT5 terminal data folder, then open and compile the Expert in MetaEditor. A library version is technical qualification, not market or live approval.
