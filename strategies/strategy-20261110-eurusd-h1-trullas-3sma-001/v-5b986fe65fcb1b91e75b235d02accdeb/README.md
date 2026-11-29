# Strategy export

Version: v-5b986fe65fcb1b91e75b235d02accdeb

Manifest SHA-256: be519afef33c1d49cf0a6817300a01d31b74834d15da0f74fa62b31b022d7913

Source SHA-256: ee14961b77c95ec6dfc92e47d3dcd311f10f4f9fbf579b74f711009c0208eb19

Kernel version: 1.15.0

## Supported inputs

```json
[
  {
    "kind": "integer",
    "maximum": 200,
    "minimum": 1,
    "name": "InpAtrPeriod",
    "required": false
  },
  {
    "kind": "integer",
    "maximum": 100,
    "minimum": 1,
    "name": "InpFastPeriod",
    "required": false
  },
  {
    "kind": "integer",
    "maximum": 300,
    "minimum": 10,
    "name": "InpMidPeriod",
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
    "maximum": 50,
    "minimum": 1,
    "name": "InpSlopeBars",
    "required": false
  },
  {
    "kind": "integer",
    "maximum": 1000,
    "minimum": 20,
    "name": "InpSlowPeriod",
    "required": false
  },
  {
    "kind": "float",
    "maximum": 20.0,
    "minimum": 0.5,
    "name": "InpStopAtrMult",
    "required": false
  }
]
```

Copy MQL5/ into the MT5 terminal data folder, then open and compile the Expert in MetaEditor. A library version is technical qualification, not market or live approval.
