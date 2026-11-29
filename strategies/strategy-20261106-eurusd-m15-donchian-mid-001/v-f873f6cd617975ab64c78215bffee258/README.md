# Strategy export

Version: v-f873f6cd617975ab64c78215bffee258

Manifest SHA-256: 92fd7275b4c38e099a12b12e64b73c56c3c97893e4c03520cc2a7301564e5736

Source SHA-256: 0182e83eb9f24dc7497e2612471244d6283ad8d2e5e43d3a8eb85686d2b3f572

Kernel version: 1.15.0

## Supported inputs

```json
[
  {
    "kind": "integer",
    "maximum": 50,
    "minimum": 2,
    "name": "InpAtrPeriod",
    "required": true
  },
  {
    "kind": "integer",
    "maximum": 300,
    "minimum": 20,
    "name": "InpDonchianLen",
    "required": true
  },
  {
    "kind": "float",
    "maximum": 3.0,
    "minimum": 0.1,
    "name": "InpMinSlAtr",
    "required": true
  },
  {
    "kind": "float",
    "maximum": 5.0,
    "minimum": 0.5,
    "name": "InpRrRatio",
    "required": true
  },
  {
    "kind": "float",
    "maximum": 95.0,
    "minimum": 55.0,
    "name": "InpRsiHigh",
    "required": true
  },
  {
    "kind": "integer",
    "maximum": 50,
    "minimum": 1,
    "name": "InpRsiLookback",
    "required": true
  },
  {
    "kind": "float",
    "maximum": 45.0,
    "minimum": 5.0,
    "name": "InpRsiLow",
    "required": true
  },
  {
    "kind": "integer",
    "maximum": 50,
    "minimum": 2,
    "name": "InpRsiPeriod",
    "required": true
  },
  {
    "kind": "integer",
    "maximum": 50,
    "minimum": 2,
    "name": "InpSwingLookback",
    "required": true
  },
  {
    "kind": "integer",
    "maximum": 100,
    "minimum": 5,
    "name": "InpVolMaPeriod",
    "required": true
  },
  {
    "kind": "integer",
    "maximum": 300,
    "minimum": 5,
    "name": "InpWidthAvgPeriod",
    "required": true
  },
  {
    "kind": "float",
    "maximum": 2.0,
    "minimum": 0.1,
    "name": "InpWidthRatio",
    "required": true
  }
]
```

Copy MQL5/ into the MT5 terminal data folder, then open and compile the Expert in MetaEditor. A library version is technical qualification, not market or live approval.
