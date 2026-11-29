# Strategy export

Version: v-28803deb1d33fdb3328078d6e6c2f2f3

Manifest SHA-256: 31a792ed46feb976b0fb0160d98f097d7a54321271a60bdc944fc6a50927a74e

Source SHA-256: 215878c4dbed63e14857ada10c3bbbd53aa663ff96f456ade6ef345a8e6771c4

Kernel version: 1.17.0

## Supported inputs

```json
[
  {
    "kind": "integer",
    "maximum": 24,
    "minimum": 1,
    "name": "asia_end_hour",
    "required": false
  },
  {
    "kind": "integer",
    "maximum": 23,
    "minimum": 0,
    "name": "asia_start_hour",
    "required": false
  },
  {
    "kind": "integer",
    "maximum": 200,
    "minimum": 0,
    "name": "cooldown_bars",
    "required": false
  },
  {
    "kind": "integer",
    "maximum": 15,
    "minimum": 5,
    "name": "disp_atr_x10",
    "required": false
  },
  {
    "kind": "integer",
    "maximum": 50,
    "minimum": 1,
    "name": "expiry_bars",
    "required": false
  },
  {
    "kind": "integer",
    "maximum": 24,
    "minimum": 1,
    "name": "kz1_end_hour",
    "required": false
  },
  {
    "kind": "integer",
    "maximum": 23,
    "minimum": 0,
    "name": "kz1_start_hour",
    "required": false
  },
  {
    "kind": "integer",
    "maximum": 24,
    "minimum": 1,
    "name": "kz2_end_hour",
    "required": false
  },
  {
    "kind": "integer",
    "maximum": 23,
    "minimum": 0,
    "name": "kz2_start_hour",
    "required": false
  },
  {
    "kind": "integer",
    "maximum": 16,
    "minimum": 4,
    "name": "max_bars",
    "required": false
  },
  {
    "kind": "integer",
    "maximum": 40,
    "minimum": 10,
    "name": "rr_x10",
    "required": false
  },
  {
    "kind": "integer",
    "maximum": 200,
    "minimum": 0,
    "name": "sl_buf_x100",
    "required": false
  },
  {
    "kind": "integer",
    "maximum": 20,
    "minimum": 1,
    "name": "swing_n",
    "required": false
  },
  {
    "kind": "integer",
    "maximum": 1,
    "minimum": 0,
    "name": "use_ema_filter",
    "required": false
  },
  {
    "kind": "integer",
    "maximum": 1,
    "minimum": 0,
    "name": "use_killzone",
    "required": false
  }
]
```

Copy MQL5/ into the MT5 terminal data folder, then open and compile the Expert in MetaEditor. A library version is technical qualification, not market or live approval.
