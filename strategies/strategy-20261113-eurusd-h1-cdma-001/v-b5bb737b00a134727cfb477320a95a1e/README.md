# Strategy export

Version: v-b5bb737b00a134727cfb477320a95a1e

Manifest SHA-256: a7c7cbff8a23924b7be55e2991b376d4e32ca8ce4e2612b0d68c2e8bbae441ef

Source SHA-256: 5749ce80d5895cbb29c877973db986e0d736615b1ec56405311bc9fc9995a693

Kernel version: 1.17.0

## Supported inputs

```json
[
  {
    "kind": "integer",
    "maximum": 100,
    "minimum": 2,
    "name": "fast_fast",
    "required": false
  },
  {
    "kind": "integer",
    "maximum": 200,
    "minimum": 3,
    "name": "fast_slow",
    "required": false
  },
  {
    "kind": "integer",
    "maximum": 1,
    "minimum": 0,
    "name": "require_zone",
    "required": false
  },
  {
    "kind": "integer",
    "maximum": 100,
    "minimum": 5,
    "name": "sl_pips",
    "required": false
  },
  {
    "kind": "integer",
    "maximum": 200,
    "minimum": 2,
    "name": "slow_fast",
    "required": false
  },
  {
    "kind": "integer",
    "maximum": 100,
    "minimum": 2,
    "name": "slow_signal",
    "required": false
  },
  {
    "kind": "integer",
    "maximum": 300,
    "minimum": 3,
    "name": "slow_slow",
    "required": false
  },
  {
    "kind": "integer",
    "maximum": 60,
    "minimum": 5,
    "name": "trail_pips",
    "required": false
  },
  {
    "kind": "integer",
    "maximum": 200,
    "minimum": 2,
    "name": "trend_period",
    "required": false
  }
]
```

Copy MQL5/ into the MT5 terminal data folder, then open and compile the Expert in MetaEditor. A library version is technical qualification, not market or live approval.
