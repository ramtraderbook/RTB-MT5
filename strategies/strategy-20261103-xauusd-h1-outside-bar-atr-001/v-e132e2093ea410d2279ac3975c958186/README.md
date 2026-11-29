# Strategy export

Version: v-e132e2093ea410d2279ac3975c958186

Manifest SHA-256: 1513cea8cc82f93aaef5c52e129edd62f60bdbf04615422adcf369b6d9a5d570

Source SHA-256: 2c6b192c9e2eb4385cd58ae80db93a5dfcd2e3865ac247bdab23e0cf4b6d316b

Kernel version: 1.15.0

## Supported inputs

```json
[
  {
    "kind": "integer",
    "maximum": 28,
    "minimum": 7,
    "name": "InpATRPeriod",
    "required": true
  },
  {
    "kind": "integer",
    "maximum": 21,
    "minimum": 5,
    "name": "InpEMAPeriod",
    "required": true
  },
  {
    "kind": "float",
    "maximum": 2.0,
    "minimum": 0.5,
    "name": "InpMinEmaDistanceATR",
    "required": true
  },
  {
    "kind": "float",
    "maximum": 60.0,
    "minimum": 15.0,
    "name": "InpMinSlopeDegrees",
    "required": true
  },
  {
    "kind": "float",
    "maximum": 0.5,
    "minimum": 0.1,
    "name": "InpSlopeScaleATR",
    "required": true
  }
]
```

Copy MQL5/ into the MT5 terminal data folder, then open and compile the Expert in MetaEditor. A library version is technical qualification, not market or live approval.
