# Strategy export

Version: v-3b3021ca52441b09a5f162f026b24829

Manifest SHA-256: 66cd67c724c36fdc04d5b7e69a58e5581eea9218ec14e1190a5af4e507a6feea

Source SHA-256: 21d15e10a1bc60c85b2de0aec257e3b839804f3f234332f2ec62bf74aadeb411

Kernel version: 1.17.0

## Supported inputs

```json
[
  {
    "kind": "float",
    "maximum": 60.0,
    "minimum": 10.0,
    "name": "be_trigger_pips",
    "required": false
  },
  {
    "kind": "float",
    "maximum": 2.0,
    "minimum": 0.0,
    "name": "flat_atr_mult",
    "required": false
  },
  {
    "kind": "float",
    "maximum": 100.0,
    "minimum": 5.0,
    "name": "sl_min_pips",
    "required": false
  },
  {
    "kind": "float",
    "maximum": 10.0,
    "minimum": 1.0,
    "name": "spec_atr_mult",
    "required": false
  },
  {
    "kind": "float",
    "maximum": 300.0,
    "minimum": 50.0,
    "name": "tp_pips",
    "required": false
  }
]
```

Copy MQL5/ into the MT5 terminal data folder, then open and compile the Expert in MetaEditor. A library version is technical qualification, not market or live approval.
