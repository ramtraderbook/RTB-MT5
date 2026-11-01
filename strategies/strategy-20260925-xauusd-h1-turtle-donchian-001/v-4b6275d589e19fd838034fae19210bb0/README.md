# Strategy export

Version: v-4b6275d589e19fd838034fae19210bb0

Manifest SHA-256: af42b50357f1a538a00e40a171ee6cde67b6453e93a8595e9928f6d150d16300

Source SHA-256: e91cab76b8bed80765946cf45f3ea78a4c6c4056d34e56f5b9861a5255622494

Kernel version: 1.8.0

## Supported inputs

```json
[
  {
    "kind": "integer",
    "maximum": 20,
    "minimum": 20,
    "name": "InpAtrPeriod",
    "required": false
  },
  {
    "kind": "integer",
    "maximum": 20,
    "minimum": 20,
    "name": "InpEntryChannelBars",
    "required": false
  },
  {
    "kind": "integer",
    "maximum": 20,
    "minimum": 20,
    "name": "InpExitChannelBars",
    "required": false
  },
  {
    "kind": "integer",
    "maximum": 200,
    "minimum": 200,
    "name": "InpSmaPeriod",
    "required": false
  },
  {
    "kind": "float",
    "maximum": 2.0,
    "minimum": 2.0,
    "name": "InpStopAtrMultiple",
    "required": false
  }
]
```

Copy MQL5/ into the MT5 terminal data folder, then open and compile the Expert in MetaEditor. A library version is technical qualification, not market or live approval.
