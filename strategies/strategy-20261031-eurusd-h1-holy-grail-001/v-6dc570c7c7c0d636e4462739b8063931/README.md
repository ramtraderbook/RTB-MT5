# Strategy export

Version: v-6dc570c7c7c0d636e4462739b8063931

Manifest SHA-256: c33e1604430fb02a2d03d0114e5f2aea8aac641cf4472a5fb6e7ecdd00520f80

Source SHA-256: 6b6192b57562c8841777e83ea45d37a753917741ca5c427d1ee665a6d9c19064

Kernel version: 1.15.0

## Supported inputs

```json
[
  {
    "kind": "float",
    "maximum": 30.0,
    "minimum": 30.0,
    "name": "InpADXEntryLevel",
    "required": false
  },
  {
    "kind": "float",
    "maximum": 50.0,
    "minimum": 50.0,
    "name": "InpADXExitLevel",
    "required": false
  },
  {
    "kind": "float",
    "maximum": 15.0,
    "minimum": 15.0,
    "name": "InpADXFlatLevel",
    "required": false
  },
  {
    "kind": "integer",
    "maximum": 17,
    "minimum": 11,
    "name": "InpADXPeriod",
    "required": false
  },
  {
    "kind": "integer",
    "maximum": 24,
    "minimum": 16,
    "name": "InpEMAPeriod",
    "required": false
  }
]
```

Copy MQL5/ into the MT5 terminal data folder, then open and compile the Expert in MetaEditor. A library version is technical qualification, not market or live approval.
