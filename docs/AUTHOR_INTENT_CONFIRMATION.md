# Author intent confirmation

Canonical workflow for confirming that a strategy interpretation matches human
intent **before** any MQL5 source is prepared for it. This document is the single
source of truth for that step; `CLAUDE.md` and `docs/GUIA_DE_USO.md` link here
and describe only how it fits their own sections.

## Purpose

Every other check in RTB-MT5 validates something else: the typed request, the
immutable design, the generated code, the execution evidence, the gates. None of
them asks whether the human approved the AI's reading of their idea. A robot can
therefore compile, verify and produce a complete expediente for a strategy nobody
asked for — technically valid and semantically wrong.

Intent confirmation closes exactly that gap, and only that gap. It is one short
pause at the preparation boundary of a new interpretation, never a checkpoint
inside an already-authorized run. It grants no execution authority of any kind.

## Ordering

| Order | Step | Notes |
| --- | --- | --- |
| 1 | Prior-art memory: `check_prior_attempts` | First act of work on an idea when the authorized tools and context make it available. Not replaced, narrowed or duplicated by this step. |
| 2 | Interpret the instruction and resolve material ambiguity | One question at a time; stop and wait. |
| 3 | Present the interpretation and obtain explicit approval | This document. |
| 4 | Immutable submission (request / design) where the path permits | Prefer confirming before recording immutable artifacts. |
| 5 | MQL5 source preparation and authoring | Never before step 3 completes. |
| 6 | Compile, static checks, smoke, semantic verification, minting | Behavior-preserving repairs use the existing correction path; see below. |
| 7 | Runner launch and native stages | Existing authority, gates and checkpoints unchanged. |

Step 1 is unchanged and stays first. If the authorized tools are not available,
say so plainly rather than fabricating a successful check. If a path has already
recorded immutable artifacts before confirmation was possible, do not rewrite
them to make them look approved: confirm the interpretation first, then author
only what was approved.

## Interpreting without inventing

- Preserve the original instruction; keep a recoverable reference to it.
- Extract only explicit choices, or previously approved values whose exact scope
  still applies.
- Mark unknowns as unresolved. A plausible default is **not** human approval.
- Ask about a real material ambiguity only, one question at a time, then stop.
  Do not ask about information already stated clearly.
- Do not silently replace the design's existing executable acceptance examples.

## The compact summary to approve

Adapt the display language to the operator; the structure is what matters. This
is an operator/agent conversation format, not a backend schema, database field, or
API argument — nothing in the program parses it.

```text
Strategy interpretation: <existing design/strategy identifier, or provisional label>
Revision: <v1, v2, ...>; original instruction: <reference or exact retained text>
Existing request/campaign/design IDs: <only actually assigned IDs, otherwise: not created>

Market and timeframe: <explicit values>
Entry: <direction, triggering condition, and evaluation timing>
Exit: <closing rule, stop, target, and conflicting-event handling when relevant>
No-trade conditions: <explicit filters and blocking conditions>
Risk: <sizing rule, limits, units, and capital basis where relevant>
Scope: <what may be authored; execution permissions remain separate>
Unresolved choices: <none, or the actual unresolved choice>

Example 1 — action: Given <concrete state>, expect <action> because <approved rule>.
Example 2 — no action: Given <concrete blocking state>, expect <no trade> because <rule>.
Additional boundary/exit example: <only if needed to disambiguate the rules>.

Do you approve this exact interpretation <identifier + revision> for authoring?
```

At least two examples are required, and one of them must be a **no-trade** case.
Examples must be concrete enough to separate an action from a blocked action. Do
not present invented prices, dates, thresholds or risk parameters as if the user
had chosen them; hypothetical inputs may illustrate agreed rules when explicitly
labelled hypothetical. A missing rule choice is clarified first, never filled in
by an example.

A filled pair looks like this (values hypothetical and illustrative only, not
user choices and not measurements):

- **Action example — hypothetical breakout design, EURUSD H4:** given a closed
  H4 bar that finishes above the prior declared high while the declared trend
  filter holds, expect one long entry at the next bar open, because the approved
  entry rule is a confirmed breakout in the declared direction.
- **No-trade example — same hypothetical design:** given the same breakout inside
  the declared blocked session window, expect no trade, because the approved
  no-trade condition excludes that window.

The pair separates "acts" from "is blocked", which is the whole point. A summary
whose examples both describe the same outcome is not yet reviewable. For lifecycle
scenario coverage during preparation, see [EA lifecycle verification](EA_LIFECYCLE_VERIFICATION.md).

Examples are illustrations of the approved interpretation. Never label them as
measured results, and never present them as proof of profitability, safe
deployment, implementation correctness or test coverage.

