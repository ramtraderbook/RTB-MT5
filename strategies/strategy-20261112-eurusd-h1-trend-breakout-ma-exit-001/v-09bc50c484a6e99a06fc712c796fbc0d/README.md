# Strategy export

Version: v-09bc50c484a6e99a06fc712c796fbc0d

Manifest SHA-256: 8006248b6a427084c5c5cb12f82d5106377c3b0ef061aa0f7640411d72b9ccb6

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
