# Strategy export

Version: v-9ad75ce5aadd7384be058dd2089c0647

Manifest SHA-256: 2a4c962ee3d3e221fdc3c506095d73a985bfe2f7523c30274b1677cae2e56def

Source SHA-256: 47a25b9b0a988ca338797e7d970e062ac6470e4170ed209e53dad2676f151168

Kernel version: 1.15.0

## Supported inputs

```json
[
  {
    "kind": "integer",
    "maximum": 11,
    "minimum": 7,
    "name": "InpEMAPeriod",
    "required": true
  },
  {
    "kind": "float",
    "maximum": 8.0,
    "minimum": 4.0,
    "name": "InpMinEmaDistancePips",
    "required": true
  },
  {
    "kind": "float",
    "maximum": 36.0,
    "minimum": 24.0,
    "name": "InpMinSlopeDegrees",
    "required": true
  }
]
```

Copy MQL5/ into the MT5 terminal data folder, then open and compile the Expert in MetaEditor. A library version is technical qualification, not market or live approval.
