# Strategy export

Version: v-7e6cc7da7c52ebbfbcffa6cfd868d538

Manifest SHA-256: 12c815486c6b5eaca52e71c9c0b81f57dbe0be0673f27c02e71b7c784a51a0c8

Source SHA-256: fd36db813b2f75b43bc200a78b02070374fc4437ed442420ffe5c8f2f3bed421

Kernel version: 1.17.0

## Supported inputs

```json
[
  {
    "kind": "integer",
    "maximum": 98,
    "minimum": 2,
    "name": "atr_period",
    "required": false
  },
  {
    "kind": "integer",
    "maximum": 60,
    "minimum": 10,
    "name": "key_lookback",
    "required": false
  },
  {
    "kind": "integer",
    "maximum": 100,
    "minimum": 2,
    "name": "rsi_period",
    "required": false
  }
]
```

Copy MQL5/ into the MT5 terminal data folder, then open and compile the Expert in MetaEditor. A library version is technical qualification, not market or live approval.
