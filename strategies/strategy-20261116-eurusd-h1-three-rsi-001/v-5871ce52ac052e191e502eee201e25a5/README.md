# Strategy export

Version: v-5871ce52ac052e191e502eee201e25a5

Manifest SHA-256: 2f0eed09e787a88ad18dcc721d3191bac2a7c43f6327bcb6ac4fbd9faa38c7c0

Source SHA-256: 81f0c151e026642df029ab850c1ad0c19d11feb85c1c29b8fc0d36d9ceb00100

Kernel version: 1.17.0

## Supported inputs

```json
[
  {
    "kind": "integer",
    "maximum": 50,
    "minimum": 50,
    "name": "hold_level",
    "required": false
  },
  {
    "kind": "integer",
    "maximum": 8,
    "minimum": 8,
    "name": "rsi_fast",
    "required": false
  },
  {
    "kind": "integer",
    "maximum": 14,
    "minimum": 14,
    "name": "rsi_mid",
    "required": false
  },
  {
    "kind": "integer",
    "maximum": 19,
    "minimum": 19,
    "name": "rsi_slow",
    "required": false
  },
  {
    "kind": "integer",
    "maximum": 25,
    "minimum": 6,
    "name": "sl_offset_pips",
    "required": false
  },
  {
    "kind": "integer",
    "maximum": 14,
    "minimum": 5,
    "name": "sma_period",
    "required": false
  }
]
```

Copy MQL5/ into the MT5 terminal data folder, then open and compile the Expert in MetaEditor. A library version is technical qualification, not market or live approval.
