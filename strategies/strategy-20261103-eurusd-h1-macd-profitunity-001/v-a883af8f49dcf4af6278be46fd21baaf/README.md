# Strategy export

Version: v-a883af8f49dcf4af6278be46fd21baaf

Manifest SHA-256: e1fe213269aecb57bccc0cf989d4e5776cdd44fe7596bb982425a1ec5f4f5f72

Source SHA-256: 92610d045ff07e580383a7a42392e4db2c41a033ddb8513d1e9edd245dc665ac

Kernel version: 1.15.0

## Supported inputs

```json
[
  {
    "kind": "integer",
    "maximum": 50,
    "minimum": 1,
    "name": "InpFractalLookback",
    "required": true
  },
  {
    "kind": "integer",
    "maximum": 100,
    "minimum": 5,
    "name": "InpMacdFast",
    "required": true
  },
  {
    "kind": "integer",
    "maximum": 50,
    "minimum": 2,
    "name": "InpMacdSignal",
    "required": true
  },
  {
    "kind": "integer",
    "maximum": 300,
    "minimum": 10,
    "name": "InpMacdSlow",
    "required": true
  }
]
```

Copy MQL5/ into the MT5 terminal data folder, then open and compile the Expert in MetaEditor. A library version is technical qualification, not market or live approval.
