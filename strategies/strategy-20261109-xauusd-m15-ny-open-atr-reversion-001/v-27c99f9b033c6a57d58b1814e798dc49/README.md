# Strategy export

Version: v-27c99f9b033c6a57d58b1814e798dc49

Manifest SHA-256: 5607cc6b1aa82495cebe980699edf2da588904583b1fefcaa17e74c3d2b721b8

Source SHA-256: 13c27a7a007aed23cb3488a601acc997ba4f8c313c6445b630a86c0bcb3340ba

Kernel version: 1.15.0

## Supported inputs

```json
[
  {
    "kind": "integer",
    "maximum": 14,
    "minimum": 14,
    "name": "InpAtrPeriod",
    "required": false
  },
  {
    "kind": "integer",
    "maximum": 1439,
    "minimum": 1,
    "name": "InpEntryEndMinute",
    "required": false
  },
  {
    "kind": "integer",
    "maximum": 1439,
    "minimum": 1,
    "name": "InpEntryStartMinute",
    "required": false
  },
  {
    "kind": "integer",
    "maximum": 1440,
    "minimum": 1,
    "name": "InpFlatMinute",
    "required": false
  },
  {
    "kind": "float",
    "maximum": 0.13,
    "minimum": 0.13,
    "name": "InpMinRewardAtr",
    "required": false
  },
  {
    "kind": "integer",
    "maximum": 1439,
    "minimum": 0,
    "name": "InpReferenceMinute",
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
    "maximum": 0.33,
    "minimum": 0.33,
    "name": "InpSlAtr",
    "required": false
  },
  {
    "kind": "float",
    "maximum": 0.5,
    "minimum": 0.1,
    "name": "InpStretchAtr",
    "required": false
  },
  {
    "kind": "float",
    "maximum": 0.5,
    "minimum": 0.5,
    "name": "InpTpAtr",
    "required": false
  }
]
```

Copy MQL5/ into the MT5 terminal data folder, then open and compile the Expert in MetaEditor. A library version is technical qualification, not market or live approval.
