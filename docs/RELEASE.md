# Public release checklist

Publication requires a separate user decision; preparing this checklist does not authorize it.

- [ ] Decide whether to publish a fresh-history snapshot or rewrite history. Inspect both the selected tree and all history that would be published.
- [ ] Review research results, EA sources, fixtures, screenshots, metadata and commit authors for private information. Search for broker and server identifiers, account logins, private paths and email addresses; review matches rather than assuming a search proves absence. For example, using Git Bash:

  ```sh
  git grep -inE 'broker|server|login|account'
  git grep -inE '[A-Za-z]:[/\\\\]Users[/\\\\]'
  git grep -inE '[[:alnum:]._%+-]+@[[:alnum:].-]+\\.[[:alpha:]]{2,}'
  ```

  Search for known specific identifiers separately without placing them in public output; inspect history and binary assets separately. Avoid exposing matching private values in shared logs.
- [ ] Run backend tests and lint: `.venv/Scripts/python.exe -m pytest -q` and `.venv/Scripts/python.exe -m ruff check .`.
- [ ] Run `npm test` from `frontend/`.
- [ ] Verify the lockfile, license, changelog, version and release artifacts. Bump and tag `v1.0.0` only when authorized.
- [ ] Create a GitHub release only after publication is explicitly approved.
