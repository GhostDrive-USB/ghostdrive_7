# Contributing

## Setup

The tests and linter don't need the full multi-gigabyte `requirements.txt`:

```bash
uv venv --python 3.12 .venv
uv pip install --python .venv/bin/python -r requirements-dev.txt
```

To run the app itself, follow [Setup in the README](README.md#setup).

## Before opening a pull request

```bash
.venv/bin/python -m pytest
.venv/bin/ruff check .
```

CI runs both on every pull request, with the tests on Linux, macOS and Windows.
To run the linter and block user data on each commit, run
`pip install pre-commit && pre-commit install`.

Branch from `main` and name the branch by type, such as `fix/vault-crash` or
`feat/csv-export`. Keep unrelated changes, especially reformatting, in separate
pull requests.

## Code rules

- **Imports:** use the full path, `core.Everything_else.x`. `main.py` also makes
  `Everything_else.x` and `x` importable, but each spelling loads a separate copy
  of the module with its own state.
- **Saving data:** use `save_encrypted` or `atomic_write_bytes` from
  `core/storage.py`.
- **Errors:** don't return empty defaults silently when a load fails. Report the
  problem, so the user knows their data wasn't read.
- **Destructive actions** must ask for confirmation first.
- **Tests** must use temporary directories and stub out system commands. Bug fixes
  need a test that fails without the fix.
- **Lint ignores** in `pyproject.toml` cover existing code. Shrink them, don't add to them.

See [SECURITY.md](SECURITY.md) for the security rules.
