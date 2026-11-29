# Strategy export

Version: v-d98bf8ea5b34460f79e03136aa413648

Manifest SHA-256: 2202336027f7f5793d9190564ee785f9f9f0f1ed326dcb4d5491ecd4c5b41edd

Source SHA-256: 0a835edd50b8c5eb79128343249bea40da273c19fad379d16295995d608831df

Kernel version: 1.17.0

## Supported inputs

```json
[
  {
    "kind": "float",
    "maximum": 300.0,
    "minimum": 5.0,
    "name": "be_pips",
    "required": false
  },
  {
    "kind": "float",
    "maximum": 99.0,
    "minimum": 51.0,
    "name": "exit_level",
    "required": false
  },
  {
    "kind": "float",
    "maximum": 100.0,
    "minimum": 50.0,
    "name": "overbought",
    "required": false
  },
  {
    "kind": "float",
    "maximum": 50.0,
    "minimum": 0.0,
    "name": "oversold",
    "required": false
  },
  {
    "kind": "integer",
    "maximum": 100,
    "minimum": 0,
    "name": "seq_window",
    "required": false
  },
  {
    "kind": "float",
    "maximum": 300.0,
    "minimum": 5.0,
    "name": "sl_min_pips",
    "required": false
  },
  {
    "kind": "integer",
    "maximum": 50,
    "minimum": 2,
    "name": "stoch_lookback",
    "required": false
  }
]
```

Copy MQL5/ into the MT5 terminal data folder, then open and compile the Expert in MetaEditor. A library version is technical qualification, not market or live approval.
