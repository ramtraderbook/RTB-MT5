# Strategy export

Version: v-96e03240f86b556a9b01ecf927e3f050

Manifest SHA-256: a25eac33af3aa6cd574cad61f8e5814ac1a64d683fc48cbbbd5a2233c0118765

Source SHA-256: e9a8c53249e89fd847f03ff4ac906f43793a244624f3310678be2f1d5cd24250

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
