# Strategy export

Version: v-cb4534d5b5dc0bf2a34a5974ab84e149

Manifest SHA-256: 5caaba9dd78e1da4babcf15fe5a6853cb813c417358bb8607ffa35dd195ed059

Source SHA-256: eb9ac6f573f75caeb4bc143c7bd41519f3aff9ac6ac5f61f1467592d42dcae88

Kernel version: 1.15.0

## Supported inputs

```json
[
  {
    "kind": "integer",
    "maximum": 100,
    "minimum": 2,
    "name": "InpAtrPeriod",
    "required": true
  },
  {
    "kind": "integer",
    "maximum": 200,
    "minimum": 10,
    "name": "InpBandsPeriod",
    "required": true
  },
  {
    "kind": "float",
    "maximum": 4.5,
    "minimum": 1.5,
    "name": "InpBlueDev",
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
    "maximum": 6.0,
    "minimum": 2.0,
    "name": "InpRedDev",
    "required": true
  },
  {
    "kind": "integer",
    "maximum": 50,
    "minimum": 2,
    "name": "InpRsiPeriod",
    "required": true
  },
  {
    "kind": "float",
    "maximum": 45.0,
    "minimum": 5.0,
    "name": "InpRsiZone",
    "required": true
  },
  {
    "kind": "integer",
    "maximum": 20,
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
    "name": "InpStochSlowing",
    "required": true
  },
  {
    "kind": "float",
    "maximum": 45.0,
    "minimum": 5.0,
    "name": "InpStochZone",
    "required": true
  },
  {
    "kind": "float",
    "maximum": 5.0,
    "minimum": 0.1,
    "name": "InpTrailAtrMult",
    "required": true
  },
  {
    "kind": "float",
    "maximum": 3.0,
    "minimum": 0.0,
    "name": "InpWidthMult",
    "required": true
  },
  {
    "kind": "float",
    "maximum": 3.0,
    "minimum": 1.0,
    "name": "InpYellowDev",
    "required": true
  }
]
```

Copy MQL5/ into the MT5 terminal data folder, then open and compile the Expert in MetaEditor. A library version is technical qualification, not market or live approval.
