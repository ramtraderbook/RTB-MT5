# Strategy export

Version: v-39b014267ae142d3dca657e2faa9701b

Manifest SHA-256: 1a05b3bd5bbccf4b84c5f1878c1d36022431522e480b9de9a5599a5380f2c7d4

Source SHA-256: 630c4b9b8c7db2a1977948d8e5941ef5535381e2980e00f15f13563941ecc698

Kernel version: 1.15.0

## Supported inputs

```json
[
  {
    "kind": "integer",
    "maximum": 15,
    "minimum": 5,
    "name": "InpConfirmWindow",
    "required": false
  },
  {
    "kind": "integer",
    "maximum": 50,
    "minimum": 1,
    "name": "InpFastD",
    "required": false
  },
  {
    "kind": "float",
    "maximum": 99.0,
    "minimum": 1.0,
    "name": "InpFastHigh",
    "required": false
  },
  {
    "kind": "integer",
    "maximum": 100,
    "minimum": 1,
    "name": "InpFastK",
    "required": false
  },
  {
    "kind": "float",
    "maximum": 99.0,
    "minimum": 1.0,
    "name": "InpFastLow",
    "required": false
  },
  {
    "kind": "integer",
    "maximum": 50,
    "minimum": 1,
    "name": "InpFastSlowing",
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
    "maximum": 2.5,
    "minimum": 1.5,
    "name": "InpSlAtrMult",
    "required": false
  },
  {
    "kind": "integer",
    "maximum": 100,
    "minimum": 1,
    "name": "InpSlowD",
    "required": false
  },
  {
    "kind": "float",
    "maximum": 99.0,
    "minimum": 1.0,
    "name": "InpSlowHigh",
    "required": false
  },
  {
    "kind": "integer",
    "maximum": 200,
    "minimum": 1,
    "name": "InpSlowK",
    "required": false
  },
  {
    "kind": "float",
    "maximum": 99.0,
    "minimum": 1.0,
    "name": "InpSlowLow",
    "required": false
  },
  {
    "kind": "integer",
    "maximum": 100,
    "minimum": 1,
    "name": "InpSlowSlowing",
    "required": false
  }
]
```

Copy MQL5/ into the MT5 terminal data folder, then open and compile the Expert in MetaEditor. A library version is technical qualification, not market or live approval.
