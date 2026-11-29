# RTB improvement implementation handoff

Implement one numbered prompt at a time. This is a proposed direct implementation roadmap, not an SDD lifecycle or authorization to run trading terminals.

## Quick path

1. Give the implementing agent this repository and the complete contents of one prompt below.
2. The agent reads the shared proposal, design, and previous report, implements only that unit, verifies it, writes its report, and stops.
3. Inspect its actual changes and verification evidence. Continue only after the predecessor is ready; a report's existence is not proof.
4. Send the next prompt explicitly. For partial work, resume the same prompt instead.

| Prompt | Deliverable |
|---|---|
| [01](prompts/01-readiness.md) | Current-state inventory and early readiness visibility |
| [02](prompts/02-outcomes.md) | Canonical outcome interpretation, counters, diagnostics |
| [03](prompts/03-statistical-assessment.md) | Bounded statistical characterization and exposure audit |
| [04](prompts/04-reliability.md) | Timing and root-class unattended reliability fixes |
| [05](prompts/05-approved-method-changes.md) | Only explicitly approved methodological corrections |
| [06](prompts/06-pilot-preparation.md) | Pilot/demo preparation, without terminal execution |
| [07](prompts/07-final-acceptance.md) | Evidence reconciliation and honest final acceptance |

Start statistical assessment at 03, not after operational completion. Never present a new approval as demonstrated economic advantage merely because this roadmap is implemented.

Stage 05 may require an explicit decision on an evidenced correction, or document a justified no-change disposition. Completing all seven prompts does not itself produce live evidence: stage 06 prepares the runtime protocol, and a separately authorized follow-up must execute it. Stage 07 must report any unperformed pilot/demo observation as pending, not full roadmap completion.

## Shared references

- [Proposal](proposal.md): outcomes, scope, acceptance.
- [Design](design.md): semantics, source map, invariants, verification.
- [Report contract](reports/README.md): required recovery and completion evidence.

No completion reports exist initially. All tests and runtime outcomes remain unverified until executed by an authorized implementation agent. Each unit includes its own tests and rollback boundary; no automatic commit, push, PR, SDD state, terminal run, data download, or policy change is authorized by these documents.
