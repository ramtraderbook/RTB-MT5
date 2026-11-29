# Strategy export

Version: v-59b29af61633eb5d8cde53d461d31f99

Manifest SHA-256: ad2b2a55b9f35411a5fd07d8e2d24107ee64304c3c3db3e21f3bb4c9819c3235

Source SHA-256: a7829ea22bc3f72aae01a238b8f3f18e7c89117d77bbeeb75ef0c85ff0484698

Kernel version: 1.15.0

## Supported inputs

```json
[
  {
    "kind": "integer",
    "maximum": 20,
    "minimum": 1,
    "name": "InpFvgLookbackBars",
    "required": true
  },
  {
    "kind": "integer",
    "maximum": 23,
    "minimum": 0,
    "name": "InpRangeEndHour",
    "required": true
  },
  {
    "kind": "integer",
    "maximum": 59,
    "minimum": 0,
    "name": "InpRangeEndMinute",
    "required": true
  },
  {
    "kind": "integer",
    "maximum": 23,
    "minimum": 0,
    "name": "InpRangeStartHour",
    "required": true
  },
  {
    "kind": "integer",
    "maximum": 59,
    "minimum": 0,
    "name": "InpRangeStartMinute",
    "required": true
  },
  {
    "kind": "float",
    "maximum": 2.0,
    "minimum": 2.0,
    "name": "InpRewardRisk",
    "required": true
  },
  {
    "kind": "float",
    "maximum": 12.0,
    "minimum": 10.0,
    "name": "InpStopPips",
    "required": true
  },
  {
    "kind": "integer",
    "maximum": 360,
    "minimum": 120,
    "name": "InpTimeExitMinutes",
    "required": true
  },
  {
    "kind": "integer",
    "maximum": 1,
    "minimum": 0,
    "name": "InpUseFvgFilter",
    "required": true
  },
  {
    "kind": "integer",
    "maximum": 23,
    "minimum": 0,
    "name": "InpWindowEndHour",
    "required": true
  },
  {
    "kind": "integer",
    "maximum": 59,
    "minimum": 0,
    "name": "InpWindowEndMinute",
    "required": true
  }
]
```

Copy MQL5/ into the MT5 terminal data folder, then open and compile the Expert in MetaEditor. A library version is technical qualification, not market or live approval.
