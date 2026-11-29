# Strategy export

Version: v-1d242acf40d7d389015fcabb95cd233b

Manifest SHA-256: c91ca330a7d44b0c076a4fa4666115357e4668c5b4b1722682589a4591bc51e0

Source SHA-256: cb1a93633f5516d15a1e59f05e57f78c4c2bb4bfd7dacef9ed4b41d1c17fffec

Kernel version: 1.17.0

## Supported inputs

```json
[
  {
    "kind": "integer",
    "maximum": 500,
    "minimum": 1,
    "name": "atr_period",
    "required": false
  },
  {
    "kind": "integer",
    "maximum": 500,
    "minimum": 1,
    "name": "junior_fast",
    "required": false
  },
  {
    "kind": "integer",
    "maximum": 500,
    "minimum": 1,
    "name": "junior_signal",
    "required": false
  },
  {
    "kind": "integer",
    "maximum": 500,
    "minimum": 2,
    "name": "junior_slow",
    "required": false
  },
  {
    "kind": "float",
    "maximum": 1.0,
    "minimum": 0.0,
    "name": "near_band_atr",
    "required": false
  },
  {
    "kind": "integer",
    "maximum": 500,
    "minimum": 1,
    "name": "senior_fast",
    "required": false
  },
  {
    "kind": "integer",
    "maximum": 500,
    "minimum": 1,
    "name": "senior_signal",
    "required": false
  },
  {
    "kind": "integer",
    "maximum": 500,
    "minimum": 2,
    "name": "senior_slow",
    "required": false
  },
  {
    "kind": "float",
    "maximum": 10.0,
    "minimum": 0.1,
    "name": "sl_atr",
    "required": false
  },
  {
    "kind": "integer",
    "maximum": 200,
    "minimum": 1,
    "name": "slope_bars",
    "required": false
  },
  {
    "kind": "integer",
    "maximum": 500,
    "minimum": 1,
    "name": "sma_period",
    "required": false
  }
]
```

Copy MQL5/ into the MT5 terminal data folder, then open and compile the Expert in MetaEditor. A library version is technical qualification, not market or live approval.
