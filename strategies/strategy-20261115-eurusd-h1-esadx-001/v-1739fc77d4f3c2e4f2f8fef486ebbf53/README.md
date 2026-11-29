# Strategy export

Version: v-1739fc77d4f3c2e4f2f8fef486ebbf53

Manifest SHA-256: b9078f122db3a957963b44eac36db120c6b9fb3be0c8cbd36e3c2697e20369af

Source SHA-256: 18bc86258c4e5c7588a2616ae66719180867c953b48aa909c058adeb6282e645

Kernel version: 1.17.0

## Supported inputs

```json
[
  {
    "kind": "integer",
    "maximum": 15,
    "minimum": 15,
    "name": "adx_level",
    "required": false
  },
  {
    "kind": "integer",
    "maximum": 18,
    "minimum": 3,
    "name": "buy_sl_offset_pips",
    "required": false
  },
  {
    "kind": "integer",
    "maximum": 3,
    "minimum": 3,
    "name": "di_cross_window",
    "required": false
  },
  {
    "kind": "integer",
    "maximum": 15,
    "minimum": 3,
    "name": "ema_period",
    "required": false
  },
  {
    "kind": "integer",
    "maximum": 15,
    "minimum": 15,
    "name": "sell_sl_offset_pips",
    "required": false
  }
]
```

Copy MQL5/ into the MT5 terminal data folder, then open and compile the Expert in MetaEditor. A library version is technical qualification, not market or live approval.
