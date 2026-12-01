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

This repository is public. Commit with your GitHub `noreply` email, and never commit secrets, account logins, personal home paths or host names. Use placeholders such as `<USER_HOME>` and `<HOST>`. `backend/tests/test_public_privacy.py` fails when tracked text contains such machine-specific data; databases, terminals and operational evidence stay outside Git.

Install the push guard once per clone: `git config core.hooksPath scripts/hooks`. The `pre-push` hook runs the same tracked-text scan (`scripts/check_push_privacy.py --tree`) and also scans the lines added by every commit being pushed, including UTF-16 text; it blocks the push on a match and needs the project `.venv`.

The safety invariant is structural: never add trade or order-mutation tools to research or audit terminals. See [architecture](docs/ARCHITECTURE.md) and the [documentation index](docs/README.md).
