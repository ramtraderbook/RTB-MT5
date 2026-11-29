# Strategy export

Version: v-ae68876377a7ab2ba485c696fb995c78

Manifest SHA-256: f5b01d0d8efb88012895487078ea863686100ea609eb17e5a581c9ac788f8373

Source SHA-256: 6832073e089af75fcc7da88422a1ae45e00dc64e2d6447807676bcffcf508f0f

Kernel version: 1.17.0

## Supported inputs

```json
[
  {
    "kind": "integer",
    "maximum": 100,
    "minimum": 2,
    "name": "extreme_bars",
    "required": false
  },
  {
    "kind": "integer",
    "maximum": 300,
    "minimum": 2,
    "name": "fast_period",
    "required": false
  },
  {
    "kind": "integer",
    "maximum": 500,
    "minimum": 2,
    "name": "rvi_period",
    "required": false
  },
  {
    "kind": "integer",
    "maximum": 50,
    "minimum": 0,
    "name": "sl_buffer_pips",
    "required": false
  },
  {
    "kind": "integer",
    "maximum": 400,
    "minimum": 3,
    "name": "slow_period",
    "required": false
  }
]
```

Copy MQL5/ into the MT5 terminal data folder, then open and compile the Expert in MetaEditor. A library version is technical qualification, not market or live approval.
