# Strategy export

Version: v-b419f156d05c0e41ea6d977063648972

Manifest SHA-256: efc8205c96cfa8051f4798ccde38f96381356049bda91df5933ec8575654656a

Source SHA-256: 03a194cf9c5bdd96904431577cd72e589a500c16908c934ede14fbac21a14859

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
