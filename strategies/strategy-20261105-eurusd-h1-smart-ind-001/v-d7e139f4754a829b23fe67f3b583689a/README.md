# Strategy export

Version: v-d7e139f4754a829b23fe67f3b583689a

Manifest SHA-256: b9b671fe3c4e153e16ee8e52a521f19976bb4f36713c14d4b17387e37390a05d

Source SHA-256: d546fa662cfd90d77e3e7a337caa8e48b373fbadabb1069aac42c8832d0bbe6c

Kernel version: 1.15.0

## Supported inputs

```json
[
  {
    "kind": "integer",
    "maximum": 50,
    "minimum": 2,
    "name": "InpFastMa",
    "required": true
  },
  {
    "kind": "integer",
    "maximum": 50,
    "minimum": 2,
    "name": "InpMacdFast",
    "required": true
  },
  {
    "kind": "integer",
    "maximum": 20,
    "minimum": 1,
    "name": "InpMacdSignal",
    "required": true
  },
  {
    "kind": "integer",
    "maximum": 100,
    "minimum": 5,
    "name": "InpMacdSlow",
    "required": true
  },
  {
    "kind": "float",
    "maximum": 50.0,
    "minimum": 0.0,
    "name": "InpMinSlPips",
    "required": true
  },
  {
    "kind": "float",
    "maximum": 0.5,
    "minimum": 0.05,
    "name": "InpSarMax",
    "required": true
  },
  {
    "kind": "float",
    "maximum": 0.1,
    "minimum": 0.005,
    "name": "InpSarStep",
    "required": true
  },
  {
    "kind": "integer",
    "maximum": 200,
    "minimum": 10,
    "name": "InpSlowMa",
    "required": true
  },
  {
    "kind": "float",
    "maximum": 50.0,
    "minimum": 5.0,
    "name": "InpStochBuyLevel",
    "required": true
  },
  {
    "kind": "integer",
    "maximum": 30,
    "minimum": 1,
    "name": "InpStochD",
    "required": true
  },
  {
    "kind": "integer",
    "maximum": 50,
    "minimum": 2,
    "name": "InpStochK",
    "required": true
  },
  {
    "kind": "integer",
    "maximum": 20,
    "minimum": 1,
    "name": "InpStochLookback",
    "required": true
  },
  {
    "kind": "float",
    "maximum": 95.0,
    "minimum": 50.0,
    "name": "InpStochSellLevel",
    "required": true
  },
  {
    "kind": "integer",
    "maximum": 20,
    "minimum": 1,
    "name": "InpStochSlowing",
    "required": true
  },
  {
    "kind": "float",
    "maximum": 50.0,
    "minimum": 3.0,
    "name": "InpTrailPips",
    "required": true
  }
]
```

Copy MQL5/ into the MT5 terminal data folder, then open and compile the Expert in MetaEditor. A library version is technical qualification, not market or live approval.
