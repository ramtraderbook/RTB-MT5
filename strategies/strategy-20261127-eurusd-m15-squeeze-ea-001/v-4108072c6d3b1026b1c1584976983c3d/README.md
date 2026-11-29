# Strategy export

Version: v-4108072c6d3b1026b1c1584976983c3d

Manifest SHA-256: 44e164e4ceabee4437784d5b29270e6ea65040d4e15eed51592f312c1cecde81

Source SHA-256: 5097dcaa2d8c9ed88b420d533837038bf88381095606d7e126924221fac7a338

Kernel version: 1.17.0

## Supported inputs

```json
[
  {
    "kind": "integer",
    "maximum": 16,
    "minimum": 8,
    "name": "cooldown_bars",
    "required": false
  },
  {
    "kind": "integer",
    "maximum": 192,
    "minimum": 96,
    "name": "lookback",
    "required": false
  },
  {
    "kind": "integer",
    "maximum": 20,
    "minimum": 16,
    "name": "rr_x10",
    "required": false
  }
]
```

Copy MQL5/ into the MT5 terminal data folder, then open and compile the Expert in MetaEditor. A library version is technical qualification, not market or live approval.
