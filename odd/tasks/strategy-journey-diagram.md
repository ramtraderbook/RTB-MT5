# Strategy journey diagram

## Objective

Create a source-checked, interactive Archify workflow showing how an RTB-MT5 strategy moves from campaign preparation through research, verdict, and results inspection.

## Scope and constraints

- Documentation only; no application dependency or behavior change.
- Keep the main path readable and distinguish optional approved-only demo/audit steps from the research verdict.
- Verify every depicted transition against current README, architecture documentation, and relevant code.
- Preserve existing unrelated worktree changes.

## Tasks

- [x] T1: Map the current operator journey and verify its boundaries against source evidence.
- [x] T2: Produce Archify JSON and standalone HTML under `docs/diagrams/`.
- [x] T3: Validate the diagram, inspect the rendered result, and record evidence and limitations.
- [x] T4: Create a separate, moderately more detailed Archify version while preserving the first diagram.
- [x] T5: Validate and inspect the second version, then link both versions for comparison.
- [x] T6: Localize the original overview diagram into neutral Spanish while preserving exact technical terms, then regenerate and verify its HTML.
- [x] T7: Map every phase of the current professional `funnel-v1` campaign path and its optional/terminal branches from the operator guide and driver code.
- [x] T8: Produce readable, linked Archify phase diagrams for campaign setup, MCP authoring, Model 1 exploration, pre-OOS robustness, Model 4/OOS, and outcomes/handoff.
- [x] T9: Add a concise navigation guide with source references, validate every diagram in Archify and a browser, and record limitations.
- [x] T10: Re-audit all six phase diagrams against the current operator guide and implementation; correct any ordering, authority, or outcome drift.
- [x] T11: Build one detailed, readable end-to-end campaign diagram that connects all six phases and their important branches.
- [x] T12: Validate the complete diagram and all six phase diagrams, visually inspect them, and publish an evidence-backed audit with scope limits.
- [x] T13: Replace the Markdown atlas with a directly openable local HTML index, remove redundant audit documents, and keep all nine diagram links working.
- [x] T14: Refresh the atlas against current campaign modes, pins, authoring, prior attempts and OOS outcomes; validate and deliver the affected diagrams.

## Acceptance criteria

- Main path covers campaign, MCP authoring and minting, readiness and research drive, terminal verdict, and results viewing.
- Rejection/inconclusive outcomes and approved-only manual demo/audit path are not confused.
- Archify validation and delivery succeed; source JSON and output HTML are readable without app runtime integration.

## Checks and progress

