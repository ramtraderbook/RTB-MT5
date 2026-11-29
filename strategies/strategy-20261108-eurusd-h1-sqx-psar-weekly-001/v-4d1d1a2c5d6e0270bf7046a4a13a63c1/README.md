# Strategy export

Version: v-4d1d1a2c5d6e0270bf7046a4a13a63c1

Manifest SHA-256: 6814962a0bd6a6bc979ed51d6e68a4b8ce60d1debafa499bfeacd8816ada6c3a

Source SHA-256: 856db6f2e3c0a87a0da7facd287e090c0838e10d6118165abb8f5e12f30c9217

Kernel version: 1.15.0

## Supported inputs

```json
[
  {
    "kind": "integer",
    "maximum": 24,
    "minimum": 0,
    "name": "InpFridayExitHour",
    "required": false
  },
  {
    "kind": "integer",
    "maximum": 100,
    "minimum": 5,
    "name": "InpHighestPeriod",
    "required": false
  },
  {
    "kind": "integer",
    "maximum": 100,
    "minimum": 5,
    "name": "InpLowestPeriod",
    "required": false
  },
  {
    "kind": "integer",
    "maximum": 60,
    "minimum": 8,
    "name": "InpMaPeriod",
    "required": false
  },
  {
    "kind": "integer",
    "maximum": 20,
    "minimum": 1,
    "name": "InpPersistBars",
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
    "maximum": 200,
    "minimum": 5,
    "name": "InpSlAtrPeriod",
    "required": false
  },
  {
    "kind": "float",
    "maximum": 4.8,
    "minimum": 1.6,
    "name": "InpSlCoef",
    "required": false
  },
  {
    "kind": "integer",
    "maximum": 200,
    "minimum": 5,
    "name": "InpTpAtrPeriod",
    "required": false
  },
  {
    "kind": "float",
    "maximum": 6.0,
    "minimum": 1.0,
    "name": "InpTpCoef",
    "required": false
  }
]
```

Copy MQL5/ into the MT5 terminal data folder, then open and compile the Expert in MetaEditor. A library version is technical qualification, not market or live approval.
