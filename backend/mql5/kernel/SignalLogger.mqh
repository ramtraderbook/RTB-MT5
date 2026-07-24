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
//+------------------------------------------------------------------+
void Signal_Log(const SStrategyContext &ctx, const string event, const string payload)
  {
   if(!ctx.diagnostic)
      return;

   PrintFormat("RTB|%s|%s|%s", RTB_KERNEL_VERSION, event, payload);
  }
