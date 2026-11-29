# Strategy export

Version: v-8c25d45c4c2dc84013ec9173b5474a55

Manifest SHA-256: 15af9f54088dfebf2c2e1dae0a934bef0a3ed16e4d5f1aa520f2205f9972308d

Source SHA-256: 9d389afed3de09e0693e9e5b3397ad813a4462b45619b31d5d1c4d54edf64721

Kernel version: 1.15.0

## Supported inputs

```json
[
  {
    "kind": "float",
    "maximum": 10.0,
    "minimum": 0.0,
    "name": "InpEntryBufferPips",
    "required": true
  },
  {
    "kind": "integer",
    "maximum": 30,
    "minimum": 3,
    "name": "InpMacdFast",
    "required": true
  },
  {
    "kind": "integer",
    "maximum": 30,
    "minimum": 2,
    "name": "InpMacdSignal",
    "required": true
  },
  {
    "kind": "integer",
    "maximum": 80,
    "minimum": 10,
    "name": "InpMacdSlow",
    "required": true
  },
  {
    "kind": "float",
    "maximum": 0.5,
    "minimum": 0.05,
    "name": "InpSarMax",
    "required": true
  },
  {
    "kind": "float",
    "maximum": 0.1,
    "minimum": 0.005,
    "name": "InpSarStep",
    "required": true
  },
  {
    "kind": "float",
    "maximum": 30.0,
    "minimum": 5.0,
    "name": "InpSlOffsetPips",
    "required": true
  },
  {
    "kind": "integer",
    "maximum": 1,
    "minimum": 0,
    "name": "InpUsePsar",
    "required": true
  }
]
```

Copy MQL5/ into the MT5 terminal data folder, then open and compile the Expert in MetaEditor. A library version is technical qualification, not market or live approval.
