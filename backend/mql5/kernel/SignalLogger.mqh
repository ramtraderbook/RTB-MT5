//+------------------------------------------------------------------+
//|                                              SignalLogger.mqh    |
//|  RTB audited kernel -- change `rtb-flow-generation-front`, Slice |
//|  1. See StrategyContext.mqh's header for the "why outside         |
//|  src/rtb" placement rationale.                                    |
//|                                                                    |
//|  Diagnostic-mode structured logging -- the Slice-3 semantic        |
//|  verification layer parses these lines as evidence that generated  |
//|  logic actually took the signal path the design's                  |
//|  `acceptance_examples` describe. A no-op unless                    |
//|  ctx.diagnostic (InpDiagnosticMode) is true, so normal/live         |
//|  operation never pays a logging cost or leaks diagnostic detail.   |
//+------------------------------------------------------------------+
#include "StrategyContext.mqh"

//+------------------------------------------------------------------+
//| Signal_Log -- emits one parseable                                  |
//| `RTB|<version>|<event>|<payload>` line via Print(), no-op unless   |
//| ctx.diagnostic is true. `event` and `payload` are caller-supplied  |
//| free text; neither is validated here -- the Slice-3 parser is      |
//| responsible for its own tolerant parsing.                          |
//|                                                                    |
//| Audit finding G2.2 (kernel version 1.1.0 -> 1.2.0): the emitted    |
//| payload always ends with a fixed `end=1` sentinel segment, the     |
//| LAST `;`-delimited field of the line. `rtb.flow.diagnostics.       |
//| parse_diagnostic_log()` requires this exact trailing segment --   |
//| a truncated line (MT5 log rotation, a wrapped/cut Print() line,   |
//| a byte-truncated read) drops or corrupts it, which the parser now |
//| detects and refuses instead of silently trusting a shorter-than-  |
//| intended record as complete. `Signal_Log` is the ONE place this   |
//| sentinel is appended -- callers never pass it themselves as part  |
//| of `payload`.                                                     |
//+------------------------------------------------------------------+
void Signal_Log(const SStrategyContext &ctx, const string event, const string payload)
  {
   if(!ctx.diagnostic)
      return;

   const string sentinel_payload = (StringLen(payload) == 0)
                                       ? "end=1"
                                       : payload + ";end=1";
   PrintFormat("RTB|%s|%s|%s", RTB_KERNEL_VERSION, event, sentinel_payload);
  }
