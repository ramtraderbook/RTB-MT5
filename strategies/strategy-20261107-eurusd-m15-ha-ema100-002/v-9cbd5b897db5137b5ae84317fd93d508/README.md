# Strategy export

Version: v-9cbd5b897db5137b5ae84317fd93d508

Manifest SHA-256: 91d19754f56010b54137787ce9e3513aba307368c23390613cfd27e1ea561e80

Source SHA-256: b8945b628d53dbdc15519dac691416fb5b809a035bcab045667641dc246ecc39

Kernel version: 1.15.0

## Supported inputs

```json
[
  {
    "kind": "integer",
    "maximum": 150,
    "minimum": 60,
    "name": "InpEmaPeriod",
    "required": false
  },
  {
    "kind": "integer",
    "maximum": 10,
    "minimum": 1,
    "name": "InpPendingBars",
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
    "kind": "float",
    "maximum": 1.5,
    "minimum": 0.6,
    "name": "InpRiskReward",
    "required": false
  }
]
```

Copy MQL5/ into the MT5 terminal data folder, then open and compile the Expert in MetaEditor. A library version is technical qualification, not market or live approval.