- TDD: not applicable to this documentation-only artifact; no test runner selected.
- T1 evidence: `README.md` operator path; `docs/ARCHITECTURE.md` professional operator surface; `backend/src/rtb/mcp/verification.py` minting; `backend/src/rtb/orchestrator/driver.py` verdicts; `frontend/src/pages/FinalResultsPage.tsx` completed-final-only catalogue.
- Important boundary: inconclusive attempts remain visible in candidate evidence but do not become completed final evaluations in `/final-results`.
- T2 evidence: `docs/diagrams/strategy-journey.workflow.json` and the standalone `strategy-journey.html`; linked from `docs/ARCHITECTURE.md`. Archify was used from a temporary external checkout, not added to application dependencies.
- T3 evidence: The initial overview passed all 9 Archify showcase checks and browser containment/readability at four desktop viewports. It was subsequently localized and regenerated under T6; the final artifact evidence is recorded below.
- Application tests skipped: this changes only documentation and a standalone generated HTML artifact.
- Next: open the HTML locally and share it with reviewers as needed.
- Follow-up result: the overview remains an 8-node map, while `docs/diagrams/strategy-journey-detailed.workflow.json` adds a separate 10-node map that splits MCP verification, Model 1, Model 4, and final OOS. Both use neutral Spanish explanatory copy and retain exact technical names/UI labels in English where appropriate. Archify's own viewer controls fall back to English.
- Final checks: both final JSON sources passed Archify showcase validation and delivery (9/9 artifact checks, 0 errors, 0 warnings). Both final HTML artifacts passed automated browser containment/readability at 1440x900, 1600x1000, 1920x1080, and 2048x1320; light screenshots at 1440x900 and 2048x1320 were visually inspected. HTML SHA-256: overview `ea1f7f7d98848b16618d9023b6152c7b5c1f10e96e37462c161cc0f33ae4bb01`; detailed `3662e8545b0b793188842a069d1f00e49c1c92909369891674757b8daf6db77e`. JSON/HTML readback and architecture-doc links succeeded; `git diff --check` passed for the tracked documentation change. Screenshot sidecars were removed after inspection.
- Next: share the overview or detailed HTML with reviewers as appropriate.
- Expanded-scope request: the previous overview/detailed maps under-explain the real campaign pipeline. The new phase maps must show sensitivity, classic walk-forward, Monte Carlo, ordered Model 4 revalidation backtests, causal evidence, the one-time Model 4 OOS backtest, the approval gate, and outcomes. Keep the optional screening branch explicit and distinguish measurement order from later persisted state replay. Preserve both earlier diagrams as summaries.
- T7 evidence: `docs/GUIA_DE_USO.md` sections 6-14 supplies the operator sequence, test explanations, data-model table, optional screening, and outcomes; `backend/src/rtb/orchestrator/driver.py` `_step_backtested`, `_step_optimized`, the post-OOS replay steps, and `_step_monte_carlo_passed` confirm execution order; `backend/src/rtb/orchestrator/producers.py` `build_revalidation_producer` confirms ordered Model 4 attempts and causal reuse. In standard `funnel-v1`, Model 1 optimization and sensitivity/classic walk-forward/Monte Carlo run before Model 4 revalidation and the one-time final OOS. Post-OOS robustness states replay evidence; they do not measure it anew. Optional Pre-Model4 screening is off by default. Historical/non-funnel paths must not be drawn as standard funnel stages.
- T8 evidence: Six new source JSON files and six standalone HTML files under `docs/diagrams/` cover the standard campaign path in linked phases. The earlier overview and intermediate HTML remain unchanged. The Model 4 phase explicitly separates ordered real-tick revalidation from the one-time real-tick OOS backtest.
- T9 evidence: The original Markdown atlas linked all six phases and recorded source references. It was later replaced by the directly openable `docs/diagrams/pipeline-atlas.html` at the user's request. Every new source passed Archify showcase validation and delivery (9/9 checks, 0 errors, 0 warnings); every HTML passed automated browser containment/readability in light and dark at 1440x900, 1600x1000, 1920x1080, and 2048x1320. Light screenshots at both 1440x900 and 2048x1320 were inspected.
- Limitations: The atlas documents standard `funnel-v1`, not historical execution variants, mission coordination, portfolio, or infrastructure maintenance. It does not claim that a particular campaign passed. Archify's viewer-owned controls remain in English because the installed viewer only offers English and Chinese locales. Application tests were skipped for this documentation-only change.
- Navigation: open `docs/diagrams/pipeline-atlas.html` in a browser and follow the nine HTML links.
- Follow-up scope: the user additionally requested one complete, detailed single-view campaign diagram while retaining all six phase views, plus a fresh source-code audit of every diagram. The existing authoring phase is not yet faithful to the current guide: `check_prior_attempts` must precede `submit_research_request`, and explicit human interpretation confirmation must precede MQL5 writing. That confirmation is a documented cooperative protocol, not a native backend gate.
- Next: complete T10-T12; preserve unrelated concurrent documentation and worktree changes.
- T10 evidence: Compared each phase against the current guide and implementation. Corrected candidate authoring order (`check_prior_attempts` first), inserted the documented human interpretation confirmation before MQL5 writing, clarified that screening `continue` resumes on a later authorized drive, placed the native OOS-confirmation guard after persisted pre-OOS evidence but before OOS dispatch, and distinguished operational `INCONCLUSIVE` from the OOS PASS/FAIL gate. The separate audit report was subsequently removed at the user's request; the human confirmation remains deliberately not shown as a backend-enforced gate.
- T11 evidence: `docs/diagrams/campaign-complete.workflow.json` and standalone `campaign-complete.html` provide one 14-node, three-lane snake reading path with detail cards for rejection/inconclusive, measurement order, OOS consent, and manual demo/audit. The HTML atlas links this master view to all six phase diagrams.
- T12 evidence: All seven final JSON sources passed Archify `showcase` validation and delivery (9/9 checks, 0 errors, 0 warnings); all seven HTML files passed browser containment/readability in light/dark at 1440x900, 1600x1000, 1920x1080 and 2048x1320. Visual screenshots were inspected. A structural audit confirmed seven HTML/JSON pairs, the corrected authoring order, implementation marker order in `_step_optimized()`, and all atlas/audit links. `git diff --check` passed for the tracked architecture entry point. Application tests were not run because only documentation and standalone HTML changed. The diagrams cover standard `funnel-v1`, not unattended missions, legacy fidelity paths, portfolio, or maintenance.
- Final master HTML SHA-256: `65daac4892a821d7f4634bc7a6fd689bec4240469258484fcbd9b78cdcc8ab0f`; corrected authoring HTML SHA-256: `311369c8693a0b05527d1b606ef7f74b8de38f348f6b6a0ba5b82a6830a5aa0c`.
- Next: hand the master diagram and six phase diagrams to the user through the HTML atlas.
- T14 in progress: refreshed eight JSON/HTML pairs and the index. Archify showcase validation and delivery each reported 9/9 checks, zero errors and zero warnings for every changed pair. Source evidence includes `backend/src/rtb/candidate_states.py:37`, `backend/src/rtb/campaign/service.py:225`, `backend/src/rtb/campaign_creation.py:81`, `backend/src/rtb/mcp/unattended_client.py:196`, `scripts/run_unattended_mission.py:262`, and `backend/src/rtb/storage/evaluation_read_model.py:69`. Atlas link check: nine distinct links, all present. HTTP readback of the index and eight changed HTML files returned exit 0 and contained the new markers. The final OOS gate now branches to a positive-inconclusive node and dossier, separately from a technical stop; only approval reaches demo. The authoring map branches through a published library version to shared verification (`backend/src/rtb/mcp/unattended_client.py:311-365`). All four revised pairs passed Archify showcase validation and delivery with 9/9 checks, 0 errors and 0 warnings; the other four previously revised pairs passed the same checks. Playwright checked all eight diagrams in light and dark at 1440x900 and 1920x1080: all 32 final viewport/theme combinations contained the page. Initial 1440px overflow in campaign-complete and outcomes-handoff was corrected and rechecked. Screenshots of all eight views were inspected; captures remain in OS temp, not the repository. Viewer controls and HTML language fall back to English.

## Log

- User request: "verifica: http://127.0.0.1:8010/pipeline-map/pipeline-atlas.html que este correctamente actualizada y todo lo demas que sale a aprtir del pipeline-atlas" — "si actualiza!!!"
- T13 evidence: Added standalone `docs/diagrams/pipeline-atlas.html` with nine direct relative links to rendered diagram HTML files. Updated `docs/ARCHITECTURE.md`, removed the redundant `pipeline-atlas.md` and `pipeline-audit.md`, and retained code-audit decisions in this feature record/Engram rather than a separate public report. HTML parsing confirmed nine distinct links equal the nine rendered diagram files, each present with an SVG; no old Markdown report remains. Opened the local HTML atlas with the default browser; application tests were unnecessary for this navigation-only change.
