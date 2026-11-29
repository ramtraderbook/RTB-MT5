# Contributing

Use Windows, Python 3.14, Node.js and the project lockfile. From the repository root:

```powershell
py -3.14 -m pip install uv==0.12.5
uv sync --locked --all-extras
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe -m ruff check .
Push-Location frontend
npm ci
npm test
Pop-Location
```

`ruff check` is the lint gate; the project does not use `ruff format` as a gate. Live-terminal tests require separate opt-in and authorization. Use conventional commits and keep changes focused.

The safety invariant is structural: never add trade or order-mutation tools to research or audit terminals. See [architecture](docs/ARCHITECTURE.md) and the [documentation index](docs/README.md).
