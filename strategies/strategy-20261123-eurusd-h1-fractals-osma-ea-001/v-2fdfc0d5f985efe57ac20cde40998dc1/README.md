# Strategy export

Version: v-2fdfc0d5f985efe57ac20cde40998dc1

Manifest SHA-256: ef057032360a8f745af7f38601ff35a0c6db45855d2868cf55e1e57ba46b9b69

Source SHA-256: 94a81bb983c12a9444f6a45b5dee29c3e15c1087735944c25644245bf5ae3ac6

Kernel version: 1.17.0

## Supported inputs

```json
[
  {
    "kind": "integer",
    "maximum": 120,
    "minimum": 20,
    "name": "min_sl_points",
    "required": false
  },
  {
    "kind": "integer",
    "maximum": 40,
    "minimum": 0,
    "name": "sl_buffer_points",
    "required": false
  },
  {
    "kind": "integer",
    "maximum": 50,
    "minimum": 10,
    "name": "tp_ratio_x10",
    "required": false
  }
]
```

Copy MQL5/ into the MT5 terminal data folder, then open and compile the Expert in MetaEditor. A library version is technical qualification, not market or live approval.
