# Strategy export

Version: v-5ca46692289871d15ca8f003ef906b67

Manifest SHA-256: 00cd8adaecc568da7696d68ffee05851fe31ff71f6e7d1e69f462cc85c4bcc61

Source SHA-256: db8394b8a3e62ef265c593d67bdfd84cddf448c35ee8997449b9410c98c95ee9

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
