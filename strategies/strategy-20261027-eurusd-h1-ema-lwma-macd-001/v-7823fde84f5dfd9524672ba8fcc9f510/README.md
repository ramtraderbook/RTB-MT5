# Strategy export

Version: v-7823fde84f5dfd9524672ba8fcc9f510

Manifest SHA-256: d9d52fd47a2bca4eeaff2d3edc6c625d3d05d0dfc156579e40e2ffd0de5040e6

Source SHA-256: 80b34c5f739eabafe570b01a4fde53acdb9f331ad1b80e250f05ab8e20f12678

Kernel version: 1.15.0

## Supported inputs

```json
[
  {
    "kind": "integer",
    "maximum": 28,
    "minimum": 7,
    "name": "InpAtrPeriod",
    "required": true
  },
  {
    "kind": "integer",
    "maximum": 10,
    "minimum": 3,
    "name": "InpEmaPeriod",
    "required": true
  },
  {
    "kind": "integer",
    "maximum": 100,
    "minimum": 50,
    "name": "InpLwmaFast",
    "required": true
  },
  {
    "kind": "integer",
    "maximum": 110,
    "minimum": 60,
    "name": "InpLwmaSlow",
    "required": true
  },
  {
    "kind": "integer",
    "maximum": 20,
    "minimum": 10,
    "name": "InpMacdFast",
    "required": true
  },
  {
    "kind": "integer",
    "maximum": 9,
    "minimum": 1,
    "name": "InpMacdSignal",
    "required": true
  },
  {
    "kind": "integer",
    "maximum": 32,
    "minimum": 20,
    "name": "InpMacdSlow",
    "required": true
  },
  {
    "kind": "float",
    "maximum": 4.0,
    "minimum": 1.0,
    "name": "InpSLAtrMult",
    "required": true
  }
]
```

Copy MQL5/ into the MT5 terminal data folder, then open and compile the Expert in MetaEditor. A library version is technical qualification, not market or live approval.
