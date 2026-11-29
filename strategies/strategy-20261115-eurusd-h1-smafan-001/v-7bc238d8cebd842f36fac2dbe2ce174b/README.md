# Strategy export

Version: v-7bc238d8cebd842f36fac2dbe2ce174b

Manifest SHA-256: c3df9b4b15b34520a7f6d0c3dac76da2b95ebd606c8c24ed384817d603dd412a

Source SHA-256: b39a57fc006fe711e4e945e91f1f7ee16ae165668e3f9fcbbca1e06343e422e3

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
    "kind": "float",
    "maximum": 5.0,
    "minimum": 0.5,
    "name": "trail_atr_mult",
    "required": false
  }
]
```

Copy MQL5/ into the MT5 terminal data folder, then open and compile the Expert in MetaEditor. A library version is technical qualification, not market or live approval.
