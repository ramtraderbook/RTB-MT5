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
//| Signal_SanitizeField -- neutralises the characters a caller could |
//| use to forge `RTB|<version>|<event>|<payload>` wire-format         |
//| structure inside a single `event`/`payload` argument (audit        |
//| finding G5.3, schema/minting hardening round):                     |
//|                                                                    |
//|   - `\r`/`\n` (line breaks) let ONE `Signal_Log()` call embed a     |
//|     second, fully fabricated `RTB|...` substring that the Python   |
//|     parser's line splitter (which must split on real line          |
//|     boundaries to separate genuinely distinct log lines) then      |
//|     sees as a SECOND, complete record -- one call injecting more   |
//|     than one record into the evidence stream.                      |
//|   - `|` (the field delimiter itself) lets a caller reshape which   |
//|     text lands in which field even without any line break at all. |
//|                                                                    |
//| Both are REPLACED, never dropped: silently deleting the characters |
//| would destroy evidence of the attempt; replacing turns a forged    |
//| separator into inert, harmless text that still reaches the log for |
//| a human/auditor to see. This is the ONLY place `Signal_Log()`      |
//| transforms caller-supplied text -- every other field (the reserved |
//| `SIGNAL_EVAL` keys, indicator readings) passes through unchanged,  |
//| exactly as before.                                                  |
//|                                                                    |
//| What this DOES buy: one `Signal_Log()` call is now structurally    |
//| guaranteed to produce AT MOST one parseable `RTB|` record -- the   |
//| forged-record-injection vector this finding describes is closed.   |
//| What this does NOT buy: it says nothing about whether the VALUES a |
//| candidate passes as `payload` are truthful. A candidate that calls |
//| `Signal_Log(ctx, "SIGNAL_EVAL", "rsi=999;signal=long;...")` with    |
//| fabricated numbers is not caught by this or any other kernel-side  |
//| measure -- the candidate IS the code that runs, and no sanitiser   |
//| can distinguish a genuine indicator reading from a fabricated one  |
//| that happens to be syntactically well-formed. That residual is     |
//| explicitly out of scope here and is not claimed to be closed.      |
//+------------------------------------------------------------------+
string Signal_SanitizeField(const string raw)
  {
   string sanitized = raw;
   StringReplace(sanitized, "\r", " ");
   StringReplace(sanitized, "\n", " ");
   StringReplace(sanitized, "|", "/");
   return sanitized;
  }

//+------------------------------------------------------------------+
//| Signal_Log -- emits one parseable                                  |
//| `RTB|<version>|<event>|<payload>` line via Print(), no-op unless   |
//| ctx.diagnostic is true. `event` and `payload` are caller-supplied  |
//| free text; both are sanitised via Signal_SanitizeField() before   |
//| this function ever formats them (audit finding G5.3, above) --    |
//| the Slice-3 parser's own tolerant-but-fail-closed parsing is       |
//| still responsible for everything else about payload SHAPE (key/    |
//| value grammar, reserved-key ranges), just never for the           |
//| record-boundary forgery this sanitisation now rules out at the     |
//| source.                                                            |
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
//| of `payload`. The sentinel is appended AFTER sanitisation, from a   |
//| fixed kernel-owned literal, so it can never itself be forged by     |
//| whatever text `event`/`payload` originally carried.                |
//+------------------------------------------------------------------+
void Signal_Log(const SStrategyContext &ctx, const string event, const string payload)
  {
   if(!ctx.diagnostic)
      return;

   const string safe_event   = Signal_SanitizeField(event);
   const string safe_payload = Signal_SanitizeField(payload);

   const string sentinel_payload = (StringLen(safe_payload) == 0)
                                       ? "end=1"
                                       : safe_payload + ";end=1";
   PrintFormat("RTB|%s|%s|%s", RTB_KERNEL_VERSION, safe_event, sentinel_payload);
  }
