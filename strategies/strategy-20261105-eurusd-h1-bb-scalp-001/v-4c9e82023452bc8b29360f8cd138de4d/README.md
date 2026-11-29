# Strategy export

Version: v-4c9e82023452bc8b29360f8cd138de4d

Manifest SHA-256: 67cf538bf1aadc74375ea4088970da03ffb0961d82e99500575082f8dd904d8b

Source SHA-256: 780e93c4ff86a010db967c1aad4f56d17fb53a6c479f3b924331fd19f23a9e60

Kernel version: 1.15.0

## Supported inputs

```json
[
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
    "maximum": 50.0,
    "minimum": 3.0,
    "name": "InpTrailPips",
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
