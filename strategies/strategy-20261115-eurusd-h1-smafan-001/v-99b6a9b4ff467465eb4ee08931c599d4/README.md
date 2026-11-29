# Strategy export

Version: v-99b6a9b4ff467465eb4ee08931c599d4

Manifest SHA-256: 1c935e4d76f073a5739aeee267ad331cf298949f0e6118dea37d9df74cedc653

Source SHA-256: 55411579dddd5db1ccaeac97c07228563d24f595f56830c8160e14008f635616

Kernel version: 1.17.0

## Supported inputs

```json
[
  {
    "kind": "float",
    "maximum": 5.0,
    "minimum": 0.0,
    "name": "flat_atr_mult",
    "required": false
  },
  {
    "kind": "integer",
    "maximum": 20,
    "minimum": 1,
    "name": "pending_expiry_bars",
    "required": false
  },
  {
    "kind": "integer",
    "maximum": 1000,
    "minimum": 10,
    "name": "trail_points",
    "required": false
  }
]
```

Copy MQL5/ into the MT5 terminal data folder, then open and compile the Expert in MetaEditor. A library version is technical qualification, not market or live approval.
