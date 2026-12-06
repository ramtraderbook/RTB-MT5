# README refresh

Audit README.md against the current repository, cover the README basics, and
illustrate the program's modules and phases with current screenshots.

## Specs

- S1: "realiza una auditoria verificando que este todo al dia y que lo basico de un readme lo tengamos"
- S2: "quiero tener captura de pantala de http://127.0.0.1:8010/pipeline-map/pipeline-atlas.html y lo mas imporante que viene asi como analisis de sensibilidad.... lo que consideres"
- S3: "en el readme para explicar los modulos/fases del progrma"

## Tasks

- T1 (S1): read-only audit of README.md against code, docs and README basics; route: gentle-ai-explore; commit: none. Done.

## T1 audit findings

- No stale commands, ports, Python pin, uv commands, gates or links found; images 01-04 and 06 exist and are referenced, 05 is absent and unreferenced.
- Features summary omits: mandatory sensitivity `distribution-v1` criterion for new campaigns (docs/SENSITIVITY-ANALYSIS.md:72-78), `funnel-v1` fidelity pin, default professional v4 promotion pin, acompañado/desatendido modes and immutable `screening_opt_in`, cross-source prior-attempt checks, `source_mode: library`.
- Missing basic: a short troubleshooting section (only the reports-index 404 note exists at README.md:103-105). Candidate: foreign terminal refused by the tester launch guard; API/Vite ports; empty reports index.
- Screenshot targets: atlas http://127.0.0.1:8010/pipeline-map/pipeline-atlas.html and its phase diagrams; React http://localhost:5183/ , /strategies, /operator-jobs, /final-results, /candidates/<candidateId> (dossier with OOS, walk-forward, sensitivity, Monte Carlo, optimization); reports index http://127.0.0.1:8010/reports/index.html and per-candidate robustness reports. All three services answered 200 on 2026-12-05.
- T2 (S1-S3): capture screenshots into docs/images/ and update README.md (fix audit findings, add modules/phases section with screenshots); route: gentle-ai-worker; done.

## T2 evidence

- Updated `README.md`; captured 1600×1000 PNGs, visually inspected, from HTTP 200 pages:
  - `docs/images/05-pipeline-atlas.png` — http://127.0.0.1:8010/pipeline-map/pipeline-atlas.html
  - `docs/images/07-campaign-complete.png` — http://127.0.0.1:8010/pipeline-map/campaign-complete.html
  - `docs/images/08-pre-oos-robustness.png` — http://127.0.0.1:8010/pipeline-map/pre-oos-robustness.html
  - `docs/images/09-outcomes-handoff.png` — http://127.0.0.1:8010/pipeline-map/outcomes-handoff.html
  - `docs/images/10-sensitivity.png` — http://127.0.0.1:8010/reports/20261205-eurusd-h1-ea31337-pinbar-c001/sensitivity-20261205-183133.html; candidate `20261205-eurusd-h1-ea31337-pinbar-c001` found through the reports index.
- README relative Markdown links and images: 38 checked, 0 missing. `git diff --check`: exit 0.

## Log

- L1: "quiero actualizar el README. realiza una auditoria verificando que este todo al dia y que lo basico de un readme lo tengamos..... luego quiero tener captura de pantala de http://127.0.0.1:8010/pipeline-map/pipeline-atlas.html y lo mas imporante que viene asi como analisis de sensibilidad.... lo que consideres, en el readme para explicar los modulos/fases del progrma....."
