# Strategy export

Version: v-ad0b8f63088412e0948cf1b7c48d07a5

Manifest SHA-256: 147e3ae657ccfa8d60b11051ce392c7018ee018b77ea3cabb15c4b422df6785c

Source SHA-256: c31a7b3e4cd6e45e0b3910497c6445f83564c6d99346f9bfed5bc9f57dae4161

Kernel version: 1.15.0

## Supported inputs

```json
[
  {
    "kind": "integer",
    "maximum": 1439,
    "minimum": 1,
    "name": "InpBoxEndMinute",
    "required": false
  },
  {
    "kind": "integer",
    "maximum": 1439,
    "minimum": 0,
    "name": "InpBoxStartMinute",
    "required": false
  },
  {
    "kind": "integer",
    "maximum": 840,
    "minimum": -720,
    "name": "InpBrokerDaylightOffset",
    "required": false
  },
  {
    "kind": "integer",
    "maximum": 840,
    "minimum": -720,
    "name": "InpBrokerStandardOffset",
    "required": false
  },
  {
    "kind": "integer",
    "maximum": 1439,
    "minimum": 1,
    "name": "InpEntryEndMinute",
    "required": false
  },
  {
    "kind": "float",
    "maximum": 50.0,
    "minimum": 0.0,
    "name": "InpRiskPerTrade",
    "required": false
  },
  {
    "kind": "float",
    "maximum": 2.4,
    "minimum": 1.6,
    "name": "InpWickBodyRatio",
    "required": false
  }
]
```

Copy MQL5/ into the MT5 terminal data folder, then open and compile the Expert in MetaEditor. A library version is technical qualification, not market or live approval.
