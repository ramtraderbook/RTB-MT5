# Strategy export

Version: v-52ae31efdbba361063f1598acb0c8f47

Manifest SHA-256: 7cb7f6c4fe194770fc158cc9759a409a91939056b7bf635d57a3de6a2bfb61d2

Source SHA-256: 50db432572b1922e4a61378aa6624be729f0519b05f3cdbba0017e5e5d759695

Kernel version: 1.15.0

## Supported inputs

```json
[
  {
    "kind": "boolean",
    "maximum": null,
    "minimum": null,
    "name": "InpDiagnosticMode",
    "required": false
  },
  {
    "kind": "float",
    "maximum": 0.0,
    "minimum": 0.0,
    "name": "InpFixedLot",
    "required": false
  },
  {
    "kind": "integer",
    "maximum": 1,
    "minimum": 1,
    "name": "InpMaxPositions",
    "required": false
  },
  {
    "kind": "float",
    "maximum": 50.0,
    "minimum": 50.0,
    "name": "InpRiskPerTrade",
    "required": false
  },
  {
    "kind": "float",
    "maximum": 2.0,
    "minimum": 2.0,
    "name": "bb_deviation",
    "required": false
  },
  {
    "kind": "integer",
    "maximum": 21,
    "minimum": 19,
    "name": "bb_period",
    "required": false
  },
  {
    "kind": "float",
    "maximum": 3.0,
    "minimum": 3.0,
    "name": "min_reward_risk",
    "required": false
  },
  {
    "kind": "integer",
    "maximum": 3,
    "minimum": 3,
    "name": "stoch_d",
    "required": false
  },
  {
    "kind": "integer",
    "maximum": 5,
    "minimum": 5,
    "name": "stoch_k",
    "required": false
  },
  {
    "kind": "integer",
    "maximum": 3,
    "minimum": 3,
    "name": "stoch_smoothing",
    "required": false
  }
]
```

Copy MQL5/ into the MT5 terminal data folder, then open and compile the Expert in MetaEditor. A library version is technical qualification, not market or live approval.
