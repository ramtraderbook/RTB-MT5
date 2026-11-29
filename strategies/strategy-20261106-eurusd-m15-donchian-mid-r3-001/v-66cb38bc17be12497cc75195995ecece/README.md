# Strategy export

Version: v-66cb38bc17be12497cc75195995ecece

Manifest SHA-256: d8efd99c9289e74135a6d6a54e876d604a0a1e22cba97364b7d3eb62560713e2

Source SHA-256: 556def9ba79697d79df7ff12d4625d308f53751dee81ec0b3c3e649d237d72fd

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
