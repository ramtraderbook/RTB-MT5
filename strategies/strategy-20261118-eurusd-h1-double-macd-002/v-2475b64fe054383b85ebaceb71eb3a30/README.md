# Strategy export

Version: v-2475b64fe054383b85ebaceb71eb3a30

Manifest SHA-256: be3337cf9d9cc56e05a749ff505ee4751eed85410d17d2ffc89d327d3a6eee8f

Source SHA-256: 6b326f4f5ec9a606b8dda3368b904f0459b4d675cfdf3d239fb55374c4ceea9d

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
    "maximum": 300.0,
    "minimum": 5.0,
    "name": "sl_pips",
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