## Approval semantics

- **Binding is the displayed identifier plus revision.** Approval is an explicit
  affirmative response whose context unambiguously approves that exact pair. A
  concise "yes, that's it" answering the question above is sufficient.
- **No magic token.** Do not require a literal keyword, a signature, a form field
  or a tool call. The program has no human-approval field and this document does
  not invent one.
- **Approval is scoped.** It permits only the authoring scope stated in the
  summary. It does not grant OOS, campaign, drive, rerun, demo or live-trading
  authority, and it does not relax any native gate.
- **Record it honestly.** Keep the summary, revision, response and conversation
  reference in the authorized session or handoff record. Include existing
  request/design identifiers or digests only when they actually exist, and
  preserve their meanings. Never invent native IDs, and never describe this
  conversational record as backend-authoritative.

### Negative cases — not approval

| Situation | Result |
| --- | --- |
| Silence, no reply, or an unrelated reply | Not approval. Do not author. |
| Explicit rejection or a request for changes | Not approval. Produces a new revision if the meaning changes. |
| A tool reporting `ok: true`, readiness, or successful validation | Not approval. Validation is not consent. |
| A general "continue", or approval of some other work | Not approval of this interpretation. |
| Historical approval of an earlier revision | Not approval of the current one. |
| Approval phrase that does not clearly bind identifier and revision | Ask one focused confirmation, then stop. |

### When approval is invalidated, and when it is not

**A material semantic change invalidates approval.** Changes to entry, exit,
filters, no-trade conditions, evaluation timing, market or timeframe, sizing,
risk, or the behavioral examples that change meaning create a new revision and
require renewed approval **before authoring that changed interpretation**.

**A behavior-preserving change does not.** Cosmetic wording, comments, formatting,
and code repairs that keep the approved behavior intact use the existing
correction path. Do not re-ask merely because the source changed.

## Session recovery

Across sessions, recover **both** the approved summary and the actual human
response before relying on them. If they cannot be recovered, request
confirmation again. A task checkbox, a completed status, or the existence of an
implementation does not stand in for the human's answer.

For an unchanged strategy with recoverable exact prior confirmation, do not ask
again solely because the session resumed. A new strategy, or a material revision
of the approved one, pauses before its authoring even in an automatic run.

## Direct MCP compatibility path

A compatible terminal/TUI client driving the MCP tools directly follows the same
agent workflow and the same ordering. The tools remain unsequenced and the server
does not sequence them for you, and no server-side check prevents a client from
authoring without confirmation — see the enforcement limitation below. Direct MCP
is a compatibility and diagnostic path, not a bypass with different rules.

## Authority boundaries

Intent confirmation is a **preparation-boundary** step and stays separate from
every other operator decision:

- **Execution authority** — unchanged. Native gates, budgets, terminal
  permissions and readiness checks decide what may run.
- **The campaign's single out-of-sample look** — unchanged. It is a separate,
  write-once authorization, never implied by approving an interpretation.
- **Campaign creation and its write-once pins** — unchanged and separately
  decided.
- **Demo and live trading** — unchanged and outside this program's authority.
- **The existing four operational decisions** described in `CLAUDE.md` — unchanged
  in count and content. Intent confirmation is not a fifth one.

**Already-authorized in-flight work is not affected.** Do not retroactively
interrupt, pause or revoke an authorized unattended run because this workflow
exists. A new interpretation introduced mid-run is a separate decision and pauses
before its own authoring.

## Enforcement limitation

This is a **cooperative agent protocol backed by documentation only.** It is not
a deterministic backend gate:

- There is no approval field, table, token, API argument or tool argument for it.
  `advance_research_request`, for example, validates that a supplied design equals
  the immutable submitted design and commits the next valid checkpoint; it takes
  no human-confirmation input and must never be described as human approval.
- The shared unattended runner receives an already-prepared design and MQL5
  source. It does not and cannot enforce this step.
- Another client, a handwritten script, or a disobedient agent can author without
  confirming. Nothing here prevents that, and it must not be marketed as enforced
  security or as an audit control.
- Human review can also miss a mistake. Concrete examples reduce ambiguity; they
  do not prove full behavioral coverage.

A durable, program-enforced approval mechanism would be a separate scoped decision
with its own backend design. Do not smuggle one into documentation work.

## Related documents

- `CLAUDE.md` — operator protocol: responsibility boundary, prior-attempt memory,
  direct MCP and operator flow, unattended preparation, operating modes, default
  continuation.
- `docs/GUIA_DE_USO.md` — operator guide (Spanish); section 8 covers candidate
  construction.
- `odd/tasks/author-intent-confirmation.md` — original planning and recovery
  record for this workflow.
