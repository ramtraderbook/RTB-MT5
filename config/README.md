# Configuration ownership

- [terminals.yaml](terminals.yaml) is the terminal registry. The API, doctor, MCP and orchestrator accept it as a registry path; `rtb.registry.loader` validates its schema. Entries contain `id`, `path` and `mode`, not credentials. The file currently declares four terminals; consult it for their identities and modes.
- [final-results-sources.json](final-results-sources.json) declares final-results sources. The API and development launcher use `rtb.final_results_sources` to load and validate it.
- `active-research.json` is a per-machine, next-start binding, created by explicit binding rather than shipped as a required file. The research MCP reads it; the development launcher and API binding workflow can update it.
- Top-level `strategy-*.json` files are research strategy declarations; `scripts/research_boundary.mjs` recognizes those paths. The `research-*` directories contain source, design, pipeline or preparation material for individual research work; their files are supplied explicitly to the relevant workflows rather than being a global policy.
- [archive/](archive/) holds finished campaign declarations as historical inputs, not current templates.

For pipeline policy and operator authority, see [CLAUDE.md](../CLAUDE.md) and [Backtesting](../docs/BACKTESTING.md). The executable schemas and validators remain authoritative for configuration shape.
