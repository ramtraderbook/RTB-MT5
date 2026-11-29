# Strategy export

Version: v-e1d27816d307c6b9b7ef082e1f3bfe69

Manifest SHA-256: 0ca3723668b413ab16662a7c4265078f385657f462c1fe249497caa80aee6a43

Source SHA-256: 634ebe9b6032894cd259c62ff9a11918df9aa532d76cc2fcb9456e9e598df0ca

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
