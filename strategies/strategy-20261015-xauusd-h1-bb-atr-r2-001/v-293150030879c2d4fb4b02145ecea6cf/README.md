# Strategy export

Version: v-293150030879c2d4fb4b02145ecea6cf

Manifest SHA-256: 2a5beea9d59620c636282fcabcec91d0879940f92b060c9ad9b24450d758d7c5

Source SHA-256: b4cc81fe8ca832daf50b01222caa00addcd7573607a8f5b52d8540b604f5dae7

Kernel version: 1.15.0

## Supported inputs

```json
[
  {
    "kind": "integer",
    "maximum": 25,
    "minimum": 25,
    "name": "atr_period",
    "required": false
  },
  {
    "kind": "float",
    "maximum": 2.0,
    "minimum": 2.0,
    "name": "bb_deviation",
    "required": false
  },
  {
    "kind": "integer",
    "maximum": 195,
    "minimum": 195,
    "name": "bb_period",
    "required": false
  },
  {
    "kind": "integer",
    "maximum": 25,
    "minimum": 25,
    "name": "breakeven_pips",
    "required": false
  },
  {
    "kind": "float",
    "maximum": 1.5,
    "minimum": 1.5,
    "name": "entry_multiplier",
    "required": false
  },
  {
    "kind": "integer",
    "maximum": 32,
    "minimum": 32,
    "name": "pending_valid_bars",
    "required": false
  },
  {
    "kind": "integer",
    "maximum": 200,
    "minimum": 30,
    "name": "profit_target_pips",
    "required": false
  },
  {
    "kind": "float",
    "maximum": 3.1,
    "minimum": 3.1,
    "name": "sl_atr_multiplier",
    "required": false
  },
  {
    "kind": "integer",
    "maximum": 35,
    "minimum": 35,
    "name": "trailing_pips",
    "required": false
  }
]
```

Copy MQL5/ into the MT5 terminal data folder, then open and compile the Expert in MetaEditor. A library version is technical qualification, not market or live approval.
