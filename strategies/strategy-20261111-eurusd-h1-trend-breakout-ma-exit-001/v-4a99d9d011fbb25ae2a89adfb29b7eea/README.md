# Strategy export

Version: v-4a99d9d011fbb25ae2a89adfb29b7eea

Manifest SHA-256: c9dcf517bcb82d1c7b8928730b6f35e19c192786603b6f33f062136b20df7e0e

Source SHA-256: 83042d3cc3e504040db2d086cab65f790bc28882554a458b3b87d3852c458278

Kernel version: 1.15.0

## Supported inputs

```json
[
  {
    "kind": "integer",
    "maximum": 300,
    "minimum": 10,
    "name": "InpEntryLookback",
    "required": false
  },
  {
    "kind": "integer",
    "maximum": 300,
    "minimum": 10,
    "name": "InpExitEmaPeriod",
    "required": false
  },
  {
    "kind": "float",
    "maximum": 50.0,
    "minimum": 0.0,
    "name": "InpRiskPerTrade",
    "required": false
  }
]
```

Copy MQL5/ into the MT5 terminal data folder, then open and compile the Expert in MetaEditor. A library version is technical qualification, not market or live approval.
