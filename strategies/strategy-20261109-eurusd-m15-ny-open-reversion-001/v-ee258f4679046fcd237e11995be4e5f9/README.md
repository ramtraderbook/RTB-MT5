# Strategy export

Version: v-ee258f4679046fcd237e11995be4e5f9

Manifest SHA-256: 381c2d62f80ccbb42525f433a372c4092a0e21e0657dccf1315c1574f1224ba1

Source SHA-256: aabdff37df53e58a52e76e478440315eaf8273cf4c65cbde925d4e1ad94750cf

Kernel version: 1.15.0

## Supported inputs

```json
[
  {
    "kind": "integer",
    "maximum": 1439,
    "minimum": 1,
    "name": "InpEntryEndMinute",
    "required": false
  },
  {
    "kind": "integer",
    "maximum": 1439,
    "minimum": 1,
    "name": "InpEntryStartMinute",
    "required": false
  },
  {
    "kind": "integer",
    "maximum": 1440,
    "minimum": 1,
    "name": "InpFlatMinute",
    "required": false
  },
  {
    "kind": "float",
    "maximum": 10.0,
    "minimum": 10.0,
    "name": "InpMinRewardPips",
    "required": false
  },
  {
    "kind": "integer",
    "maximum": 1439,
    "minimum": 0,
    "name": "InpReferenceMinute",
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
    "kind": "integer",
    "maximum": 24,
    "minimum": -24,
    "name": "InpServerToNyHours",
    "required": false
  },
  {
    "kind": "float",
    "maximum": 25.0,
    "minimum": 25.0,
    "name": "InpSlPips",
    "required": false
  },
  {
    "kind": "float",
    "maximum": 40.0,
    "minimum": 8.0,
    "name": "InpStretchPips",
    "required": false
  },
  {
    "kind": "float",
    "maximum": 38.0,
    "minimum": 38.0,
    "name": "InpTpPips",
    "required": false
  }
]
```

Copy MQL5/ into the MT5 terminal data folder, then open and compile the Expert in MetaEditor. A library version is technical qualification, not market or live approval.
