# config

Terminal registry configuration. `terminals.yaml` declares 4 terminal
entries: `research_01`, `research_02` (mode `research`) and
`darwinex_demo`, `darwinex_real` (mode `audit_readonly`). Loaded and
validated by `rtb.registry.loader.load_registry()` — see
`backend/src/rtb/registry/`.

Configs in this directory hold only `id`, `path`, `mode`. Credentials
are never stored here — see spec `terminal-registry`, requirement
"Config Schema Excludes Credentials". The registry loader fails closed
on any credential-shaped field (`login`, `password`, `server`, ...) and
on any unrecognized `mode` value.
