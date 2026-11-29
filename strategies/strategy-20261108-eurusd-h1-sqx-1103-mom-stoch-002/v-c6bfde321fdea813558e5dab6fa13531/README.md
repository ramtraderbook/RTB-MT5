# Strategy export

Version: v-c6bfde321fdea813558e5dab6fa13531

Manifest SHA-256: c863715483ad7f910018f475b8c4d0f03468b742d365cc34875bae528f394267

Source SHA-256: 5306b11d006e0e196f9c48f75b04c92bcb357238e1fc17b169044a9477080117

Kernel version: 1.15.0

## Supported inputs

```json
[
  {
    "kind": "integer",
    "maximum": 100,
    "minimum": 5,
    "name": "InpExitBars",
    "required": false
  },
  {
    "kind": "integer",
    "maximum": 300,
    "minimum": 1,
    "name": "InpFastDPeriod",
    "required": false
  },
  {
    "kind": "integer",
    "maximum": 300,
    "minimum": 2,
    "name": "InpFastKPeriod",
    "required": false
  },
  {
    "kind": "integer",
    "maximum": 24,
    "minimum": 0,
    "name": "InpFridayExitHour",
    "required": false
  },
  {
    "kind": "integer",
    "maximum": 50,
    "minimum": 1,
    "name": "InpMomentumBars",
    "required": false
  },
  {
    "kind": "integer",
    "maximum": 200,
    "minimum": 2,
    "name": "InpMomentumPeriod",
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
    "maximum": 300,
    "minimum": 2,
    "name": "InpSlAtrPeriod",
    "required": false
  },
  {
    "kind": "float",
    "maximum": 6.6,
    "minimum": 1.0,
    "name": "InpSlCoef",
    "required": false
  },
  {
    "kind": "integer",
    "maximum": 300,
    "minimum": 1,
    "name": "InpSlowDPeriod",
    "required": false
  },
  {
    "kind": "integer",
    "maximum": 300,
    "minimum": 2,
    "name": "InpSlowKPeriod",
    "required": false
  },
  {
    "kind": "integer",
    "maximum": 200,
    "minimum": 2,
    "name": "InpStdDevPeriod",
    "required": false
  },
  {
    "kind": "integer",
    "maximum": 50,
    "minimum": 1,
    "name": "InpStochBars",
    "required": false
  },
  {
    "kind": "integer",
    "maximum": 100,
    "minimum": 1,
    "name": "InpStochSlowing",
    "required": false
  }
]
```

Copy MQL5/ into the MT5 terminal data folder, then open and compile the Expert in MetaEditor. A library version is technical qualification, not market or live approval.
