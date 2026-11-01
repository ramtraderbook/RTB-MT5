# Strategy export

Version: v-f189e9f48f5fc26b4fed2d8746fa9ff0

Manifest SHA-256: 2f1d73ba84cee7a45759fda8a6f487fb0c65e148ac369683558b65059ccc7922

Source SHA-256: 310d7b4291b7934158b54de236297d00921f268aa7486cf8ce956427423dcb0b

Kernel version: 1.15.0

## Supported inputs

```json
[
  {
    "kind": "integer",
    "maximum": 30,
    "minimum": 28,
    "name": "KijunPeriod",
    "required": false
  },
  {
    "kind": "integer",
    "maximum": 35,
    "minimum": 33,
    "name": "SenkouPeriod",
    "required": false
  },
  {
    "kind": "integer",
    "maximum": 9,
    "minimum": 7,
    "name": "TenkanPeriod",
    "required": false
  }
]
```

Copy MQL5/ into the MT5 terminal data folder, then open and compile the Expert in MetaEditor. A library version is technical qualification, not market or live approval.
