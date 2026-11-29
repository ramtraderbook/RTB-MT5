# Strategy export

Version: v-c75a4471838d7bf17dd3559d6d290104

Manifest SHA-256: 14c62210d65f52966e4e34a32321ef9d3ebcccb6c32848c6982d9bfa450de4bc

Source SHA-256: 2186374ca5af2ba3e67d0ec58cdb31dafff9f813af279d005d0d0263975fcbdd

Kernel version: 1.15.0

## Supported inputs

```json
[
  {
    "kind": "float",
    "maximum": 10.0,
    "minimum": 0.01,
    "name": "InpBoxLevel",
    "required": false
  },
  {
    "kind": "integer",
    "maximum": 20,
    "minimum": 0,
    "name": "InpConfluenceBars",
    "required": false
  },
  {
    "kind": "integer",
    "maximum": 300,
    "minimum": 10,
    "name": "InpGChannelLen",
    "required": false
  },
  {
    "kind": "integer",
    "maximum": 1000,
    "minimum": 1,
    "name": "InpNinjaSignal",
    "required": false
  },
  {
    "kind": "float",
    "maximum": 5.0,
    "minimum": 0.5,
    "name": "InpRewardRisk",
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
    "maximum": 500,
    "minimum": 2,
    "name": "InpSwingBars",
    "required": false
  },
  {
    "kind": "integer",
    "maximum": 100000,
    "minimum": 400,
    "name": "InpWarmupBars",
    "required": false
  }
]
```

Copy MQL5/ into the MT5 terminal data folder, then open and compile the Expert in MetaEditor. A library version is technical qualification, not market or live approval.
