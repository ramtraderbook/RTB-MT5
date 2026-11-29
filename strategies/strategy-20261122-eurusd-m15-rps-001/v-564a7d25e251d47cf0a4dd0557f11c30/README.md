# Strategy export

Version: v-564a7d25e251d47cf0a4dd0557f11c30

Manifest SHA-256: 3869a2b719c479892730bf25e72b209c250dec450cb9a5d96971748870fc217f

Source SHA-256: 7b25d040610d56326ae22d31ef88fca9b2a7d5166cb2770c17ccaf6e03bcfea4

Kernel version: 1.17.0

## Supported inputs

```json
[
  {
    "kind": "boolean",
    "maximum": null,
    "minimum": null,
    "name": "InpDiagnosticMode",
    "required": false
  },
  {
    "kind": "float",
    "maximum": 0.0,
    "minimum": 0.0,
    "name": "InpFixedLot",
    "required": false
  },
  {
    "kind": "integer",
    "maximum": 1,
    "minimum": 1,
    "name": "InpMaxPositions",
    "required": false
  },
  {
    "kind": "float",
    "maximum": 50.0,
    "minimum": 50.0,
    "name": "InpRiskPerTrade",
    "required": false
  },
  {
    "kind": "integer",
    "maximum": 50,
    "minimum": 5,
    "name": "sl_cap_pips",
    "required": false
  },
  {
    "kind": "integer",
    "maximum": 15,
    "minimum": 5,
    "name": "swing_bars",
    "required": false
  },
  {
    "kind": "float",
    "maximum": 3.0,
    "minimum": 2.0,
    "name": "tp_mult",
    "required": false
  },
  {
    "kind": "integer",
    "maximum": 50,
    "minimum": 5,
    "name": "trail_pips",
    "required": false
  }
]
```

Copy MQL5/ into the MT5 terminal data folder, then open and compile the Expert in MetaEditor. A library version is technical qualification, not market or live approval.
